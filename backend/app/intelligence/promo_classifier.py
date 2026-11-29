"""Hybrid promo classifier (deterministic rules + cached OpenRouter openai/gpt-6-luna fallback)."""

from dataclasses import dataclass
import hashlib
import json
import re
import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import PromoClassificationCache


@dataclass
class PromoVerdict:
    promo_type: str  # NO_PROMO | UNIT_DISCOUNT | VOLUME_TIER | BUNDLE_COMBO | GIFT_INCLUDED | PRICE_HIGHER_GIFT | UNKNOWN
    min_qty: int = 1
    gift_description: str | None = None
    combo_required: bool = False
    classified_by: str = "regex"
    confidence: float = 1.0
    reasoning: str | None = None


_COMBO_RE = re.compile(r"\b(combo|comprando\s*\(\d+\).*\+|por\s+la\s+compra\s+de.*\+)\b", re.IGNORECASE)
_BUNDLE_PLUS_RE = re.compile(r"\(\d+\)\s*[a-z0-9].*\+\s*\(\d+\)", re.IGNORECASE)
_N_PLUS_M_RE = re.compile(r"\b(?:promo\s*)?\(?(\d+)\s*\+\s*(\d+)\)?\b", re.IGNORECASE)
_BUY_QTY_RE = re.compile(
    r"\b(?:comprando|compra|por\s+la\s+compra\s+de|llevando)\s*\(?(\d+)\)?\s*(?:uni|unid|unidades|laptops|tablets|impresoras|monitores|pcs|equipos|[a-z]{2,})?\b",
    re.IGNORECASE,
)
_GIFT_RE = re.compile(r"gratis\s*\(([^)]+)\)|gratis\s+([a-z0-9\s/+.-]{3,40})", re.IGNORECASE)
_UNIT_PROMO_RE = re.compile(r"\b(?:llevate\s+un|super\s*promo|oferta\s+del\s+d[ií]a|precio\s+web|liquidaci[oó]n|desde\s*\$)\b", re.IGNORECASE)


def make_promo_hash(raw_text: str, price_regular: float | None, price_promo: float | None) -> str:
    """Create a stable cache key covering promo text and regular-vs-promo direction."""
    direction = "none"
    if price_regular and price_promo:
        direction = "higher" if price_promo >= price_regular else "lower"
    payload = f"{direction}::{re.sub(r'\s+', ' ', raw_text.strip().lower())}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def classify_promo_rules(
    raw_text: str | None,
    price_regular: float | None,
    price_promo: float | None,
) -> PromoVerdict | None:
    """Fast deterministic classification for clear patterns; returns None when ambiguous."""
    text = (raw_text or "").strip()
    if not text and not price_promo:
        return PromoVerdict(promo_type="NO_PROMO", reasoning="Sin promoción")

    if price_regular and price_promo and price_promo >= price_regular:
        gift_match = _GIFT_RE.search(text)
        gift = (gift_match.group(1) or gift_match.group(2)).strip() if gift_match else None
        return PromoVerdict(
            promo_type="PRICE_HIGHER_GIFT",
            min_qty=1,
            gift_description=gift,
            reasoning="Precio promocional mayor o igual al regular (combo/regalo incluido)",
        )

    if _COMBO_RE.search(text) or _BUNDLE_PLUS_RE.search(text):
        return PromoVerdict(
            promo_type="BUNDLE_COMBO",
            min_qty=1,
            combo_required=True,
            reasoning="Requiere comprar combo con otro producto",
        )

    n_plus_m = _N_PLUS_M_RE.search(text)
    if n_plus_m:
        buy_n = int(n_plus_m.group(1))
        if buy_n >= 2:
            return PromoVerdict(
                promo_type="VOLUME_TIER",
                min_qty=buy_n,
                reasoning=f"Promoción por volumen {n_plus_m.group(1)}+{n_plus_m.group(2)}",
            )

    buy_qty = _BUY_QTY_RE.search(text)
    if buy_qty:
        qty = int(buy_qty.group(1))
        if qty >= 2:
            return PromoVerdict(
                promo_type="VOLUME_TIER",
                min_qty=qty,
                reasoning=f"Precio prorrateado/especial comprando {qty}+ unidades",
            )

    gift_match = _GIFT_RE.search(text)
    if gift_match and price_promo and price_regular and price_promo < price_regular:
        gift = (gift_match.group(1) or gift_match.group(2)).strip()
        return PromoVerdict(
            promo_type="GIFT_INCLUDED",
            min_qty=1,
            gift_description=gift,
            reasoning="Descuento unitario con regalo incluido",
        )

    if price_promo and price_regular and price_promo < price_regular:
        # Check if text has no combo/volume clues
        if not text or _UNIT_PROMO_RE.search(text) or "prorrateado" not in text.lower():
            return PromoVerdict(
                promo_type="UNIT_DISCOUNT",
                min_qty=1,
                confidence=0.9 if text else 0.95,
                reasoning="Descuento directo por unidad",
            )

    return None


