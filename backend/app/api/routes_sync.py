"""Manual catalog sync, quota inspection, and live single-SKU lookup endpoints."""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.connectors.deltron import DeltronClient
from app.connectors.ingram import IngramClient
from app.db.models import Distributor, DistributorListing, PriceSnapshot, SyncRun
from app.db.session import get_db
from app.intelligence.categories import is_high_priority_hardware
from app.intelligence.scorer import HistoricalStats, compute_deal_score, compute_effective_price
from app.services.sync_service import sync_deltron, sync_ingram

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/status")
def get_sync_status(db: Session = Depends(get_db)) -> dict:
    """Return distributor configuration status, Deltron quota accounting, and recent sync runs."""
    deltron = DeltronClient()
    ingram = IngramClient()
    runs = db.scalars(select(SyncRun).order_by(desc(SyncRun.started_at)).limit(15)).all()
    return {
        "deltron": {
            "configured": deltron.is_configured(),
            "quota": deltron.get_quota_status(db),
        },
        "ingram": {
            "configured": ingram.is_configured(),
            "env": ingram.settings.ingram_env,
            "customer_number": ingram.settings.ingram_customer_number,
        },
        "recent_runs": [
            {
                "id": r.id,
                "distributor": r.distributor_code,
                "trigger_type": r.trigger_type,
                "endpoint": r.endpoint,
                "status": r.status,
                "items_fetched": r.items_fetched,
                "items_in_stock": r.items_in_stock,
                "promos_found": r.promos_found,
                "top_score": r.top_score,
                "error_message": r.error_message,
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in runs
        ],
    }


@router.post("/deltron")
def trigger_deltron_sync(use_cache: bool = False, db: Session = Depends(get_db)) -> dict:
    """Manually trigger full Deltron catalog sync (or load local cached JSON for zero-quota testing)."""
    try:
        return sync_deltron(db, trigger_type="manual", use_cache_if_exists=use_cache)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/ingram")
def trigger_ingram_sync(db: Session = Depends(get_db)) -> dict:
    """Manually trigger Ingram Micro catalog + batched P&A sync."""
    try:
        return sync_ingram(db, trigger_type="manual")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/live/{listing_id}")
def refresh_live_sku(listing_id: int, db: Session = Depends(get_db)) -> dict:
    """Fetch real-time price and stock for a single listing without touching daily catalog quota."""
    row = db.execute(
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.id == listing_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    listing, dcode = row
    try:
        if dcode == "deltron":
            live = DeltronClient().fetch_live_sku(db, listing.dist_sku)
            promo_type = listing.latest_promo_type or "NO_PROMO"
            eff = compute_effective_price(live["price_regular"], live["price_promo"], promo_type)
            score, breakdown = compute_deal_score(
                price_regular=live["price_regular"],
                price_promo=live["price_promo"],
                effective_price=eff,
                promo_type=promo_type,
                promo_min_qty=listing.latest_promo_min_qty,
                stock_arequipa=live["stock_arequipa"],
                stock_lima=live["stock_lima"],
                stock_other=live["stock_other"],
                category_tier=listing.category_tier,
                history=HistoricalStats(),
                is_high_priority=is_high_priority_hardware(listing.category_name, listing.title),
            )
            now_utc = datetime.now(timezone.utc)
            listing.latest_price_regular = live["price_regular"]
            listing.latest_price_promo = live["price_promo"]
            listing.latest_effective_price = eff
            listing.latest_stock_arequipa = live["stock_arequipa"]
            listing.latest_stock_lima = live["stock_lima"]
            listing.latest_stock_other = live["stock_other"]
            listing.latest_stock_total = live["stock_total"]
            listing.latest_warehouses_json = live["warehouses"]
            listing.latest_deal_score = score
            listing.latest_score_breakdown = breakdown
            listing.latest_synced_at = now_utc
            db.add(
                PriceSnapshot(
                    listing=listing,
                    captured_at=now_utc,
                    currency="USD",
                    fx_rate_pen=listing.latest_fx_rate_pen,
                    price_regular=live["price_regular"],
                    price_promo=live["price_promo"],
                    effective_price=eff,
                    promo_type=promo_type,
                    promo_min_qty=listing.latest_promo_min_qty,
                    promo_text=listing.latest_promo_text,
                    stock_total=live["stock_total"],
                    stock_arequipa=live["stock_arequipa"],
                    stock_lima=live["stock_lima"],
                    stock_other=live["stock_other"],
                    deal_score=score,
                    score_breakdown_json=breakdown,
                )
            )
            db.commit()
            return {"distributor": "deltron", "live": live}

        ingram = IngramClient()
        pna_rows = ingram.fetch_price_and_availability(db, [listing.dist_sku])
        return {"distributor": "ingram", "live": pna_rows[0] if pna_rows else {}}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
