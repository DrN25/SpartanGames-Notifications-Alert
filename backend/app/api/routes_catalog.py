"""Catalog exploration, cross-distributor MPN comparison, and price history endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.api.routes_deals import _serialize_listing, load_cached_images_map
from app.db.models import Distributor, DistributorListing, PriceSnapshot
from app.db.session import get_db

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("")
def search_catalog(
    q: str | None = Query(default=None),
    distributor: str = Query(default="all", pattern="^(all|deltron|ingram)$"),
    tier: str = Query(default="all", pattern="^(all|core|extended|software|accessories_other)$"),
    category: str | None = Query(default=None),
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
    img_map = load_cached_images_map(db, [l.id for l, _ in rows])
    return {"total": total, "items": [_serialize_listing(l, dcode, cached_img=img_map.get(l.id)) for l, dcode in rows]}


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
    snapshots = db.scalars(
        select(PriceSnapshot)
        .where(PriceSnapshot.listing_id == listing.id)
        .order_by(asc(PriceSnapshot.captured_at))
        .limit(180)
    ).all()

    peers = []
    if listing.master_product_id:
        peer_rows = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.master_product_id == listing.master_product_id)
        ).all()
        peers = [_serialize_listing(p, pc) for p, pc in peer_rows]

    img_map = load_cached_images_map(db, [listing.id] + [p["id"] for p in peers])
    return {
        "item": _serialize_listing(listing, dcode, cached_img=img_map.get(listing.id)),
        "history": [
            {
                "captured_at": s.captured_at.isoformat(),
                "price_regular": s.price_regular,
                "price_promo": s.price_promo,
                "effective_price": s.effective_price,
                "stock_total": s.stock_total,
                "stock_arequipa": s.stock_arequipa,
                "stock_lima": s.stock_lima,
                "deal_score": s.deal_score,
            }
            for s in snapshots
        ],
        "cross_distributor_matches": peers,
    }