def classify_promo_with_openrouter(
    raw_text: str,
    price_regular: float | None,
    price_promo: float | None,
) -> PromoVerdict | None:
    """Ask OpenRouter (openai/gpt-6-luna) to disambiguate tricky promo strings."""
    settings = get_settings()
    if not settings.openrouter_api_key:
        return None

    prompt = (
        "Clasifica esta promoción de un mayorista de tecnología en Perú y responde SOLO JSON válido.\n"
        f"Texto: {raw_text!r}\n"
        f"Precio regular USD: {price_regular}\n"
        f"Precio promo USD: {price_promo}\n\n"
        "Esquema JSON requerido:\n"
        '{"promo_type": "UNIT_DISCOUNT|VOLUME_TIER|BUNDLE_COMBO|GIFT_INCLUDED|PRICE_HIGHER_GIFT", '
        '"min_qty": <int>, "combo_required": <bool>, "gift_description": <string|null>, '
        '"confidence": <float 0..1>, "reasoning": "<breve en espanol>"}'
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
                "temperature": 0.0,
            },
            timeout=20.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return PromoVerdict(
            promo_type=str(parsed.get("promo_type", "UNKNOWN")),
            min_qty=max(1, int(parsed.get("min_qty") or 1)),
            gift_description=parsed.get("gift_description"),
            combo_required=bool(parsed.get("combo_required", False)),
            classified_by=f"openrouter:{settings.openrouter_model}",
            confidence=float(parsed.get("confidence", 0.85)),
            reasoning=parsed.get("reasoning"),
        )
    except Exception:
        return None


def resolve_promo_classification(
    db: Session,
    raw_text: str | None,
    price_regular: float | None,
    price_promo: float | None,
    *,
    allow_llm: bool = True,
) -> PromoVerdict:
    """Classify a promo using DB cache -> regex rules -> OpenRouter fallback."""
    text = (raw_text or "").strip()
    if not text and not price_promo:
        return PromoVerdict(promo_type="NO_PROMO", reasoning="Sin promoción")

    text_hash = make_promo_hash(text, price_regular, price_promo)
    cached = db.get(PromoClassificationCache, text_hash)
    if cached:
        return PromoVerdict(
            promo_type=cached.promo_type,
            min_qty=cached.min_qty,
            gift_description=cached.gift_description,
            combo_required=cached.combo_required,
            classified_by=cached.classified_by,
            confidence=cached.confidence,
            reasoning=cached.reasoning,
        )

    verdict = classify_promo_rules(text, price_regular, price_promo)
    if verdict is None and allow_llm and text:
        verdict = classify_promo_with_openrouter(text, price_regular, price_promo)

    if verdict is None:
        is_lower = bool(price_regular and price_promo and price_promo < price_regular)
        verdict = PromoVerdict(
            promo_type="UNIT_DISCOUNT" if is_lower else "UNKNOWN",
            min_qty=1,
            classified_by="fallback",
            confidence=0.6,
            reasoning="Clasificación por defecto (texto ambiguo sin LLM)",
        )

    if text:
        db.add(
            PromoClassificationCache(
                text_hash=text_hash,
                raw_text=text,
                promo_type=verdict.promo_type,
                min_qty=verdict.min_qty,
                gift_description=verdict.gift_description,
                combo_required=verdict.combo_required,
                classified_by=verdict.classified_by,
                confidence=verdict.confidence,
                reasoning=verdict.reasoning,
            )
        )
    return verdict
