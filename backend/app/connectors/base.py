"""Shared normalized data contracts for distributor connectors."""

from dataclasses import dataclass, field


@dataclass
class NormalizedItem:
    distributor_code: str
    dist_sku: str
    title: str
    part_number: str | None = None
    mini_code: str | None = None
    ean_upc: str | None = None
    brand_raw: str | None = None
    description_small: str | None = None
    category_name: str | None = None
    subcategory_name: str | None = None
    use_type_name: str | None = None
    condition_name: str | None = None
    warranty: str | None = None
    url: str | None = None
    image_url: str | None = None
    price_regular: float | None = None
    price_promo: float | None = None
    promo_text: str | None = None
    fx_rate_pen: float | None = None
    stock_arequipa: int = 0
    stock_lima: int = 0
    stock_other: int = 0
    warehouses_json: list[dict] = field(default_factory=list)
    transit_json: list[dict] = field(default_factory=list)
