"""Endpoints for product image enrichment, on-demand lookup, stats, and safe local file serving."""

import re
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.models import DistributorListing
from app.db.session import get_db
from app.services.image_pipeline import (
    enrich_offer_images,
    get_image_cache_stats,
    get_images_dir,
    recover_listing_image,
)

router = APIRouter(prefix="/api/images", tags=["images"])

SAFE_FILENAME_RE = re.compile(r"^listing_\d+\.webp$")


@router.get("/stats")
def image_stats(db: Session = Depends(get_db)) -> dict:
    """Return local product image cache coverage across active deals and catalog."""
    return get_image_cache_stats(db)


@router.post("/enrich")
def trigger_image_enrichment(
    min_score: int = Query(default=40, ge=0, le=100),
    limit: int = Query(default=20, ge=1, le=250),
    priority_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """Batch recover & cache images locally for current top offers missing a local image."""
    return enrich_offer_images(
        db,
        min_score=min_score,
        limit=limit,
        in_stock_only=True,
        priority_only=priority_only,
    )


@router.post("/fetch/{listing_id}")
def fetch_single_listing_image(
    listing_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """Fetch and locally cache the product photo for a single listing on demand."""
    listing = db.get(DistributorListing, listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    res = recover_listing_image(db, listing, force_refresh=force, allow_web_search=True)
    return {
        "listing_id": res.listing_id,
        "status": res.status,
        "source_type": res.source_type,
        "local_image_url": res.local_image_url,
        "width": res.width,
        "height": res.height,
        "size_bytes": res.size_bytes,
        "error_message": res.error_message,
    }


@router.get("/file/{filename}")
def serve_local_image(filename: str) -> FileResponse:
    """Safely serve validated cached WebP product images from local storage."""
    if not SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")

    images_dir = get_images_dir().resolve()
    target = (images_dir / filename).resolve()
    if target.parent != images_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Imagen no encontrada")

    return FileResponse(
        target,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )
