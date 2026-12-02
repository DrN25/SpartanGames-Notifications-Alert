"""Catalog exploration, cross-distributor MPN comparison, and price history endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.api.routes_deals import _serialize_listing, load_cached_images_map, load_sparklines_map
from app.db.models import Distributor, DistributorListing, PriceSnapshot
from app.db.session import get_db
from app.intelligence.categories import HIGH_PRIORITY_CATEGORIES
from app.intelligence.preferences import load_preference_model, score_listing_for_user

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("")
def search_catalog(
    q: str | None = Query(default=None),
    distributor: str = Query(default="all", pattern="^(all|deltron|ingram)$"),
    tier: str = Query(default="all", pattern="^(all|core|extended|software|accessories_other)$"),
    category: str | None = Query(default=None),
    priority_only: bool = Query(default=False),
    in_stock_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    """Search across all stored SKUs with sorting by Deal Score."""
    stmt = (
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.is_active.is_(True))
    )
    if distributor != "all":
        stmt = stmt.where(Distributor.code == distributor)
    if tier != "all":
        stmt = stmt.where(DistributorListing.category_tier == tier)
    if category:
        stmt = stmt.where(DistributorListing.category_name == category)
    if priority_only:
        stmt = stmt.where(DistributorListing.category_name.in_(HIGH_PRIORITY_CATEGORIES))
    if in_stock_only:
        stmt = stmt.where(DistributorListing.latest_stock_total > 0)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            DistributorListing.title.ilike(like)
            | DistributorListing.dist_sku.ilike(like)
            | DistributorListing.part_number.ilike(like)
            | DistributorListing.brand_raw.ilike(like)
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(desc(DistributorListing.latest_deal_score), asc(DistributorListing.latest_effective_price))
        .limit(limit)
        .offset(offset)
    ).all()
    listing_ids = [l.id for l, _ in rows]
    img_map = load_cached_images_map(db, listing_ids)
    spark_map = load_sparklines_map(db, listing_ids)
    pref_model = load_preference_model(db)
    return {
        "total": total,
        "profile_confidence_pct": round(pref_model.confidence * 100),
        "items": [
            _serialize_listing(
                l,
                dcode,
                cached_img=img_map.get(l.id),
                sparklines=spark_map.get(l.id),
                pref_info=score_listing_for_user(l, pref_model),
            )
            for l, dcode in rows
        ],
    }


@router.get("/{listing_id}")
def get_listing_detail(listing_id: int, db: Session = Depends(get_db)) -> dict:
    """Return full listing details, 90-day snapshot history, and cross-distributor MPN peers."""
    row = db.execute(
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.id == listing_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    listing, dcode = row
    desc_snapshots = db.scalars(
        select(PriceSnapshot)
        .where(PriceSnapshot.listing_id == listing.id)
        .order_by(desc(PriceSnapshot.captured_at), desc(PriceSnapshot.id))
        .limit(180)
    ).all()
    snapshots = list(reversed(desc_snapshots))

    peers = []
    if listing.master_product_id:
        peer_rows = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.master_product_id == listing.master_product_id)
        ).all()
        peers = [_serialize_listing(p, pc) for p, pc in peer_rows]

    img_map = load_cached_images_map(db, [listing.id] + [p["id"] for p in peers])
    spark_map = load_sparklines_map(db, [listing.id])
    pref_model = load_preference_model(db)
    pref_info = score_listing_for_user(listing, pref_model)

    totals = [s.stock_total for s in snapshots]
    aqps = [s.stock_arequipa for s in snapshots]
    limas = [s.stock_lima for s in snapshots]
    effs = [s.effective_price for s in snapshots if s.effective_price is not None]

    stock_summary = {
        "points_count": len(snapshots),
        "current_total": listing.latest_stock_total,
        "current_arequipa": listing.latest_stock_arequipa,
        "current_lima": listing.latest_stock_lima,
        "min_total": min(totals) if totals else listing.latest_stock_total,
        "max_total": max(totals) if totals else listing.latest_stock_total,
        "delta_total_vs_prev": (totals[-1] - totals[-2]) if len(totals) >= 2 else 0,
        "delta_aqp_vs_prev": (aqps[-1] - aqps[-2]) if len(aqps) >= 2 else 0,
        "delta_lima_vs_prev": (limas[-1] - limas[-2]) if len(limas) >= 2 else 0,
    }
    price_summary = {
        "points_count": len(effs),
        "min_effective": min(effs) if effs else listing.latest_effective_price,
        "max_effective": max(effs) if effs else listing.latest_effective_price,
        "avg_effective": round(sum(effs) / len(effs), 2) if effs else listing.latest_effective_price,
        "drop_vs_first_pct": (
            round(((effs[-1] - effs[0]) / effs[0]) * 100.0, 1)
            if len(effs) >= 2 and effs[0] > 0
            else 0.0
        ),
    }

    return {
        "item": _serialize_listing(
            listing,
            dcode,
            cached_img=img_map.get(listing.id),
            sparklines=spark_map.get(listing.id),
            pref_info=pref_info,
        ),
        "history": [
            {
                "captured_at": s.captured_at.isoformat(),
                "price_regular": s.price_regular,
                "price_promo": s.price_promo,
                "effective_price": s.effective_price,
                "stock_total": s.stock_total,
                "stock_arequipa": s.stock_arequipa,
                "stock_lima": s.stock_lima,
                "stock_other": s.stock_other,
                "deal_score": s.deal_score,
            }
            for s in snapshots
        ],
        "stock_summary": stock_summary,
        "price_summary": price_summary,
        "cross_distributor_matches": peers,
    }
