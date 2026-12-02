"""Endpoints for ranked deal opportunities, score breakdown, and summary stats."""

from datetime import timedelta
from fastapi import APIRouter, Depends, Query
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.connectors.deltron import _as_utc
from app.db.models import Distributor, DistributorListing, MasterProduct, PriceSnapshot, ProductImage
from app.db.session import get_db
from app.intelligence.categories import HIGH_PRIORITY_CATEGORIES, is_high_priority_hardware
from app.intelligence.preferences import (
    LoadedPreferenceModel,
    load_preference_model,
    score_listing_for_user,
)
from app.services.image_pipeline import is_placeholder_image_url
from app.services.market_history import format_lima_short, lima_date

router = APIRouter(prefix="/api/deals", tags=["deals"])


def load_cached_images_map(db: Session, listing_ids: list[int]) -> dict[int, ProductImage]:
    if not listing_ids:
        return {}
    imgs = db.scalars(select(ProductImage).where(ProductImage.listing_id.in_(listing_ids))).all()
    return {img.listing_id: img for img in imgs}


_PRICE_DIFF_EPSILON = 0.01
_RECENT_CHANGE_WINDOW = timedelta(hours=72)


def _compute_price_change_signal(
    price_points: list[tuple[object, float]],
) -> dict:
    """
    Compare latest effective price against the most recent distinct price when the transition
    occurred within the last 72h (avoiding false 'unchanged' when change happened earlier today/yesterday).
    """
    if len(price_points) < 2:
        return {
            "status": "unchanged",
            "delta_usd": 0.0,
            "delta_pct": 0.0,
            "ref_price": price_points[-1][1] if price_points else None,
            "ref_date_lima": format_lima_short(price_points[-1][0]) if price_points else None,
            "changed_at_lima": None,
            "points_count": len(price_points),
        }

    curr_at = _as_utc(price_points[-1][0])
    curr_price = float(price_points[-1][1])
    streak_start_at = curr_at
    prior_ref: tuple[object, float] | None = None
    for ts, price in reversed(price_points[:-1]):
        if abs(float(price) - curr_price) >= _PRICE_DIFF_EPSILON:
            prior_ref = (ts, float(price))
            break
        streak_start_at = _as_utc(ts) or streak_start_at

    if prior_ref is not None and curr_at is not None and streak_start_at is not None:
        ref_at = _as_utc(prior_ref[0])
        ref_price = prior_ref[1]
        if (curr_at - streak_start_at) <= _RECENT_CHANGE_WINDOW:
            delta_usd = round(curr_price - ref_price, 2)
            delta_pct = round(((curr_price - ref_price) / ref_price) * 100.0, 2) if ref_price > 0 else 0.0
            return {
                "status": "dropped" if delta_usd < 0 else "increased",
                "delta_usd": delta_usd,
                "delta_pct": delta_pct,
                "ref_price": round(ref_price, 2),
                "ref_date_lima": format_lima_short(ref_at),
                "changed_at_lima": format_lima_short(streak_start_at),
                "points_count": len(price_points),
            }

    return {
        "status": "unchanged",
        "delta_usd": 0.0,
        "delta_pct": 0.0,
        "ref_price": round(curr_price, 2),
        "ref_date_lima": format_lima_short(price_points[-2][0]),
        "changed_at_lima": None,
        "points_count": len(price_points),
    }


