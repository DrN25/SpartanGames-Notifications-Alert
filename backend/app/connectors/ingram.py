"""Ingram Micro Reseller API v6 connector for Peru (PE) with 50-SKU PNA batching."""

from datetime import datetime, timedelta, timezone
import time
import uuid
import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import NormalizedItem
from app.db.models import ApiTokenCache


class IngramClient:
    """Client for Ingram Micro Xvantage Reseller API v6 (IM-CountryCode: PE)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.ingram_client_id and self.settings.ingram_client_secret)

    def _api_prefix(self) -> str:
        base = self.settings.ingram_base_url.rstrip("/")
        if self.settings.ingram_env.lower() == "sandbox":
            return f"{base}/sandbox/resellers/v6"
        return f"{base}/resellers/v6"

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "IM-CustomerNumber": self.settings.ingram_customer_number,
            "IM-CountryCode": self.settings.ingram_country_code,
            "IM-CorrelationID": str(uuid.uuid4())[:32],
            "IM-SenderID": "ArgosNotificationsAlert",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get_token(self, db: Session) -> str:
        """Retrieve or refresh 24h OAuth2 client_credentials token."""
        now = datetime.now(timezone.utc)
        provider_key = f"ingram:{self.settings.ingram_env}"
        cached = db.get(ApiTokenCache, provider_key)
        if cached and cached.expires_at > now + timedelta(seconds=120):
            return cached.access_token

        if not self.is_configured():
            raise RuntimeError("Faltan INGRAM_CLIENT_ID o INGRAM_CLIENT_SECRET en .env (app en revisión)")

        token_url = f"{self.settings.ingram_base_url.rstrip('/')}/oauth/oauth30/token"
        resp = httpx.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self.settings.ingram_client_id,
                "client_secret": self.settings.ingram_client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30.0,
        )
        resp.raise_for_status()
        data = resp.json()
        expires_in = int(data.get("expires_in", 86399))
        expires_at = now + timedelta(seconds=expires_in)

        row = db.get(ApiTokenCache, provider_key)
        if row:
            row.access_token = data["access_token"]
            row.expires_at = expires_at
        else:
            db.add(ApiTokenCache(provider=provider_key, access_token=data["access_token"], expires_at=expires_at))
        db.commit()
        return data["access_token"]

    def search_catalog_page(
        self,
        db: Session,
        *,
        page_number: int = 1,
        page_size: int = 100,
        has_discounts: bool | None = None,
        vendor_part_numbers: list[str] | None = None,
    ) -> dict:
        """Fetch one page from GET /resellers/v6/catalog (max 100 items/page)."""
        token = self.get_token(db)
        params: dict[str, str | int] = {"pageNumber": page_number, "pageSize": min(100, page_size)}
        if has_discounts is not None:
            params["hasDiscounts"] = "true" if has_discounts else "false"
        if vendor_part_numbers:
            params["vendorPartNumber"] = ",".join(vendor_part_numbers)

        resp = httpx.get(
            f"{self._api_prefix()}/catalog",
            params=params,
            headers=self._headers(token),
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_price_and_availability(self, db: Session, ingram_skus: list[str]) -> list[dict]:
        """Batch-query Price & Availability in chunks of up to 50 SKUs respecting 60 req/min."""
        token = self.get_token(db)
        results: list[dict] = []
        url = f"{self._api_prefix()}/catalog/priceandavailability"
        params = {
            "includeAvailability": "true",
            "includePricing": "true",
            "includeProductAttributes": "true",
        }

        with httpx.Client(timeout=30.0) as client:
            for idx in range(0, len(ingram_skus), 50):
                batch = ingram_skus[idx : idx + 50]
                body = {
                    "showAvailableDiscounts": True,
                    "products": [{"ingramPartNumber": sku} for sku in batch],
                }
                resp = client.post(url, params=params, json=body, headers=self._headers(token))
                if resp.status_code == 429:
                    time.sleep(2.0)
                    resp = client.post(url, params=params, json=body, headers=self._headers(token))
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, list):
                    results.extend(payload)
                elif isinstance(payload, dict) and isinstance(payload.get("products"), list):
                    results.extend(payload["products"])
                # Gentle pacing well under Ingram's 60 req/min threshold
                if idx + 50 < len(ingram_skus):
                    time.sleep(1.05)
        return results

    def fetch_catalog(self, db: Session, *, max_pages: int = 12, only_discounts: bool = False) -> list[NormalizedItem]:
        """Fetch authorized catalog pages and enrich with batched P&A (50 SKUs/call)."""
        catalog_rows: list[dict] = []
        for page in range(1, max_pages + 1):
            res = self.search_catalog_page(
                db,
                page_number=page,
                page_size=100,
                has_discounts=True if only_discounts else None,
            )
            page_items = res.get("catalog", []) if isinstance(res, dict) else []
            if not page_items:
                break
            catalog_rows.extend(page_items)
            if not res.get("nextPage"):
                break
            time.sleep(1.05)

        sku_meta = {
            str(r.get("ingramPartNumber") or ""): r
            for r in catalog_rows
            if r.get("ingramPartNumber")
        }
        pna_rows = self.fetch_price_and_availability(db, list(sku_meta.keys()))
        pna_by_sku = {str(r.get("ingramPartNumber") or ""): r for r in pna_rows if r.get("ingramPartNumber")}

        normalized: list[NormalizedItem] = []
        for sku, meta in sku_meta.items():
            pna = pna_by_sku.get(sku, {})
            pricing = pna.get("pricing") or {}
            avail = pna.get("availability") or {}
            wh_list = avail.get("availabilityByWarehouse") or []

            stock_lima = 0
            cleaned_wh = []
            for wh in wh_list:
                qty = int(wh.get("quantityAvailable") or 0)
                stock_lima += qty
                cleaned_wh.append(
                    {
                        "almacen_id": wh.get("warehouseId") or "PE10",
                        "almacen_name": wh.get("location") or "Ingram Micro S.A.C.",
                        "cantidad": qty,
                    }
                )
            if not cleaned_wh and avail.get("totalAvailability") is not None:
                stock_lima = int(avail.get("totalAvailability") or 0)

            customer_price = pricing.get("customerPrice")
            retail_price = pricing.get("retailPrice")
            promo_amount = pricing.get("totalPromotionAmount")
            base_price = float(customer_price) if customer_price else None
            promo_price = None
            if base_price and promo_amount and float(promo_amount) < 0:
                # customerPrice in Ingram PNA already reflects ZWEB discount; reconstruct regular base
                promo_price = base_price
                base_price = round(base_price - float(promo_amount), 2)

            discounts = pna.get("discounts") or []
            promo_text = " | ".join(
                str(d.get("description") or d.get("conditionType") or "").strip()
                for d in discounts
                if isinstance(d, dict)
            ) or None

            normalized.append(
                NormalizedItem(
                    distributor_code="ingram",
                    dist_sku=sku,
                    part_number=(pna.get("vendorPartNumber") or meta.get("vendorPartNumber") or "").strip() or None,
                    ean_upc=(meta.get("upcCode") or pna.get("upc") or "").strip() or None,
                    brand_raw=(meta.get("vendorName") or "").strip() or None,
                    title=(meta.get("description") or sku).strip(),
                    category_name=(meta.get("category") or "").strip() or None,
                    subcategory_name=(meta.get("subCategory") or "").strip() or None,
                    url=f"https://pe.ingrammicro.com/cep/app/product/productdetails?id={sku}",
                    price_regular=base_price,
                    price_promo=promo_price,
                    promo_text=promo_text,
                    stock_lima=stock_lima,
                    warehouses_json=cleaned_wh,
                )
            )
        return normalized
