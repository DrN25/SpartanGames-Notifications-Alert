"""Async OpenRouter conversational orchestrator with tool calling, DB persistence, and deterministic fallback."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import httpx
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ChatMessage, ChatSession, Distributor, DistributorListing
from app.services.chat_tools import (
    CompareProductsArgs,
    ProductDetailArgs,
    SearchDealsArgs,
    TOOLS_SPEC,
    execute_tool_call,
    run_compare_products,
    run_get_inventory_summary,
    run_get_product_detail,
    run_get_sync_and_quota_status,
    run_search_deals,
)

MAX_TOOL_ROUNDS = 4
HISTORY_WINDOW = 10

SYSTEM_PROMPT = """Eres el asistente de compras TI de Argos Desk en Perú.
Reglas operativas:
1. Todos los precios mostrados en el catálogo son en USD sin IGV (+18% aparte), con tipo de cambio referencial en soles cuando esté disponible.
2. NUNCA inventes SKUs, MPNs, precios ni stock. Usa las herramientas disponibles contra PostgreSQL antes de responder sobre productos, cuotas o inventarios.
3. Prioriza disponibilidad en Arequipa (entrega local sin flete) y luego Lima (hub principal), indicando stock exacto de ambos almacenes.
4. Advierte explícitamente si una oferta exige compra mínima por volumen (`promo_min_qty > 1`) o combo (`BUNDLE_COMBO`), diferenciándola de descuentos unitarios (`UNIT_DISCOUNT`, `GIFT_INCLUDED`).
5. Responde en español claro, directo y sin relleno, con viñetas o tablas Markdown concisas cuando ayude a decidir compra."""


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


def _build_local_fallback_reply(
    db: Session,
    user_message: str,
    context_listing_id: int | None,
    context_sku: str | None,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Deterministic PostgreSQL response path used when OpenRouter API key is absent or unavailable."""
    lower = user_message.lower()
    used_tools: list[str] = []
    products: list[dict[str, Any]] = []

    is_quota_intent = any(k in lower for k in ("cuota", "límite", "limite", "cron", "sincron", "horario"))
    is_summary_intent = any(k in lower for k in ("resumen", "estad", "cuánto", "cuanto", "inventario"))
    is_search_intent = any(k in lower for k in ("top ", "ofertas", "buscar", "busca ", "compar"))

    references_active_sku = bool(
        (context_sku and context_sku.lower() in lower)
        or (
            context_listing_id is not None
            and not is_quota_intent
            and not is_summary_intent
            and not is_search_intent
            and any(k in lower for k in ("analizar", "este", "esta", "detalle", "ficha", "precio", "stock", "conviene"))
        )
    )

    if references_active_sku and (context_listing_id is not None or context_sku):
        detail, items = run_get_product_detail(
            db,
            ProductDetailArgs(listing_id=context_listing_id, sku_or_mpn=context_sku),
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
            lines = [
                f"**{prod['title']}** (`{prod['dist_sku']}`)",
                f"- Precio efectivo: **{price_str}{soles_str}**{reg_str}.",
                f"- Stock: **{prod['stock_arequipa']}** en Arequipa, **{prod['stock_lima']}** en Lima ({prod['stock_total']} total).",
                f"- Puntaje Deal Score: **{prod['deal_score']}/100** (compra mínima: {prod['promo_min_qty']} unid.).",
            ]
            peers = prod.get("cross_distributor_peers") or []
            if peers:
                peer_txt = ", ".join(
                    f"{p['distributor'].upper()} ${p['effective_price']:.2f}"
                    for p in peers
                    if p.get("effective_price") is not None
                )
                if peer_txt:
                    lines.append(f"- Competidor mismo MPN: {peer_txt}.")
            return "\n".join(lines), used_tools, products

    if any(k in lower for k in ("cuota", "límite", "limite", "cron", "sincron", "horario")):
        status_res, _ = run_get_sync_and_quota_status(db)
        used_tools.append("get_sync_and_quota_status")
        q = status_res["deltron"]["quota"]
        reply = (
            f"Estado real de cuota en Deltron `/api/catalogo`:\n"
            f"- Ventana de 4 horas: **{q['used_4h']}/{q['limit_4h']}** usadas ({q['remaining_4h']} disponibles).\n"
            f"- Límite diario (24 horas): **{q['used_24h']}/{q['limit_24h']}** usadas ({q['remaining_24h']} disponibles).\n"
            f"- Sincronización automática configurada a las `08:00` y `20:00` (Lima) con recuperación al iniciar si se perdió una ventana."
        )
        return reply, used_tools, []

    if any(k in lower for k in ("resumen", "estad", "cuánto", "cuanto", "inventario")):
        summary, items = run_get_inventory_summary(db)
        used_tools.append("get_inventory_summary")
        products.extend(items)
        reply = (
            f"Resumen actual en PostgreSQL:\n"
            f"- **{summary['in_stock']:,}** productos con stock de **{summary['total_skus']:,}** indexados.\n"
            f"- **Arequipa**: {summary['arequipa_in_stock']:,} SKUs · **Lima**: {summary['lima_in_stock']:,} SKUs.\n"
            f"- **{summary['high_score_deals']}** ofertas con puntaje **60 o más** y **{summary['unit_deals']}** promociones por unidad."
        )
        return reply, used_tools, products

    hub = "arequipa_lima"
    if "arequipa" in lower and "lima" not in lower:
        hub = "arequipa"
    elif "lima" in lower and "arequipa" not in lower:
        hub = "lima"

    stop_words = {
        "buscar", "busca", "analizar", "analiza", "mejores", "mejor", "ofertas",
        "oferta", "con", "para", "sin", "por", "unidad", "unitarias", "en", "de",
        "del", "las", "los", "una", "uno", "unos", "alto", "puntaje", "arequipa",
        "lima", "compara", "comparar", "stock", "precio", "precios", "que", "hay",
        "top", "dame", "quiero", "ver", "sobre", "este", "esta", "productos",
    }
    words = [w for w in re.findall(r"[a-zA-Z0-9#+-]{2,}", lower) if w not in stop_words]
    query_str = " ".join(words[:3])
    unit_only = any(k in lower for k in ("unidad", "unitaria", "unitarias", "1u"))
    min_score = 30 if not query_str else 0

    if "compar" in lower:
        res, items = run_compare_products(
            db, CompareProductsArgs(query=query_str, hub=hub, limit=5)
        )
        used_tools.append("compare_products")
        products.extend(items)
        if items:
            return (
                f"Comparativa ordenada por Deal Score{' para ' + query_str if query_str else ''} ({len(items)} opciones):",
                used_tools,
                products,
            )

    res, items = run_search_deals(
        db,
        SearchDealsArgs(
            query=query_str,
            hub=hub,
            min_score=min_score,
            unit_only=unit_only,
            in_stock_only=True,
            limit=6,
        ),
    )
    used_tools.append("search_deals")
    products.extend(items)

    if items:
        return (
            f"Encontré **{res['total_matches']}** coincidencias activas en PostgreSQL"
            f"{' para `' + query_str + '`' if query_str else ''}. "
            f"Aquí tienes las **{len(items)}** mejor puntuadas según descuento y stock en {hub.replace('_', ' / ')}:",
            used_tools,
            products,
        )

    return (
        f"No encontré productos con stock para `{query_str or user_message}` en `{hub}`. "
        "Prueba ampliar la búsqueda a todo el país o usar un MPN/marca más corto.",
        used_tools,
        [],
    )


async def _run_openrouter_agent(
    db: Session,
    history_rows: list[ChatMessage],
    user_message: str,
    context_listing_id: int | None,
    context_sku: str | None,
) -> tuple[str, list[str], list[dict[str, Any]], str]:
    settings = get_settings()
    context_note = ""
    if context_listing_id is not None or context_sku:
        context_note = (
            f"\n[Contexto activo en pantalla: listing_id={context_listing_id}, "
            f"sku={context_sku or 'N/A'}. Si la pregunta hace referencia a este producto, "
            "consulta get_product_detail antes de responder.]"
        )

    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT + context_note}]
    for msg in history_rows[-HISTORY_WINDOW:]:
        if msg.role in ("user", "assistant"):
            messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    used_tools: list[str] = []
    collected_products: list[dict[str, Any]] = []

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
                content = (assistant_msg.get("content") or "").strip()
                return (
                    content or "No obtuve texto de respuesta del modelo.",
                    used_tools,
                    _dedupe_products(collected_products),
                    data.get("model") or settings.openrouter_model,
                )

            messages.append(assistant_msg)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = fn.get("name", "")
                fn_args = fn.get("arguments", "{}")
                used_tools.append(fn_name)
                result_dict, found_products = execute_tool_call(db, fn_name, fn_args)
                collected_products.extend(found_products)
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
        final_text = (final_data["choices"][0]["message"].get("content") or "").strip()
        return (
            final_text or "Consulta completada con herramientas.",
            used_tools,
            _dedupe_products(collected_products),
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

    mode = "openrouter"
    model_used = settings.openrouter_model
    fallback_reason: str | None = None
    used_tools: list[str] = []
    products: list[dict[str, Any]] = []

    if settings.openrouter_api_key:
        try:
            reply, used_tools, products, model_used = await _run_openrouter_agent(
                db, prior_messages, message.strip(), context_listing_id, context_sku
            )
        except Exception as exc:
            mode = "local_fallback"
            fallback_reason = f"OpenRouter no respondió ({type(exc).__name__}); usando motor local PostgreSQL."
            reply, used_tools, products = _build_local_fallback_reply(
                db, message.strip(), context_listing_id, context_sku
            )
    else:
        mode = "local_fallback"
        fallback_reason = "Falta OPENROUTER_API_KEY en .env; respondiendo con consultas directas a PostgreSQL."
        reply, used_tools, products = _build_local_fallback_reply(
            db, message.strip(), context_listing_id, context_sku
        )

    deduped_tools = list(dict.fromkeys(used_tools))
    deduped_products = _dedupe_products(products)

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
        "products": deduped_products,
        "fallback_reason": fallback_reason,
        "created_at": assistant_row.created_at.isoformat(),
    }
