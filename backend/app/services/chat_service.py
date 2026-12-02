"""Async OpenRouter conversational orchestrator with declarative tools, temporal awareness, and fallback."""

from __future__ import annotations

from datetime import timedelta
import json
import re
import uuid
from typing import Any

import httpx
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ChatMessage, ChatSession
from app.intelligence.preferences import record_user_interaction
from app.services.chat_tools import (
    TOOLS_SPEC,
    execute_tool_call,
    get_tool_labels,
)
from app.services.market_history import lima_now

MAX_TOOL_ROUNDS = 5
HISTORY_WINDOW = 10

SYSTEM_PROMPT = """Eres el copiloto operativo de compras TI de Argos Desk en Perú.
Reglas clave de negocio y formato:
1. Precios del catálogo: expresados en USD sin IGV (el 18% se agrega aparte); menciona referencia en soles según tipo de cambio cuando esté disponible.
2. CERO alucinaciones: nunca inventes SKUs, MPNs, precios, fechas ni stock. Ejecuta siempre tus herramientas antes de afirmar datos sobre inventario, trazabilidad, novedades, alertas o cuotas.
3. Prioridades de negocio:
   - Memorias RAM y Tarjetas de Video (GPUs) son de **alta prioridad** (`priority_only=true` en `search_deals` o `get_daily_changes`).
   - Prioriza entrega inmediata en **Arequipa** (sin flete) frente a **Lima** (hub central), detallando stock de ambas sedes.
   - Advierte explícitamente si una promoción exige compra mínima por volumen (`promo_min_qty > 1`) o combo (`BUNDLE_COMBO`), diferenciándola de promos unitarias (`UNIT_DISCOUNT`, `GIFT_INCLUDED`).
4. Acciones reales disponibles (úsalo con criterio):
   - **REGLA OBLIGATORIA:** Ante cualquier consulta sobre productos, precios, stock u ofertas (ej. "Top RAM y Gráficas en Arequipa"), **SIEMPRE** ejecuta primero `search_deals`, `compare_products`, `get_product_detail` o `get_daily_changes` para obtener cifras reales y mostrar las tarjetas en pantalla. NUNCA respondas solo con `suggest_dashboard_filter`.
   - Usa **`get_daily_changes`** cuando pregunten por novedades, bajadas o subidas de precio, nuevas promociones, promos finalizadas o movimientos de stock entre hoy y ayer (u otra fecha histórica). Cita siempre las fechas/horas exactas de captura devueltas por la herramienta (`baseline_latest_capture_at_lima` y `target_latest_capture_at_lima`).
   - Usa **`get_product_detail`** para analizar un SKU específico: consulta sus `recent_snapshots` con fecha/hora (Lima) y `history_summary.today_vs_yesterday` antes de afirmar cambios históricos.
   - Usa **`verify_product_live`** cuando pidan consultar precio/stock **ahora mismo / en vivo** de un SKU puntual (no consume cupo de `/api/catalogo`).
   - Usa `get_user_preference_profile` si preguntan qué preferencias aprendió el sistema o piden recomendaciones según su historial de interés.
   - Usa `get_alerts_and_rules` / `toggle_or_update_alert_rule` para consultar o ajustar alertas configuradas.
   - Usa `suggest_dashboard_filter` únicamente como apoyo extra si piden explícitamente filtrar la vista principal.
5. **Regla estricta de presentación (MUY IMPORTANTE):**
   - La interfaz ya muestra tarjetas interactivas enriquecidas con miniatura, SKU, precio, AQP/Lima, puntaje y botones (`Ver ficha`, `En vivo`, `Analizar`) para los productos retornados por tus herramientas.
   - Por ello, **NO** generes tablas Markdown largas de 5 a 10 filas duplicando esas mismas columnas.
   - Entrega un análisis ejecutivo breve (3 a 6 viñetas claras con fechas reales si aplica, ahorro frente al regular, stock local en Arequipa y advertencias).
   - Solo si el usuario pide explícitamente una comparativa tabular de 2 a 4 modelos puntuales, usa una tabla Markdown compacta de máximo 4 columnas y **SIN líneas en blanco entre filas**."""


def _build_system_prompt(context_listing_id: int | None, context_sku: str | None) -> str:
    now_lima = lima_now()
    yesterday_lima = (now_lima - timedelta(days=1)).date()
    prompt = (
        SYSTEM_PROMPT
        + f"\n\n[Referencia temporal (America/Lima UTC-5): hoy es {now_lima.strftime('%Y-%m-%d %H:%M')}; "
        f"ayer fue {yesterday_lima.isoformat()}.]"
    )
    if context_listing_id is not None or context_sku:
        prompt += (
            f"\n[Contexto activo en pantalla: listing_id={context_listing_id}, "
            f"sku={context_sku or 'N/A'}. Si la pregunta hace referencia a este producto, "
            "consulta get_product_detail o verify_product_live antes de responder.]"
        )
    return prompt


def _normalize_markdown(text: str) -> str:
    """Fix blank lines inside Markdown tables (`| a |\\n\\n|---|`) emitted by some LLMs."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        curr = lines[i]
        is_blank = not curr.strip()
        if (
            is_blank
            and out
            and out[-1].strip().startswith("|")
            and i + 1 < len(lines)
            and lines[i + 1].strip().startswith("|")
        ):
            i += 1
            continue
        out.append(curr)
        i += 1
    return "\n".join(out).strip()


def get_or_create_session(db: Session, session_id: str | None) -> ChatSession:
    if session_id:
        existing = db.get(ChatSession, session_id)
        if existing:
            return existing
    new_id = session_id or str(uuid.uuid4())
    session = ChatSession(id=new_id, title="Consulta de compras")
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _dedupe_products(products: list[dict[str, Any]], limit: int = 8) -> list[dict[str, Any]]:
    seen: set[int] = set()
    unique: list[dict[str, Any]] = []
    for p in products:
        pid = p.get("id")
        if pid is None or pid in seen:
            continue
        seen.add(pid)
        unique.append(p)
        if len(unique) >= limit:
            break
    return unique


def derive_contextual_actions(
    used_tools: list[str],
    products: list[dict[str, Any]],
    explicit_actions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build clean deduplicated UI action buttons for one assistant turn."""
    actions: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for act in explicit_actions or []:
        key = f"{act.get('type')}:{act.get('label')}"
        if key not in seen_keys:
            seen_keys.add(key)
            actions.append(act)

    if products:
        top = products[0]
        top_id = top.get("id")
        top_sku = top.get("dist_sku")
        if top_id and f"open_sku:{top_id}" not in seen_keys and not any(
            a.get("type") == "open_sku" for a in actions
        ):
            seen_keys.add(f"open_sku:{top_id}")
            actions.append(
                {
                    "type": "open_sku",
                    "label": f"Abrir ficha {top_sku or ''}".strip(),
                    "payload": {"listing_id": top_id},
                }
            )
        if len(products) >= 2 and not any(a.get("type") == "send_prompt" for a in actions):
            actions.append(
                {
                    "type": "send_prompt",
                    "label": f"Verificar {top_sku} en vivo",
                    "payload": {"prompt": f"Verifica precio y stock en vivo de {top_sku}"},
                }
            )
        has_hp = any(p.get("is_high_priority") for p in products)
        if has_hp and not any(a.get("type") == "apply_filter" for a in actions):
            actions.append(
                {
                    "type": "apply_filter",
                    "label": "Filtrar RAM y Gráficas",
                    "payload": {"priority_only": True, "min_score": 40, "hub": "arequipa_lima"},
                }
            )

    if "get_alerts_and_rules" in used_tools and not any(a.get("type") == "navigate" for a in actions):
        actions.append(
            {"type": "navigate", "label": "Ir a Alertas y reglas", "payload": {"href": "/alerts"}}
        )
    if "get_sync_and_quota_status" in used_tools and not any(a.get("type") == "open_sync_modal" for a in actions):
        actions.append(
            {"type": "open_sync_modal", "label": "Abrir control de cuota / sync", "payload": {}}
        )

    return actions[:4]


def _extract_hub_and_priority(lower: str) -> tuple[str, bool]:
    hub = "arequipa_lima"
    if "arequipa" in lower and "lima" not in lower:
        hub = "arequipa"
    elif "lima" in lower and "arequipa" not in lower:
        hub = "lima"
    priority_only = (
        any(
            k in lower
            for k in ("ram", "gráfica", "grafica", "gráficas", "graficas", "gpu", "tarjeta de video", "tarjetas de video")
        )
        and "laptop" not in lower
        and "notebook" not in lower
    )
    return hub, priority_only


def _format_daily_changes_fallback(report: dict[str, Any]) -> str:
    if not report.get("ok"):
        return f"No pude comparar fechas: {report.get('error', 'error desconocido')}."

    tgt_n = report.get("target_skus_captured", 0)
    base_n = report.get("baseline_skus_captured", 0)
    tgt_ts = report.get("target_latest_capture_at_lima") or report.get("target_date_lima")
    base_ts = report.get("baseline_latest_capture_at_lima") or report.get("baseline_date_lima")
    avail = ", ".join(report.get("available_dates_lima") or []) or "ninguna"

    if tgt_n == 0 or base_n == 0:
        return (
            f"No tengo ambos cortes completos para comparar **{report['target_date_lima']}** ({tgt_n} SKUs) "
            f"frente a **{report['baseline_date_lima']}** ({base_n} SKUs).\n"
            f"- Fechas con snapshots guardados (hora Lima): `{avail}`."
        )

    s = report["summary"]
    lines = [
        f"Comparativa **{tgt_ts}** vs cierre **{base_ts}** ({s['compared_skus']:,} SKUs comparados):",
        f"- Precios: **{s['price_drops_count']}** bajadas · **{s['price_increases_count']}** subidas.",
        f"- Promociones: **{s['new_promos_count']}** nuevas · **{s['ended_promos_count']}** finalizadas.",
        f"- Stock: **{s['stock_changed_count']}** SKUs con variación (**{s['arequipa_stock_changed_count']}** en Arequipa, **{s['arequipa_restocked_count']}** reposiciones desde 0).",
    ]
    if s["new_skus_count"] > 0:
        lines.append(f"- Nuevos ingresos al catálogo hoy: **{s['new_skus_count']}** SKUs.")

    for ch in report.get("selected_changes", [])[:3]:
        b = ch["baseline"]
        t = ch["target"]
        delta_txt = ""
        if ch["price_delta_usd"]:
            sign = "+" if ch["price_delta_usd"] > 0 else ""
            delta_txt = f"precio {sign}${ch['price_delta_usd']:.2f} ({sign}{ch['price_delta_pct']}%)"
        elif ch["new_promo"]:
            delta_txt = f"nueva promo `{t['promo_type']}`"
        elif ch["stock_changed"]:
            delta_txt = f"stock {b['stock_total']}→{t['stock_total']} (AQP {b['stock_arequipa']}→{t['stock_arequipa']})"
        lines.append(f"- `{ch['dist_sku']}` **{ch['title'][:58]}**: {delta_txt}.")
    return "\n".join(lines)


def _build_local_fallback_reply(
    db: Session,
    user_message: str,
    context_listing_id: int | None,
    context_sku: str | None,
) -> tuple[str, list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic PostgreSQL response path used when OpenRouter API key is absent or unavailable."""
    lower = user_message.lower()
    used_tools: list[str] = []
    products: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []

    is_quota_intent = any(k in lower for k in ("cuota", "límite", "limite", "cron", "sincron", "horario"))
    is_alerts_intent = any(k in lower for k in ("alerta", "regla", "whatsapp", "umbral", "notific"))
    is_preference_intent = any(
        k in lower for k in ("preferenc", "perfil", "aprendiste", "aprendido", "afinidad", "gustos", "recomiendame", "recomiéndame")
    )
    is_live_intent = any(k in lower for k in ("en vivo", "tiempo real", "verifica hoy", "verificar precio"))
    is_changes_intent = bool(
        re.search(
            r"\b(novedad(?:es)?|ayer|anteayer|vs\s+ayer|frente\s+a\s+ayer|cambi[oó]|cambios|cambiaron|subi[oó]|subieron|baj[oó]|bajaron|variaci[oó]n(?:es)?|restock|nuevas?\s+(?:ofertas|promos|promociones))\b",
            lower,
        )
    )
    is_summary_intent = any(k in lower for k in ("resumen", "estad", "cuánto", "cuanto", "inventario"))
    is_search_intent = any(
        k in lower for k in ("top ", "ofertas", "buscar", "busca ", "compar", "ram", "grafic", "gráfic", "gpu", "video", "rtx", "ddr")
    )

    references_active_sku = bool(
        (context_sku and context_sku.lower() in lower)
        or (
            context_listing_id is not None
            and not is_quota_intent
            and not is_alerts_intent
            and not is_preference_intent
            and not is_changes_intent
            and not is_summary_intent
            and not is_search_intent
            and any(k in lower for k in ("analizar", "este", "esta", "detalle", "ficha", "precio", "stock", "conviene", "vivo"))
        )
    )

    if is_live_intent and (context_listing_id is not None or context_sku):
        live_res, items, act = execute_tool_call(
            db, "verify_product_live", {"listing_id": context_listing_id, "sku_or_mpn": context_sku}
        )
        used_tools.append("verify_product_live")
        products.extend(items)
        actions.extend(act)
        if live_res.get("ok"):
            cur = live_res["current"]
            return (
                f"Verificación **en vivo** completada para `{live_res['sku']}`:\n"
                f"- Precio efectivo actual: **${cur['effective_price']:.2f} USD** (regular ${cur['price_regular']:.2f}).\n"
                f"- Stock actualizado: **{cur['stock_arequipa']} u. en Arequipa**, **{cur['stock_lima']} u. en Lima** ({cur['stock_total']} total).\n"
                f"- Nuevo Deal Score recalculado: **{cur['deal_score']}/100** (captura histórica guardada).",
                used_tools,
                products,
                actions,
            )
        return f"No pude consultar en vivo ese SKU: {live_res.get('error')}", used_tools, products, actions

    if references_active_sku and (context_listing_id is not None or context_sku):
        detail, items, _ = execute_tool_call(
            db, "get_product_detail", {"listing_id": context_listing_id, "sku_or_mpn": context_sku}
        )
        used_tools.append("get_product_detail")
        products.extend(items)
        if detail.get("found"):
            prod = detail["product"]
            price = prod.get("effective_price")
            reg = prod.get("price_regular")
            fx = prod.get("fx_rate_pen")
            price_str = f"${price:.2f} USD (+IGV)" if price is not None else "S/D"
            soles_str = f" (~S/ {price * fx:.2f})" if (price is not None and fx) else ""
            reg_str = f", antes ${reg:.2f}" if (reg and price and reg > price) else ""
            ssum = prod.get("stock_summary") or {}
            hsum = prod.get("history_summary") or {}
            tvsy = hsum.get("today_vs_yesterday") or {}
            lines = [
                f"**{prod['title']}** (`{prod['dist_sku']}`)",
                f"- Precio efectivo: **{price_str}{soles_str}**{reg_str}.",
                f"- Stock actual: **{prod['stock_arequipa']} u.** en Arequipa, **{prod['stock_lima']} u.** en Lima ({prod['stock_total']} total · rango histórico {ssum.get('min_total', 0)}–{ssum.get('max_total', 0)} u.).",
                f"- Puntaje Deal Score: **{prod['deal_score']}/100** (compra mínima: {prod['promo_min_qty']} unid.).",
            ]
            if tvsy.get("has_today") and tvsy.get("has_yesterday"):
                p_diff = tvsy.get("price_delta_usd")
                diff_lbl = "sin variación" if not p_diff else f"{'+' if p_diff > 0 else ''}${p_diff:.2f} USD"
                lines.append(
                    f"- Comparativa hoy (`{tvsy['today_captured_at_lima']}`) vs ayer (`{tvsy['yesterday_captured_at_lima']}`): {diff_lbl}."
                )
            elif hsum.get("last_captured_at_lima"):
                lines.append(f"- Última captura registrada: `{hsum['last_captured_at_lima']}` (Lima).")
            peers = prod.get("cross_distributor_peers") or []
            if peers:
                peer_txt = ", ".join(
                    f"{p['distributor'].upper()} ${p['effective_price']:.2f}"
                    for p in peers
                    if p.get("effective_price") is not None
                )
                if peer_txt:
                    lines.append(f"- Competidor mismo MPN: {peer_txt}.")
            return "\n".join(lines), used_tools, products, actions

    if is_quota_intent:
        status_res, _, _ = execute_tool_call(db, "get_sync_and_quota_status", {})
        used_tools.append("get_sync_and_quota_status")
        q = status_res["deltron"]["quota"]
        reply = (
            f"Estado real de cuota en Deltron `/api/catalogo`:\n"
            f"- Ventana de 4 horas: **{q['used_4h']}/{q['limit_4h']}** usadas ({q['remaining_4h']} disponibles).\n"
            f"- Límite diario (24 horas): **{q['used_24h']}/{q['limit_24h']}** usadas ({q['remaining_24h']} disponibles).\n"
            f"- Sincronización automática configurada a las `08:00` y `20:00` (Lima) con catch-up al iniciar si se perdió una ventana."
        )
        return reply, used_tools, [], actions

    if is_alerts_intent:
        al_res, _, _ = execute_tool_call(db, "get_alerts_and_rules", {})
        used_tools.append("get_alerts_and_rules")
        rules_lines = [
            f"- Regla #{r['id']} **{r['name']}**: puntaje >= `{r['min_deal_score']}`, canal `{r['channel']}`, estado `{'Activa' if r['is_active'] else 'Pausada'}`."
            for r in al_res["rules"]
        ]
        reply = (
            f"Estado de alertas ({al_res['unread_count']} sin leer):\n"
            + ("\n".join(rules_lines) if rules_lines else "- Sin reglas configuradas.")
        )
        return reply, used_tools, [], actions

    if is_preference_intent:
        prof, _, _ = execute_tool_call(db, "get_user_preference_profile", {})
        used_tools.append("get_user_preference_profile")
        if prof["total_events"] == 0:
            reply = (
                "Aún no tengo suficientes señales registradas (confianza **0%**).\n"
                "- Abre fichas de productos, consulta stock **en vivo**, cambia pestañas o usa filtros de búsqueda.\n"
                "- A partir de esos clics y tiempo de lectura aprenderé automáticamente tus marcas, specs y almacén preferido."
            )
            return reply, used_tools, [], actions

        cats = ", ".join(c["name"] for c in prof["top_categories"][:3]) or "varias"
        brands = ", ".join(b["name"] for b in prof["top_brands"][:3]) or "varias"
        kws = ", ".join(k["name"] for k in prof["top_keywords"][:4]) or "ninguna dominante"
        lines = [
            f"Perfil de preferencias aprendido (confianza **{prof['confidence_pct']}%**, **{prof['total_events']}** interacciones reales):",
            f"- Categorías dominantes: **{cats}**.",
            f"- Marcas preferidas: **{brands}** · Specs clave: `{kws}`.",
            f"- Almacén principal: **{prof['preferred_hub'] or 'sin definir'}**.",
        ]
        if prof["top_watched_products"]:
            top_w = prof["top_watched_products"][0]
            lines.append(
                f"- Producto más consultado: `{top_w['dist_sku']}` (**{top_w['view_count']}** vistas, **{top_w['total_dwell_seconds']}s** lectura)."
            )
        return "\n".join(lines), used_tools, [], actions

    hub, priority_only = _extract_hub_and_priority(lower)

    if is_changes_intent:
        ch_hub = hub if ("arequipa" in lower or "lima" in lower) else "all"
        days_back = 2 if "anteayer" in lower else 1
        report, items, _ = execute_tool_call(
            db,
            "get_daily_changes",
            {"days_back": days_back, "change_type": "all", "hub": ch_hub, "priority_only": priority_only, "limit": 6},
        )
        used_tools.append("get_daily_changes")
        products.extend(items)
        return _format_daily_changes_fallback(report), used_tools, products, actions

    if is_summary_intent:
        summary, items, _ = execute_tool_call(db, "get_inventory_summary", {})
        used_tools.append("get_inventory_summary")
        products.extend(items)
        reply = (
            f"Resumen actual en PostgreSQL:\n"
            f"- **{summary['in_stock']:,}** productos con stock de **{summary['total_skus']:,}** indexados.\n"
            f"- **Arequipa**: {summary['arequipa_in_stock']:,} SKUs · **Lima**: {summary['lima_in_stock']:,} SKUs.\n"
            f"- **{summary['high_priority_in_stock']}** memorias RAM / GPUs activas · **{summary['high_score_deals']}** ofertas `60+ pts` · **{summary['unit_deals']}** promos unitarias."
        )
        return reply, used_tools, products, actions

    stop_words = {
        "buscar", "busca", "analizar", "analiza", "mejores", "mejor", "ofertas",
        "oferta", "con", "para", "sin", "por", "unidad", "unitarias", "unitarios", "en", "de",
        "del", "las", "los", "una", "uno", "unos", "alto", "puntaje", "arequipa",
        "lima", "compara", "comparar", "stock", "precio", "precios", "que", "hay",
        "top", "dame", "quiero", "ver", "sobre", "este", "esta", "productos", "y",
        "ram", "graficas", "gráficas", "grafica", "gráfica", "gpu", "prioridad", "alta",
    }
    words = [w for w in re.findall(r"[a-zA-Z0-9#+-]{2,}", lower) if w not in stop_words]
    query_str = "" if priority_only and not words else " ".join(words[:3])
    unit_only = any(k in lower for k in ("unidad", "unitaria", "unitarias", "unitario", "unitarios", "1u"))
    min_score = 30 if (not query_str and not priority_only) else 0

    if "compar" in lower and not priority_only:
        _, items, _ = execute_tool_call(
            db, "compare_products", {"query": query_str, "hub": hub, "limit": 5}
        )
        used_tools.append("compare_products")
        products.extend(items)
        if items:
            return (
                f"Comparativa ordenada por Deal Score{' para ' + query_str if query_str else ''} ({len(items)} opciones — usa las tarjetas interactivas abajo):",
                used_tools,
                products,
                actions,
            )

    res, items, _ = execute_tool_call(
        db,
        "search_deals",
        {
            "query": query_str,
            "hub": hub,
            "min_score": min_score,
            "priority_only": priority_only,
            "unit_only": unit_only,
            "in_stock_only": True,
            "limit": 6,
        },
    )
    used_tools.append("search_deals")
    products.extend(items)

    if items:
        label = "RAM y Tarjetas Gráficas" if priority_only else (f"`{query_str}`" if query_str else "oportunidades")
        top_item = items[0]
        return (
            f"Encontré **{res['total_matches']}** opciones activas para {label} en `{hub.replace('_', ' / ')}`. "
            f"La mejor puntuada es **{top_item['title']}** (`{top_item['dist_sku']}`) a **${top_item['effective_price']:.2f} USD** (+IGV) con **{top_item['stock_arequipa']} u.** en Arequipa y **{top_item['stock_lima']} u.** en Lima:",
            used_tools,
            products,
            actions,
        )

    return (
        f"No encontré productos con stock para `{query_str or user_message}` en `{hub}`. "
        "Prueba ampliar la búsqueda a todo el país o usar un MPN/marca más corto.",
        used_tools,
        [],
        actions,
    )


async def _run_openrouter_agent(
    db: Session,
    history_rows: list[ChatMessage],
    user_message: str,
    context_listing_id: int | None,
    context_sku: str | None,
) -> tuple[str, list[str], list[dict[str, Any]], list[dict[str, Any]], str]:
    settings = get_settings()
    system_prompt = _build_system_prompt(context_listing_id, context_sku)

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in history_rows[-HISTORY_WINDOW:]:
        if msg.role in ("user", "assistant"):
            messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    used_tools: list[str] = []
    collected_products: list[dict[str, Any]] = []
    collected_actions: list[dict[str, Any]] = []

    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": settings.frontend_origin,
        "X-Title": "Argos Desk",
    }

    async with httpx.AsyncClient(timeout=35.0) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            payload = {
                "model": settings.openrouter_model,
                "messages": messages,
                "tools": TOOLS_SPEC,
                "tool_choice": "auto",
                "temperature": 0.2,
            }
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

            choice = data["choices"][0]
            assistant_msg = choice["message"]
            tool_calls = assistant_msg.get("tool_calls") or []

            if not tool_calls:
                content = _normalize_markdown((assistant_msg.get("content") or "").strip())
                return (
                    content or "No obtuve texto de respuesta del modelo.",
                    used_tools,
                    _dedupe_products(collected_products),
                    collected_actions,
                    data.get("model") or settings.openrouter_model,
                )

            messages.append(assistant_msg)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = fn.get("name", "")
                fn_args = fn.get("arguments", "{}")
                used_tools.append(fn_name)
                result_dict, found_products, tool_actions = execute_tool_call(db, fn_name, fn_args)
                collected_products.extend(found_products)
                collected_actions.extend(tool_actions)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", fn_name),
                        "content": json.dumps(result_dict, ensure_ascii=False),
                    }
                )

        # Final synthesis pass without further tools if tool loop hit MAX_TOOL_ROUNDS
        final_resp = await client.post(
            url,
            headers=headers,
            json={"model": settings.openrouter_model, "messages": messages, "temperature": 0.2},
        )
        final_resp.raise_for_status()
        final_data = final_resp.json()
        final_text = _normalize_markdown((final_data["choices"][0]["message"].get("content") or "").strip())
        return (
            final_text or "Consulta completada con herramientas.",
            used_tools,
            _dedupe_products(collected_products),
            collected_actions,
            final_data.get("model") or settings.openrouter_model,
        )


async def process_chat_turn(
    db: Session,
    *,
    session_id: str | None,
    message: str,
    context_listing_id: int | None = None,
    context_sku: str | None = None,
) -> dict[str, Any]:
    """Process one conversational turn, persist both messages, and return structured UI payload."""
    settings = get_settings()
    session = get_or_create_session(db, session_id)

    prior_messages = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session.id)
        .order_by(asc(ChatMessage.id))
    ).all()

    if len(prior_messages) == 0:
        session.title = message.strip()[:120] or "Consulta de compras"

    user_row = ChatMessage(
        session_id=session.id,
        role="user",
        content=message.strip(),
    )
    db.add(user_row)
    db.flush()

    if context_listing_id is not None:
        record_user_interaction(
            db,
            event_type="chat_ask",
            listing_id=context_listing_id,
            surface="assistant",
            metadata={"query": message.strip()[:120]},
        )

    mode = "openrouter"
    model_used = settings.openrouter_model
    fallback_reason: str | None = None
    used_tools: list[str] = []
    products: list[dict[str, Any]] = []
    explicit_actions: list[dict[str, Any]] = []

    if settings.openrouter_api_key:
        try:
            reply, used_tools, products, explicit_actions, model_used = await _run_openrouter_agent(
                db, prior_messages, message.strip(), context_listing_id, context_sku
            )
        except Exception as exc:
            mode = "local_fallback"
            fallback_reason = f"OpenRouter no respondió ({type(exc).__name__}); usando motor local PostgreSQL."
            reply, used_tools, products, explicit_actions = _build_local_fallback_reply(
                db, message.strip(), context_listing_id, context_sku
            )
    else:
        mode = "local_fallback"
        fallback_reason = "Falta OPENROUTER_API_KEY en .env; respondiendo con consultas directas a PostgreSQL."
        reply, used_tools, products, explicit_actions = _build_local_fallback_reply(
            db, message.strip(), context_listing_id, context_sku
        )

    reply = _normalize_markdown(reply)
    deduped_tools = list(dict.fromkeys(used_tools))
    deduped_products = _dedupe_products(products)
    actions = derive_contextual_actions(deduped_tools, deduped_products, explicit_actions)

    assistant_row = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=reply,
        mode=mode,
        model_used=model_used if mode == "openrouter" else "local-tools",
        used_tools_json=deduped_tools,
        products_json=deduped_products,
    )
    db.add(assistant_row)
    db.commit()
    db.refresh(assistant_row)

    return {
        "session_id": session.id,
        "message_id": assistant_row.id,
        "reply": reply,
        "mode": mode,
        "model": assistant_row.model_used,
        "used_tools": deduped_tools,
        "tool_labels": get_tool_labels(deduped_tools),
        "products": deduped_products,
        "actions": actions,
        "fallback_reason": fallback_reason,
        "created_at": assistant_row.created_at.isoformat(),
    }
