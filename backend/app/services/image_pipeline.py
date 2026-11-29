"""Secure product image discovery, SSRF-safe download, Pillow sanitization, and local disk caching."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import io
import ipaddress
from pathlib import Path
import re
import socket
from urllib.parse import urljoin, urlparse

from ddgs import DDGS
import httpx
from PIL import Image, ImageStat, UnidentifiedImageError
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import DistributorListing, ProductImage

Image.MAX_IMAGE_PIXELS = 25_000_000

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_DIMENSION_PX = 640
MIN_DIMENSION_PX = 80
REQUEST_TIMEOUT_SEC = 10.0

PLACEHOLDER_PATTERNS = (
    "blanco.jpg",
    "sin_imagen",
    "no-image",
    "noimage",
    "placeholder",
)


class ImagePipelineError(RuntimeError):
    """Raised when an external image fails security, network, or format validation."""


def get_images_dir() -> Path:
    images_dir = get_settings().data_dir / "product_images"
    images_dir.mkdir(parents=True, exist_ok=True)
    return images_dir


def is_placeholder_image_url(url: str | None) -> bool:
    """Return True for empty URLs or known Deltron blanco.jpg placeholders."""
    if not url or not url.strip():
        return True
    lower = url.strip().lower()
    if lower.startswith("data:"):
        return True
    return any(pat in lower for pat in PLACEHOLDER_PATTERNS)


def validate_public_http_url(url: str) -> str:
    """Validate URL scheme and verify resolved IPs are public (blocks SSRF against private networks)."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ImagePipelineError("Esquema de URL no permitido (solo HTTP/HTTPS).")
    hostname = parsed.hostname
    if not hostname:
        raise ImagePipelineError("URL inválida: sin hostname.")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ImagePipelineError(f"No se pudo resolver el dominio de la imagen: {hostname}") from exc

    if not addr_infos:
        raise ImagePipelineError(f"Sin direcciones IP válidas para {hostname}")

    for info in addr_infos:
        ip_str = info[4][0].split("%")[0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ImagePipelineError(f"Acceso bloqueado a red interna o reservada ({ip_str}).")

    return cleaned


def _download_bytes_safely(url: str, max_redirects: int = 2) -> bytes:
    """Stream external image with hop-by-hop SSRF validation and strict byte limit."""
    current_url = validate_public_http_url(url)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
    }

    with httpx.Client(timeout=REQUEST_TIMEOUT_SEC, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            with client.stream("GET", current_url, headers=headers) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise ImagePipelineError("Redirección HTTP sin cabecera Location.")
                    current_url = validate_public_http_url(urljoin(current_url, location))
                    continue

                if resp.status_code != 200:
                    raise ImagePipelineError(f"HTTP {resp.status_code} al descargar imagen.")

                ctype = (resp.headers.get("content-type") or "").lower()
                if ctype and not (
                    ctype.startswith("image/") or "application/octet-stream" in ctype
                ):
                    raise ImagePipelineError(f"Tipo de contenido no es imagen: {ctype}")

                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_IMAGE_BYTES:
                        raise ImagePipelineError("La imagen excede el límite máximo de 4 MB.")
                return bytes(buf)

    raise ImagePipelineError("Demasiadas redirecciones al descargar la imagen.")


def sanitize_and_convert_webp(raw_bytes: bytes) -> tuple[bytes, int, int]:
    """Validate actual image bytes with Pillow, reject blank/tiny images, and save clean WebP."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img_check:
            fmt = (img_check.format or "").upper()
            if fmt not in {"JPEG", "JPG", "PNG", "WEBP", "BMP"}:
                raise ImagePipelineError(f"Formato no permitido: {fmt or 'desconocido'}")
            img_check.verify()
    except ImagePipelineError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImagePipelineError(f"Archivo de imagen inválido o corrupto: {exc}") from exc

    with Image.open(io.BytesIO(raw_bytes)) as img:
        w, h = img.size
        if w < MIN_DIMENSION_PX or h < MIN_DIMENSION_PX:
            raise ImagePipelineError(f"Imagen demasiado pequeña ({w}x{h}px).")

        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.split()[-1])
            clean_img = canvas
        elif img.mode != "RGB":
            clean_img = img.convert("RGB")
        else:
            clean_img = img.copy()

        # Reject solid blank white placeholder canvases
        stat = ImageStat.Stat(clean_img)
        if max(stat.stddev) < 2.5 and min(stat.mean) > 248:
            raise ImagePipelineError("Imagen descartada por ser un recuadro en blanco.")

        clean_img.thumbnail((MAX_DIMENSION_PX, MAX_DIMENSION_PX), Image.Resampling.LANCZOS)
        out_w, out_h = clean_img.size

        out_buf = io.BytesIO()
        clean_img.save(out_buf, format="WEBP", quality=84, method=4)
        return out_buf.getvalue(), out_w, out_h


def _build_search_query(listing: DistributorListing) -> str:
    brand_raw = (listing.brand_raw or "").split("-")[0].strip()
    mpn = (listing.part_number or "").strip()
    title_words = re.sub(r"[/|]+", " ", listing.title or "").split()
    clean_words = [w for w in title_words[:5] if len(w) > 1 and not w.upper().startswith("PRECIO")]

    parts: list[str] = []
    if brand_raw and brand_raw.upper() not in ("GENERICO", "SIN MARCA"):
        parts.append(brand_raw)
    if mpn and mpn.upper() != (listing.dist_sku or "").upper():
        parts.append(mpn)
    parts.extend(clean_words[:4])
    return " ".join(parts).strip() or listing.title[:60]


def search_web_image_urls(listing: DistributorListing, max_results: int = 5) -> list[str]:
    """Search public web images via DuckDuckGo using Brand + MPN + Title keywords."""
    query = _build_search_query(listing)
    try:
        rows = DDGS().images(query, max_results=max_results)
    except Exception:
        return []

    candidates: list[str] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        url = (row.get("image") or "").strip()
        width = int(row.get("width") or 0)
        height = int(row.get("height") or 0)
        if not url or is_placeholder_image_url(url):
            continue
        if (width and width < MIN_DIMENSION_PX) or (height and height < MIN_DIMENSION_PX):
            continue
        if url.lower().endswith(".svg"):
            continue
        candidates.append(url)
    return candidates


@dataclass
class CachedImageResult:
    listing_id: int
    status: str
    source_type: str
    local_image_url: str | None
    source_url: str | None
    width: int | None
    height: int | None
    size_bytes: int | None
    error_message: str | None = None


def recover_listing_image(
    db: Session,
    listing: DistributorListing,
    *,
    force_refresh: bool = False,
    allow_web_search: bool = True,
) -> CachedImageResult:
    """Download, validate, and persist a product image locally for a single listing."""
    images_dir = get_images_dir()
    existing = db.scalar(select(ProductImage).where(ProductImage.listing_id == listing.id))

    if (
        existing
        and not force_refresh
        and existing.status == "cached"
        and existing.local_filename
        and (images_dir / existing.local_filename).exists()
    ):
        return CachedImageResult(
            listing_id=listing.id,
            status="cached",
            source_type=existing.source_type,
            local_image_url=f"/api/images/file/{existing.local_filename}",
            source_url=existing.source_url,
            width=existing.width,
            height=existing.height,
            size_bytes=existing.size_bytes,
        )

    candidates: list[tuple[str, str]] = []
    if not is_placeholder_image_url(listing.image_url):
        candidates.append((listing.distributor.code if listing.distributor else "deltron", listing.image_url or ""))

    if allow_web_search:
        for web_url in search_web_image_urls(listing, max_results=5):
            candidates.append(("web_search", web_url))

    last_error = "No se encontró ninguna imagen válida."
    for src_type, cand_url in candidates:
        try:
            raw = _download_bytes_safely(cand_url)
            webp_bytes, out_w, out_h = sanitize_and_convert_webp(raw)
            filename = f"listing_{listing.id}.webp"
            target_path = images_dir / filename
            target_path.write_bytes(webp_bytes)

            if existing is None:
                existing = ProductImage(listing_id=listing.id, source_type=src_type)
                db.add(existing)

            existing.source_type = src_type
            existing.source_url = cand_url[:980]
            existing.local_filename = filename
            existing.content_type = "image/webp"
            existing.width = out_w
            existing.height = out_h
            existing.size_bytes = len(webp_bytes)
            existing.status = "cached"
            existing.error_message = None
            existing.fetched_at = datetime.now(timezone.utc)
            db.commit()

            return CachedImageResult(
                listing_id=listing.id,
                status="cached",
                source_type=src_type,
                local_image_url=f"/api/images/file/{filename}",
                source_url=existing.source_url,
                width=out_w,
                height=out_h,
                size_bytes=len(webp_bytes),
            )
        except Exception as exc:
            last_error = str(exc)
            continue

    if existing is None:
        existing = ProductImage(listing_id=listing.id, source_type="web_search")
        db.add(existing)
    existing.status = "not_found"
    existing.error_message = last_error[:500]
    existing.fetched_at = datetime.now(timezone.utc)
    db.commit()

    return CachedImageResult(
        listing_id=listing.id,
        status="not_found",
        source_type="web_search",
        local_image_url=None,
        source_url=None,
        width=None,
        height=None,
        size_bytes=None,
        error_message=last_error,
    )


def enrich_offer_images(
    db: Session,
    *,
    min_score: int = 40,
    limit: int = 20,
    in_stock_only: bool = True,
) -> dict:
    """Fetch and locally cache images for top active deals lacking cached photos."""
    cached_subq = select(ProductImage.listing_id).where(ProductImage.status == "cached")
    stmt = (
        select(DistributorListing)
        .where(
            DistributorListing.is_active.is_(True),
            DistributorListing.latest_deal_score >= min_score,
            ~DistributorListing.id.in_(cached_subq),
        )
    )
    if in_stock_only:
        stmt = stmt.where(DistributorListing.latest_stock_total > 0)

    candidates = db.scalars(
        stmt.order_by(
            desc(DistributorListing.latest_deal_score),
            desc(DistributorListing.latest_stock_arequipa),
        ).limit(limit)
    ).all()

    cached_count = 0
    from_distributor = 0
    from_web = 0
    failed = 0

    for item in candidates:
        res = recover_listing_image(db, item, force_refresh=False, allow_web_search=True)
        if res.status == "cached":
            cached_count += 1
            if res.source_type == "web_search":
                from_web += 1
            else:
                from_distributor += 1
        else:
            failed += 1

    total_cached_now = db.scalar(
        select(func.count(ProductImage.id)).where(ProductImage.status == "cached")
    ) or 0

    return {
        "processed": len(candidates),
        "cached": cached_count,
        "from_distributor": from_distributor,
        "from_web": from_web,
        "failed": failed,
        "total_cached_now": total_cached_now,
    }


def get_image_cache_stats(db: Session) -> dict:
    """Return inventory coverage metrics for local cached product images."""
    total_listings = db.scalar(select(func.count(DistributorListing.id))) or 0
    total_cached = db.scalar(
        select(func.count(ProductImage.id)).where(ProductImage.status == "cached")
    ) or 0
    deals_40_plus = db.scalar(
        select(func.count(DistributorListing.id)).where(
            DistributorListing.is_active.is_(True),
            DistributorListing.latest_stock_total > 0,
            DistributorListing.latest_deal_score >= 40,
        )
    ) or 0
    deals_40_plus_cached = db.scalar(
        select(func.count(ProductImage.id))
        .join(DistributorListing, DistributorListing.id == ProductImage.listing_id)
        .where(
            ProductImage.status == "cached",
            DistributorListing.is_active.is_(True),
            DistributorListing.latest_stock_total > 0,
            DistributorListing.latest_deal_score >= 40,
        )
    ) or 0
    total_bytes = db.scalar(
        select(func.coalesce(func.sum(ProductImage.size_bytes), 0)).where(
            ProductImage.status == "cached"
        )
    ) or 0

    return {
        "total_listings": total_listings,
        "total_cached": total_cached,
        "deals_40_plus": deals_40_plus,
        "deals_40_plus_cached": deals_40_plus_cached,
        "storage_bytes": int(total_bytes),
    }