def load_sparklines_map(db: Session, listing_ids: list[int], max_points: int = 14) -> dict[int, dict]:
    """Batch-load recent price & stock trace arrays and dated price-change signal per listing."""
    if not listing_ids:
        return {}
    rows = db.execute(
        select(
            PriceSnapshot.listing_id,
            PriceSnapshot.effective_price,
            PriceSnapshot.stock_total,
            PriceSnapshot.stock_arequipa,
            PriceSnapshot.captured_at,
        )
        .where(PriceSnapshot.listing_id.in_(listing_ids))
        .order_by(asc(PriceSnapshot.captured_at), asc(PriceSnapshot.id))
    ).all()

    grouped: dict[int, dict] = {}
    for lid, eff, stock_tot, stock_aqp, captured_at in rows:
        bucket = grouped.setdefault(
            lid,
            {
                "price_trend": [],
                "price_trend_dates": [],
                "stock_trend": [],
                "aqp_trend": [],
                "_price_points": [],
            },
        )
        if eff is not None:
            eff_val = round(float(eff), 2)
            bucket["price_trend"].append(eff_val)
            bucket["price_trend_dates"].append(format_lima_short(captured_at) or "")
            bucket["_price_points"].append((captured_at, eff_val))
        bucket["stock_trend"].append(int(stock_tot or 0))
        bucket["aqp_trend"].append(int(stock_aqp or 0))

    for bucket in grouped.values():
        pts = bucket.pop("_price_points")
        bucket["price_change"] = _compute_price_change_signal(pts)
        bucket["price_trend"] = bucket["price_trend"][-max_points:]
        bucket["price_trend_dates"] = bucket["price_trend_dates"][-max_points:]
        bucket["stock_trend"] = bucket["stock_trend"][-max_points:]
        bucket["aqp_trend"] = bucket["aqp_trend"][-max_points:]
    return grouped


def _serialize_listing(
    listing: DistributorListing,
    dist_code: str,
    competitor: dict | None = None,
    cached_img: ProductImage | None = None,
    sparklines: dict | None = None,
    pref_info: dict | None = None,
) -> dict:
    local_image_url = (
        f"/api/images/file/{cached_img.local_filename}"
        if cached_img and cached_img.status == "cached" and cached_img.local_filename
        else None
    )
    cleaned_image_url = None if is_placeholder_image_url(listing.image_url) else listing.image_url
    high_prio = bool((listing.latest_score_breakdown or {}).get("high_priority")) or is_high_priority_hardware(
        listing.category_name, listing.title
    )
    pref = pref_info or {}
    return {
        "id": listing.id,
        "distributor": dist_code,
        "dist_sku": listing.dist_sku,
        "mini_code": listing.mini_code,
        "part_number": listing.part_number,
        "brand": listing.brand_raw,
        "title": listing.title,
        "description_small": listing.description_small,
        "category_name": listing.category_name,
        "subcategory_name": listing.subcategory_name,
        "category_tier": listing.category_tier,
        "is_high_priority": high_prio,
        "condition_name": listing.condition_name,
        "warranty": listing.warranty,
        "url": listing.url,
        "image_url": cleaned_image_url,
        "local_image_url": local_image_url,
        "image_source": cached_img.source_type if cached_img and cached_img.status == "cached" else None,
        "price_regular": listing.latest_price_regular,
        "price_promo": listing.latest_price_promo,
        "effective_price": listing.latest_effective_price,
        "fx_rate_pen": listing.latest_fx_rate_pen,
        "promo_type": listing.latest_promo_type,
        "promo_min_qty": listing.latest_promo_min_qty,
        "promo_text": listing.latest_promo_text,
        "stock_total": listing.latest_stock_total,
        "stock_arequipa": listing.latest_stock_arequipa,
        "stock_lima": listing.latest_stock_lima,
        "stock_other": listing.latest_stock_other,
        "warehouses": listing.latest_warehouses_json or [],
        "transit": listing.latest_transit_json or [],
        "deal_score": listing.latest_deal_score,
        "preference_score": pref.get("preference_score", 0),
        "recommended_score": pref.get("recommended_score", listing.latest_deal_score),
        "preference_reasons": pref.get("reasons", []),
        "user_views": pref.get("user_views", 0),
        "score_breakdown": listing.latest_score_breakdown or {},
        "synced_at": listing.latest_synced_at.isoformat() if listing.latest_synced_at else None,
        "competitor": competitor,
        "price_trend": (sparklines or {}).get("price_trend", []),
        "price_trend_dates": (sparklines or {}).get("price_trend_dates", []),
        "price_change": (sparklines or {}).get("price_change"),
        "stock_trend": (sparklines or {}).get("stock_trend", []),
        "aqp_trend": (sparklines or {}).get("aqp_trend", []),
    }


