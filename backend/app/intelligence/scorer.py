"""0-100 Deal Score calculator and historical price statistics engine."""

from dataclasses import dataclass
import statistics

from app.intelligence.categories import HIGH_PRIORITY_POINTS, TIER_POINTS


@dataclass
class HistoricalStats:
    median_30d: float | None = None
    min_90d: float | None = None
    sample_count: int = 0


def compute_historical_stats(prices: list[float]) -> HistoricalStats:
    """Compute median and minimum across stored historical effective prices."""
    valid = [p for p in prices if p and p > 0]
    if not valid:
        return HistoricalStats()
    return HistoricalStats(
        median_30d=statistics.median(valid[-30:]),
        min_90d=min(valid[-90:]),
        sample_count=len(valid),
    )


def compute_effective_price(
    price_regular: float | None,
    price_promo: float | None,
    promo_type: str,
) -> float | None:
    """Determine the single-unit comparable USD ex-IGV price for tracking & cross-matching."""
    if not price_regular or price_regular <= 0:
        return None
    if price_promo and 0 < price_promo < price_regular:
        # Volume/combo prorated prices don't represent 1-unit buy cost, keep regular for unit comparisons
        if promo_type in ("UNIT_DISCOUNT", "GIFT_INCLUDED"):
            return price_promo
    return price_regular


def compute_deal_score(
    *,
    price_regular: float | None,
    price_promo: float | None,
    effective_price: float | None,
    promo_type: str,
    promo_min_qty: int,
    stock_arequipa: int,
    stock_lima: int,
    stock_other: int,
    category_tier: str,
    history: HistoricalStats,
    competitor_price: float | None = None,
    is_high_priority: bool = False,
) -> tuple[int, dict]:
    """Calculate transparent 0-100 Deal Score + component breakdown."""
    if not effective_price or effective_price <= 0:
        return 0, {"reason": "sin_precio_valido"}

    total_stock = stock_arequipa + stock_lima + stock_other

    # 1. Discount & Historical Drop (0 - 40 pts)
    promo_drop_pct = 0.0
    if (
        price_regular
        and price_promo
        and 0 < price_promo < price_regular
        and promo_type in ("UNIT_DISCOUNT", "GIFT_INCLUDED", "VOLUME_TIER")
    ):
        promo_drop_pct = ((price_regular - price_promo) / price_regular) * 100.0

    hist_drop_pct = 0.0
    if history.median_30d and history.median_30d > 0 and effective_price < history.median_30d:
        hist_drop_pct = ((history.median_30d - effective_price) / history.median_30d) * 100.0

    best_drop_pct = max(promo_drop_pct, hist_drop_pct)
    # Volume promos (>5 units) shouldn't earn huge raw discount points
    if promo_type == "VOLUME_TIER" and promo_min_qty > 5:
        best_drop_pct *= 0.25
    elif promo_type == "BUNDLE_COMBO":
        best_drop_pct *= 0.35

    discount_pts = min(22.0, best_drop_pct * 0.85)
    low_bonus = 8.0 if (history.sample_count >= 3 and history.min_90d and effective_price < history.min_90d) else 0.0
    magnitude_bonus = 0.0
    if best_drop_pct >= 25:
        magnitude_bonus = 10.0
    elif best_drop_pct >= 12:
        magnitude_bonus = ((best_drop_pct - 12.0) / 13.0) * 10.0
    factor_discount = round(min(40.0, discount_pts + low_bonus + magnitude_bonus), 1)

    # 2. Cross-Distributor Arbitrage vs Competitor MPN (0 - 20 pts)
    arbitrage_pct = 0.0
    factor_arbitrage = 0.0
    if competitor_price and competitor_price > 0 and effective_price < competitor_price:
        arbitrage_pct = ((competitor_price - effective_price) / competitor_price) * 100.0
        factor_arbitrage = round(min(20.0, arbitrage_pct * 1.0), 1)

    # 3. Promo Purity / Mechanics (0 - 15 pts)
    if promo_type == "UNIT_DISCOUNT":
        factor_promo = 15.0
    elif promo_type == "GIFT_INCLUDED":
        factor_promo = 10.0
    elif promo_type == "VOLUME_TIER":
        factor_promo = 5.0 if promo_min_qty <= 5 else 0.0
    elif promo_type == "BUNDLE_COMBO":
        factor_promo = 4.0
    elif hist_drop_pct >= 10.0:
        # Base price dropped meaningfully vs history even without promo flag
        factor_promo = 12.0
    else:
        factor_promo = 0.0

    # 4. Warehouse & Courier Logistics (0 - 15 pts): Arequipa > Lima > Provinces
    if stock_arequipa > 0:
        factor_logistics = 15.0
        logistics_hub = "Arequipa"
    elif stock_lima > 0:
        factor_logistics = 12.0
        logistics_hub = "Lima"
    elif stock_other > 0:
        factor_logistics = 4.0
        logistics_hub = "Provincia"
    else:
        factor_logistics = 0.0
        logistics_hub = "Sin stock"

    # 5. Category Tier (0 - 10 pts; RAM & GPUs earn top 10/10 high priority)
    factor_category = float(HIGH_PRIORITY_POINTS if is_high_priority else TIER_POINTS.get(category_tier, 0))

    raw_total = factor_discount + factor_arbitrage + factor_promo + factor_logistics + factor_category
    # Out-of-stock listings cannot surface as actionable high-score deals
    if total_stock <= 0:
        raw_total = min(raw_total, 20.0)

    final_score = max(0, min(100, int(round(raw_total))))
    breakdown = {
        "discount_pts": factor_discount,
        "arbitrage_pts": factor_arbitrage,
        "promo_pts": factor_promo,
        "logistics_pts": factor_logistics,
        "category_pts": factor_category,
        "high_priority": bool(is_high_priority),
        "promo_drop_pct": round(promo_drop_pct, 1),
        "hist_drop_pct": round(hist_drop_pct, 1),
        "arbitrage_pct": round(arbitrage_pct, 1),
        "logistics_hub": logistics_hub,
    }
    return final_score, breakdown
