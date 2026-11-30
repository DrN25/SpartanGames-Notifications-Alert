"""Deltron Partner API v1.0.0 connector with DB token caching, gzip support, and quota checks."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import httpx
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import NormalizedItem
from app.db.models import ApiTokenCache, SyncRun

AREQUIPA_IDS = {"020", "021"}
LIMA_IDS = {"000", "005", "007"}

CATALOG_DAILY_LIMIT = 8
CATALOG_4H_LIMIT = 4
PERU_TZ = timezone(timedelta(hours=-5))
SCHEDULED_SYNC_HOURS_LIMA = (8, 20)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def last_scheduled_lima_slot(now_utc: datetime) -> datetime:
    """Return the most recent 08:00 or 20:00 America/Lima scheduled slot at or before now_utc."""
    now_lima = now_utc.astimezone(PERU_TZ)
    candidates: list[datetime] = []
    for day_offset in (-1, 0):
        base_date = (now_lima + timedelta(days=day_offset)).date()
        for hour in SCHEDULED_SYNC_HOURS_LIMA:
            cand = datetime(
                base_date.year, base_date.month, base_date.day, hour, 0, 0, tzinfo=PERU_TZ
            )
            if cand <= now_lima:
                candidates.append(cand)
    return max(candidates).astimezone(timezone.utc)


def _next_scheduled_lima_sync(now_utc: datetime) -> datetime:
    now_lima = now_utc.astimezone(PERU_TZ)
    candidates: list[datetime] = []
    for day_offset in (0, 1):
        base_date = (now_lima + timedelta(days=day_offset)).date()
        for hour in SCHEDULED_SYNC_HOURS_LIMA:
            cand = datetime(
                base_date.year, base_date.month, base_date.day, hour, 0, 0, tzinfo=PERU_TZ
            )
            if cand > now_lima:
                candidates.append(cand)
    return min(candidates).astimezone(timezone.utc)


def _safe_int(val: object) -> int:
    try:
        return int(float(str(val).lstrip(">").strip() or 0))
    except (TypeError, ValueError):
        return 0


def _safe_float(val: object) -> float | None:
    if val in (None, "", "0", 0):
        return None
    try:
        parsed = float(val)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def parse_deltron_warehouses(stock_obj: object) -> tuple[int, int, int, list[dict]]:
    """Split Deltron warehouse quantities into Arequipa, Lima, and Other provinces."""
    almacenes = stock_obj.get("almacenes", []) if isinstance(stock_obj, dict) else []
    aqp = 0
    lima = 0
    other = 0
    cleaned: list[dict] = []

    for wh in almacenes:
        if not isinstance(wh, dict):
            continue
        wh_id = str(wh.get("almacen_id") or "")
        qty = _safe_int(wh.get("cantidad"))
        name = (wh.get("almacen_name") or "").strip() or (
            "AREQUIPA - COMPUPLAZA" if wh_id == "021" else wh_id
        )
        if wh_id in AREQUIPA_IDS:
            aqp += qty
        elif wh_id in LIMA_IDS:
            lima += qty
        else:
            other += qty
        if qty > 0 or wh.get("hay_mas"):
            cleaned.append(
                {
                    "almacen_id": wh_id,
                    "almacen_name": name,
                    "cantidad": qty,
                    "hay_mas": bool(wh.get("hay_mas", False)),
                }
            )
    return aqp, lima, other, cleaned


def parse_deltron_catalog_payload(payload: dict) -> list[NormalizedItem]:
    """Convert raw GET /api/catalogo JSON into NormalizedItem records."""
    result = payload.get("result", payload)
    fx_rate = _safe_float(result.get("currency_change_val"))
    raw_items = result.get("items", []) if isinstance(result, dict) else []
    normalized: list[NormalizedItem] = []

    for item in raw_items:
        sku = str(item.get("sku") or "").strip()
        if not sku:
            continue

        aqp, lima, other, wh_list = parse_deltron_warehouses(item.get("stock"))
        promos = item.get("promociones") or []
        promo_descs = [
            str(p.get("promocion_descripcion") or "").strip()
            for p in promos
            if isinstance(p, dict) and p.get("promocion_descripcion")
        ]
        images = item.get("images") if isinstance(item.get("images"), dict) else {}
        image_url = images.get("image_listado")
        if not image_url and isinstance(images.get("images_carrusel"), list) and images["images_carrusel"]:
            image_url = images["images_carrusel"][0]

        normalized.append(
            NormalizedItem(
                distributor_code="deltron",
                dist_sku=sku,
                mini_code=str(item.get("mini_code") or "").strip() or None,
                part_number=str(item.get("part_number") or "").strip() or None,
                brand_raw=str(item.get("brand_name") or "").strip() or None,
                title=str(item.get("name") or item.get("description_small") or sku).strip(),
                description_small=str(item.get("description_small") or "").strip() or None,
                category_name=str(item.get("category_name") or "").strip() or None,
                subcategory_name=str(item.get("subcategory_name") or "").strip() or None,
                use_type_name=str(item.get("use_type_name") or "").strip() or None,
                condition_name=str(item.get("condition_name") or "").strip() or None,
                warranty=str(item.get("warranty") or "").strip() or None,
                url=f"https://www.deltron.com.pe/modulos/productos/items/producto_v2.php?item_number={sku}",
                image_url=image_url,
                price_regular=_safe_float(item.get("price")),
                price_promo=_safe_float(item.get("price_promo")),
                promo_text=" | ".join(promo_descs) if promo_descs else None,
                fx_rate_pen=fx_rate,
                stock_arequipa=aqp,
                stock_lima=lima,
                stock_other=other,
                warehouses_json=wh_list,
                transit_json=item.get("trans") or [],
            )
        )
    return normalized


class DeltronClient:
    """Client for Deltron Partner API v1.0.0."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.deltron_api_key and self.settings.deltron_api_secret)

    def get_quota_status(self, db: Session) -> dict:
        """Compute local accounting of Deltron /api/catalogo quota (4/4h and 8/24h) and reset timers."""
        now = datetime.now(timezone.utc)
        cutoff_24h = now - timedelta(hours=24)
        cutoff_4h = now - timedelta(hours=4)

        raw_24h_starts = db.scalars(
            select(SyncRun.started_at)
            .where(
                SyncRun.distributor_code == "deltron",
                SyncRun.endpoint == "/api/catalogo",
                SyncRun.trigger_type.in_(("cron", "manual")),
                SyncRun.started_at >= cutoff_24h,
            )
            .order_by(SyncRun.started_at.asc())
        ).all()

        runs_24h = [ts for raw in raw_24h_starts if (ts := _as_utc(raw)) is not None]
        runs_4h = [ts for ts in runs_24h if ts >= cutoff_4h]

        used_24h = len(runs_24h)
        used_4h = len(runs_4h)

        last_api_sync = _as_utc(
            db.scalar(
                select(SyncRun.started_at)
                .where(
                    SyncRun.distributor_code == "deltron",
                    SyncRun.endpoint == "/api/catalogo",
                    SyncRun.trigger_type.in_(("cron", "manual")),
                )
                .order_by(desc(SyncRun.started_at))
                .limit(1)
            )
        )
        last_analysis = _as_utc(
            db.scalar(
                select(SyncRun.started_at)
                .where(SyncRun.distributor_code == "deltron")
                .order_by(desc(SyncRun.started_at))
                .limit(1)
            )
        )

        cache_path = self.settings.data_dir / "deltron_catalogo_raw.json"
        has_local_cache = cache_path.exists()
        local_cache_updated_at = (
            datetime.fromtimestamp(cache_path.stat().st_mtime, tz=timezone.utc).isoformat()
            if has_local_cache
            else None
        )

        return {
            "used_24h": used_24h,
            "limit_24h": CATALOG_DAILY_LIMIT,
            "remaining_24h": max(0, CATALOG_DAILY_LIMIT - used_24h),
            "used_4h": used_4h,
            "limit_4h": CATALOG_4H_LIMIT,
            "remaining_4h": max(0, CATALOG_4H_LIMIT - used_4h),
            "can_sync_catalog": used_24h < CATALOG_DAILY_LIMIT and used_4h < CATALOG_4H_LIMIT,
            "next_4h_reset_at": (runs_4h[0] + timedelta(hours=4)).isoformat() if runs_4h else None,
            "next_24h_reset_at": (runs_24h[0] + timedelta(hours=24)).isoformat() if runs_24h else None,
            "last_api_sync_at": last_api_sync.isoformat() if last_api_sync else None,
            "last_analysis_at": last_analysis.isoformat() if last_analysis else None,
            "has_local_cache": has_local_cache,
            "local_cache_updated_at": local_cache_updated_at,
            "scheduler_enabled": self.settings.enable_scheduler,
            "scheduled_hours_lima": list(SCHEDULED_SYNC_HOURS_LIMA),
            "last_scheduled_slot_at": last_scheduled_lima_slot(now).isoformat(),
            "next_scheduled_sync_at": _next_scheduled_lima_sync(now).isoformat(),
            "server_time": now.isoformat(),
        }

    def get_token(self, db: Session) -> str:
        """Return valid cached 24h Bearer token (checking DB, probe cache file, or POST /api/auth/token)."""
        now = datetime.now(timezone.utc)
        cached = db.get(ApiTokenCache, "deltron")
        if cached and cached.expires_at > now + timedelta(seconds=120):
            return cached.access_token

        probe_token_file = self.settings.data_dir / "deltron_token.json"
        if probe_token_file.exists():
            raw = json.loads(probe_token_file.read_text(encoding="utf-8"))
            if raw.get("token") and raw.get("expires_at"):
                exp = datetime.fromisoformat(raw["expires_at"]).astimezone(timezone.utc)
                if exp > now + timedelta(seconds=120):
                    self._save_token(db, raw["token"], exp, {"client_ip": raw.get("client_ip")})
                    return raw["token"]

        if not self.is_configured():
            raise RuntimeError("Faltan DELTRON_API_KEY o DELTRON_API_SECRET en .env")

        url = f"{self.settings.deltron_base_url.rstrip('/')}/api/auth/token"
        resp = httpx.post(
            url,
            json={
                "api_key": self.settings.deltron_api_key,
                "api_secret": self.settings.deltron_api_secret,
            },
            timeout=30.0,
        )
        data = resp.json()
        if resp.status_code != 200 or data.get("status") != "ok":
            raise RuntimeError(f"Deltron auth error (HTTP {resp.status_code}): {data}")

        result = data["result"]
        expires_at = datetime.fromisoformat(result["expires_at"]).astimezone(timezone.utc)
        self._save_token(db, result["token"], expires_at, {"client_ip": result.get("client_ip")})
        return result["token"]

    @staticmethod
    def _save_token(db: Session, token: str, expires_at: datetime, meta: dict) -> None:
        row = db.get(ApiTokenCache, "deltron")
        if row:
            row.access_token = token
            row.expires_at = expires_at
            row.meta_json = meta
        else:
            db.add(ApiTokenCache(provider="deltron", access_token=token, expires_at=expires_at, meta_json=meta))
        db.commit()

    def fetch_catalog(self, db: Session, *, save_raw_cache: bool = True) -> list[NormalizedItem]:
        """Download full Deltron catalog via GET /api/catalogo."""
        token = self.get_token(db)
        url = f"{self.settings.deltron_base_url.rstrip('/')}/api/catalogo"
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"},
            timeout=300.0,
        )
        data = resp.json()
        if resp.status_code != 200 or data.get("status") != "ok":
            raise RuntimeError(f"Deltron /api/catalogo error (HTTP {resp.status_code}): {data}")

        if save_raw_cache:
            self.settings.data_dir.mkdir(parents=True, exist_ok=True)
            (self.settings.data_dir / "deltron_catalogo_raw.json").write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        return parse_deltron_catalog_payload(data)

    def fetch_live_sku(self, db: Session, sku: str) -> dict:
        """Fetch real-time price and stock for a single Deltron SKU."""
        token = self.get_token(db)
        headers = {"Authorization": f"Bearer {token}"}
        base = self.settings.deltron_base_url.rstrip("/")

        with httpx.Client(timeout=20.0) as client:
            price_resp = client.get(f"{base}/api/precio", params={"sku": sku}, headers=headers)
            stock_resp = client.get(f"{base}/api/stock", params={"sku": sku}, headers=headers)

        price_data = price_resp.json()
        stock_data = stock_resp.json()
        if price_resp.status_code != 200 or price_data.get("status") != "ok":
            raise RuntimeError(f"Deltron /api/precio error ({price_resp.status_code}): {price_data}")
        if stock_resp.status_code != 200 or stock_data.get("status") != "ok":
            raise RuntimeError(f"Deltron /api/stock error ({stock_resp.status_code}): {stock_data}")

        p_root = price_data.get("result", {})
        s_root = stock_data.get("result", {})
        p_res = (p_root.get("items") or [p_root])[0] if isinstance(p_root, dict) else {}
        s_res = (s_root.get("items") or [s_root])[0] if isinstance(s_root, dict) else {}

        price_regular = _safe_float(p_res.get("price"))
        price_promo = _safe_float(p_res.get("price_promo"))
        if price_regular is None:
            raise RuntimeError(f"Deltron /api/precio devolvió estructura inesperada para {sku}: {price_data}")

        aqp, lima, other, wh_list = parse_deltron_warehouses(s_res.get("stock", s_res))
        return {
            "sku": sku,
            "price_regular": price_regular,
            "price_promo": price_promo,
            "has_promo": bool(price_promo and price_promo < price_regular),
            "stock_arequipa": aqp,
            "stock_lima": lima,
            "stock_other": other,
            "stock_total": aqp + lima + other,
            "warehouses": wh_list,
        }

    def load_cached_catalog(self, path: Path | None = None) -> list[NormalizedItem]:
        """Parse cached Deltron JSON on disk without consuming API quota."""
        target = path or (self.settings.data_dir / "deltron_catalogo_raw.json")
        if not target.exists():
            raise FileNotFoundError(f"No existe archivo en caché: {target}")
        data = json.loads(target.read_text(encoding="utf-8"))
        return parse_deltron_catalog_payload(data)