def apply_listing_search_filter(stmt, q: str | None):
    """Apply multi-token case-insensitive matching across SKU, MPN, mini_code, brand, category, and title."""
    cleaned = (q or "").strip()
    if not cleaned:
        return stmt
    for token in cleaned.split()[:6]:
        like = f"%{token}%"
        stmt = stmt.where(
            DistributorListing.title.ilike(like)
            | DistributorListing.dist_sku.ilike(like)
            | DistributorListing.mini_code.ilike(like)
            | DistributorListing.part_number.ilike(like)
            | DistributorListing.brand_raw.ilike(like)
            | DistributorListing.category_name.ilike(like)
            | DistributorListing.subcategory_name.ilike(like)
        )
    return stmt


@router.get("")
def list_deals(
    min_score: int = Query(default=0, ge=0, le=100),
    hub: str = Query(default="all", pattern="^(all|arequipa|lima|arequipa_lima)$"),
    unit_only: bool = Query(default=False),
    priority_only: bool = Query(default=False),
    in_stock_only: bool = Query(default=True),
    tier: str = Query(default="all", pattern="^(all|core|extended|software|accessories_other)$"),
    category: str | None = Query(default=None),
    sort_by: str = Query(default="deal_score", pattern="^(deal_score|recommended|preference|stock_aqp|price_asc)$"),
    q: str | None = Query(default=None),
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    """Return ranked deal opportunities filtered by score, hub, priority, and learned user preferences."""
    stmt = (
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.is_active.is_(True), DistributorListing.latest_deal_score >= min_score)
    )
    if in_stock_only:
        stmt = stmt.where(DistributorListing.latest_stock_total > 0)
    if hub == "arequipa":
        stmt = stmt.where(DistributorListing.latest_stock_arequipa > 0)
    elif hub == "lima":
        stmt = stmt.where(DistributorListing.latest_stock_lima > 0)
    elif hub == "arequipa_lima":
        stmt = stmt.where((DistributorListing.latest_stock_arequipa + DistributorListing.latest_stock_lima) > 0)
    if unit_only:
        stmt = stmt.where(
            DistributorListing.latest_promo_type.in_(("UNIT_DISCOUNT", "GIFT_INCLUDED", "NO_PROMO"))
        )
    if priority_only:
        stmt = stmt.where(DistributorListing.category_name.in_(HIGH_PRIORITY_CATEGORIES))
    if tier != "all":
        stmt = stmt.where(DistributorListing.category_tier == tier)
    if category:
        stmt = stmt.where(DistributorListing.category_name == category)
    stmt = apply_listing_search_filter(stmt, q)

    pref_model: LoadedPreferenceModel = load_preference_model(db)
    pref_map: dict[int, dict] = {}

    if sort_by in ("recommended", "preference") and pref_model.confidence > 0:
        all_rows = db.execute(stmt).all()
        total = len(all_rows)
        scored_rows: list[tuple[DistributorListing, str, dict]] = []
        for listing, dcode in all_rows:
            pinfo = score_listing_for_user(listing, pref_model)
            pref_map[listing.id] = pinfo
            scored_rows.append((listing, dcode, pinfo))

        if sort_by == "preference":
            scored_rows.sort(
                key=lambda tup: (
                    tup[2]["preference_score"],
                    tup[0].latest_deal_score,
                    tup[0].latest_stock_arequipa,
                ),
                reverse=True,
            )
        else:
            scored_rows.sort(
                key=lambda tup: (
                    tup[2]["recommended_score"],
                    tup[2]["preference_score"],
                    tup[0].latest_deal_score,
                    tup[0].latest_stock_arequipa,
                ),
                reverse=True,
            )
        rows = [(l, d) for l, d, _ in scored_rows[offset : offset + limit]]
    else:
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        if sort_by == "stock_aqp":
            order_cols = (desc(DistributorListing.latest_stock_arequipa), desc(DistributorListing.latest_deal_score))
        elif sort_by == "price_asc":
            order_cols = (asc(DistributorListing.latest_effective_price), desc(DistributorListing.latest_deal_score))
        else:
            order_cols = (desc(DistributorListing.latest_deal_score), desc(DistributorListing.latest_stock_arequipa))
        rows = db.execute(stmt.order_by(*order_cols).limit(limit).offset(offset)).all()
        for listing, _ in rows:
            pref_map[listing.id] = score_listing_for_user(listing, pref_model)

    master_ids = [l.master_product_id for l, _ in rows if l.master_product_id]
    comp_map: dict[int, list[dict]] = {}
    if master_ids:
        peers = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.master_product_id.in_(master_ids))
        ).all()
        for peer, pcode in peers:
            if peer.master_product_id:
                comp_map.setdefault(peer.master_product_id, []).append(
                    {
                        "listing_id": peer.id,
                        "distributor": pcode,
                        "dist_sku": peer.dist_sku,
                        "effective_price": peer.latest_effective_price,
                        "stock_total": peer.latest_stock_total,
                    }
                )

    listing_ids = [l.id for l, _ in rows]
    img_map = load_cached_images_map(db, listing_ids)
    spark_map = load_sparklines_map(db, listing_ids)
    items = []
    for listing, dcode in rows:
        competitor = None
        if listing.master_product_id:
            others = [p for p in comp_map.get(listing.master_product_id, []) if p["listing_id"] != listing.id]
            if others:
                competitor = min(others, key=lambda p: p["effective_price"] or 999999)
        items.append(
            _serialize_listing(
                listing,
                dcode,
                competitor,
                img_map.get(listing.id),
                spark_map.get(listing.id),
                pref_map.get(listing.id),
            )
        )

    return {
        "total": total,
        "profile_confidence_pct": round(pref_model.confidence * 100),
        "items": items,
    }


@router.get("/stats")
def dashboard_stats(db: Session = Depends(get_db)) -> dict:
    """High-level KPIs for the dashboard header."""
    total_skus = db.scalar(select(func.count(DistributorListing.id))) or 0
    in_stock = db.scalar(select(func.count(DistributorListing.id)).where(DistributorListing.latest_stock_total > 0)) or 0
    aqp_stock = db.scalar(select(func.count(DistributorListing.id)).where(DistributorListing.latest_stock_arequipa > 0)) or 0
    lima_stock = db.scalar(select(func.count(DistributorListing.id)).where(DistributorListing.latest_stock_lima > 0)) or 0
    unit_deals = (
        db.scalar(
            select(func.count(DistributorListing.id)).where(
                DistributorListing.latest_stock_total > 0,
                DistributorListing.latest_promo_type.in_(("UNIT_DISCOUNT", "GIFT_INCLUDED")),
            )
        )
        or 0
    )
    high_score_deals = (
        db.scalar(
            select(func.count(DistributorListing.id)).where(
                DistributorListing.latest_stock_total > 0,
                DistributorListing.latest_deal_score >= 60,
            )
        )
        or 0
    )
    high_priority_in_stock = (
        db.scalar(
            select(func.count(DistributorListing.id)).where(
                DistributorListing.latest_stock_total > 0,
                DistributorListing.category_name.in_(HIGH_PRIORITY_CATEGORIES),
            )
        )
        or 0
    )
    matched_products = (
        db.scalar(
            select(func.count(MasterProduct.id)).where(
                MasterProduct.id.in_(
                    select(DistributorListing.master_product_id)
                    .group_by(DistributorListing.master_product_id)
                    .having(func.count(func.distinct(DistributorListing.distributor_id)) > 1)
                )
            )
        )
        or 0
    )
    categories = [
        {"name": name, "count": cnt}
        for name, cnt in db.execute(
            select(DistributorListing.category_name, func.count(DistributorListing.id))
            .where(DistributorListing.category_name.is_not(None))
            .group_by(DistributorListing.category_name)
            .order_by(desc(func.count(DistributorListing.id)))
        ).all()
    ]
    return {
        "total_skus": total_skus,
        "in_stock": in_stock,
        "arequipa_in_stock": aqp_stock,
        "lima_in_stock": lima_stock,
        "unit_deals": unit_deals,
        "high_score_deals": high_score_deals,
        "high_priority_in_stock": high_priority_in_stock,
        "cross_matched_products": matched_products,
        "categories": categories,
    }
