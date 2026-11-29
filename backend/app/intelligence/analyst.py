"""OpenRouter (openai/gpt-6-luna) analyst for top daily deal validation & executive digest."""

import json
import httpx

from app.config import get_settings


def analyze_top_deals_with_llm(candidates: list[dict]) -> dict:
    """Review high-scoring deal candidates via OpenRouter and return insights + summary."""
    settings = get_settings()
    if not settings.openrouter_api_key or not candidates:
        return {"used_llm": False, "summary": None, "insights": {}}

    compact = [
        {
            "sku": c["dist_sku"],
            "title": c["title"],
            "brand": c.get("brand_raw"),
            "category": c.get("category_name"),
            "price_regular": c.get("latest_price_regular"),
            "price_promo": c.get("latest_price_promo"),
            "effective_price": c.get("latest_effective_price"),
            "promo_type": c.get("latest_promo_type"),
            "promo_text": c.get("latest_promo_text"),
            "stock_arequipa": c.get("latest_stock_arequipa", 0),
            "stock_lima": c.get("latest_stock_lima", 0),
            "stock_total": c.get("latest_stock_total", 0),
            "deal_score": c.get("latest_deal_score", 0),
        }
        for c in candidates[:20]
    ]

    prompt = (
        "Eres analista experto de compras TI en Perú (Arequipa y Lima). "
        "Revisa estas ofertas pre-filtradas (precios en USD sin IGV) y evalúa cuáles son gangas reales.\n"
        f"Candidatos:\n{json.dumps(compact, ensure_ascii=False)}\n\n"
        "Responde SOLO JSON válido con este formato:\n"
        '{"summary": "<resumen ejecutivo breve en español de las mejores 3-5 oportunidades>", '
        '"insights": {"<SKU>": {"recommended": <bool>, "note": "<1 frase explicando por qué conviene o si hay trampa>"}}}'
    )
    try:
        resp = httpx.post(
            f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openrouter_model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
        return {
            "used_llm": True,
            "model": settings.openrouter_model,
            "summary": parsed.get("summary"),
            "insights": parsed.get("insights", {}),
        }
    except Exception as exc:
        return {"used_llm": False, "error": str(exc), "summary": None, "insights": {}}
