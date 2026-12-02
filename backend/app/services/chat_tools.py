"""Declarative, Pydantic-validated PostgreSQL & live action tools for the chat assistant.

Adding a new query tool requires only:
1. A Pydantic `BaseModel` for arguments (or `EmptyArgs`).
2. One handler decorated with `@register_tool(...)` returning `ToolOutcome`.
OpenRouter `TOOLS_SPEC`, dispatch, validation, and UI tool labels are derived automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Callable, Literal
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.connectors.deltron import DeltronClient
from app.connectors.ingram import IngramClient
from app.db.models import (
    AlertRule,
    Distributor,
    DistributorListing,
    MasterProduct,
    PriceSnapshot,
    ProductImage,
    SentAlert,
)
from app.intelligence.categories import is_high_priority_hardware
from app.intelligence.preferences import get_user_profile_summary
from app.intelligence.scorer import HistoricalStats, compute_deal_score, compute_effective_price
from app.services.image_pipeline import (
    is_placeholder_image_url,
    recover_listing_image,
)
from app.services.market_history import (
    build_listing_history_context,
    compare_catalog_snapshots,
    format_lima_iso,
    format_lima_short,
)


@dataclass
class ToolOutcome:
    """Standardized return envelope for every registered chat tool."""

    result: dict[str, Any]
    products: list[dict[str, Any]] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)


def _strip_schema_titles(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: _strip_schema_titles(v)
            for k, v in node.items()
            if k != "title"
        }
    if isinstance(node, list):
        return [_strip_schema_titles(v) for v in node]
    return node


def _build_parameters_schema(args_model: type[BaseModel]) -> dict[str, Any]:
    raw = _strip_schema_titles(args_model.model_json_schema())
    raw.setdefault("type", "object")
    raw.setdefault("properties", {})
    return raw


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    label: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Session, Any], ToolOutcome]

    def to_openai_spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _build_parameters_schema(self.args_model),
            },
        }


TOOL_REGISTRY: dict[str, RegisteredTool] = {}
TOOLS_SPEC: list[dict[str, Any]] = []


def register_tool(
    *,
    name: str,
    label: str,
    description: str,
    args_model: type[BaseModel],
) -> Callable[[Callable[[Session, Any], ToolOutcome]], Callable[[Session, Any], ToolOutcome]]:
    """Register a tool handler and derive its OpenRouter schema automatically."""

    def decorator(
        fn: Callable[[Session, Any], ToolOutcome],
    ) -> Callable[[Session, Any], ToolOutcome]:
        entry = RegisteredTool(
            name=name,
            label=label,
            description=description,
            args_model=args_model,
            handler=fn,
        )
        TOOL_REGISTRY[name] = entry
        TOOLS_SPEC.clear()
        TOOLS_SPEC.extend(item.to_openai_spec() for item in TOOL_REGISTRY.values())
        return fn

    return decorator


def get_tool_labels(tool_names: list[str] | None = None) -> dict[str, str]:
    """Return UI display labels for registered tools (all or a requested subset)."""
    if tool_names is None:
        return {name: entry.label for name, entry in TOOL_REGISTRY.items()}
    return {
        name: TOOL_REGISTRY[name].label
        for name in tool_names
        if name in TOOL_REGISTRY
    }


class SearchDealsArgs(BaseModel):
    query: str = Field(
        default="",
        max_length=120,
        description="Palabra clave, marca, modelo, SKU o MPN (ej. 'Lenovo', 'DDR5', 'RTX', 'NV3').",
    )
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = Field(
        default="arequipa_lima",
        description="Filtro de almacén. Usa 'arequipa' si piden entrega local en Arequipa, o 'arequipa_lima' por defecto.",
    )
    min_score: int = Field(
        default=0,
        ge=0,
        le=100,
        description="Puntaje Deal Score mínimo de 0 a 100 (usa 0 si buscas un producto específico o RAM/GPU para no ocultarlo).",
    )
    priority_only: bool = Field(
        default=False,
        description="Si es true, filtra exclusivamente memorias RAM y tarjetas gráficas (alta prioridad).",
    )
    unit_only: bool = Field(
        default=False,
        description="Si es true, excluye promos que exigen comprar por volumen o combo.",
    )
    in_stock_only: bool = Field(
        default=True,
        description="Si es true, exige stock > 0.",
    )
    tier: Literal["all", "core", "extended", "software", "accessories_other"] = "all"
    limit: int = Field(
        default=6,
        ge=1,
        le=12,
        description="Cantidad máxima de resultados (1 a 12; usa 5 o 6 por defecto).",
    )


class ProductDetailArgs(BaseModel):
    listing_id: int | None = Field(default=None, ge=1, description="ID interno del listado.")
    sku_or_mpn: str | None = Field(
        default=None,
        max_length=120,
        description="SKU del mayorista (ej. NBLEN82YU00X6LM) o MPN (ej. 82YU00X6LM).",
    )


class DailyChangesArgs(BaseModel):
    target_date: str | None = Field(
        default=None,
        max_length=10,
        description="Fecha objetivo YYYY-MM-DD (hora Lima). Omite este campo para analizar hoy.",
    )
    baseline_date: str | None = Field(
        default=None,
        max_length=10,
        description="Fecha base YYYY-MM-DD (hora Lima). Omite para comparar contra target_date - days_back.",
    )
    days_back: int = Field(
        default=1,
        ge=1,
        le=30,
        description="Días hacia atrás desde target_date cuando baseline_date no se especifica (1 = ayer).",
    )
    change_type: Literal[
        "all",
        "price_drops",
        "price_increases",
        "new_promos",
        "ended_promos",
        "stock_changes",
    ] = Field(
        default="all",
        description="Tipo de variación: all, price_drops, price_increases, new_promos, ended_promos o stock_changes.",
    )
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = Field(
        default="all",
        description="Filtrar cambios en SKUs con stock en el almacén elegido.",
    )
    priority_only: bool = Field(
        default=False,
        description="Si es true, limita cambios a memorias RAM y tarjetas gráficas.",
    )
    query: str = Field(
        default="",
        max_length=120,
        description="Filtro opcional por marca, modelo, SKU o categoría.",
    )
    limit: int = Field(
        default=8,
        ge=1,
        le=15,
        description="Máximo de productos con cambios a devolver (1 a 15).",
    )


class CompareProductsArgs(BaseModel):
    query: str = Field(default="", max_length=120, description="Término común para comparar modelos similares.")
    listing_ids: list[int] = Field(
        default_factory=list,
        max_length=6,
        description="Lista opcional de IDs internos a comparar.",
    )
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = "all"
    limit: int = Field(default=5, ge=2, le=6, description="Entre 2 y 6 productos.")


class EmptyArgs(BaseModel):
    pass


class RecoverImageArgs(BaseModel):
    listing_id: int = Field(..., ge=1, description="ID interno del listado.")


class VerifyLiveArgs(BaseModel):
    listing_id: int | None = Field(default=None, ge=1, description="ID interno del listado.")
    sku_or_mpn: str | None = Field(
        default=None,
        max_length=120,
        description="SKU de Deltron o MPN si no tienes listing_id.",
    )


class UpdateAlertRuleArgs(BaseModel):
    rule_id: int = Field(..., ge=1, description="ID de la regla a editar.")
    min_deal_score: int | None = Field(default=None, ge=0, le=100, description="Nuevo puntaje mínimo (0-100).")
    is_active: bool | None = Field(default=None, description="Activar (true) o pausar (false) la regla.")
    unit_deals_only: bool | None = Field(default=None, description="Solo promos desde 1 unidad.")


class SuggestDashboardFilterArgs(BaseModel):
    query: str = Field(default="", max_length=120)
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = "arequipa_lima"
    min_score: int = Field(default=40, ge=0, le=100)
    priority_only: bool = False
    unit_only: bool = False
    label: str = Field(default="Aplicar filtro en portada", max_length=80, description="Texto corto del botón UI.")


def _compact_product_dict(
    listing: DistributorListing,
    dist_code: str,
    cached_img: ProductImage | None = None,
) -> dict[str, Any]:
    local_img_url = (
        f"/api/images/file/{cached_img.local_filename}"
        if cached_img and cached_img.status == "cached" and cached_img.local_filename
        else None
    )
    raw_img = None if is_placeholder_image_url(listing.image_url) else listing.image_url
    return {
        "id": listing.id,
        "distributor": dist_code,
        "dist_sku": listing.dist_sku,
        "part_number": listing.part_number,
        "brand": listing.brand_raw,
        "title": listing.title,
        "category_name": listing.category_name,
        "is_high_priority": is_high_priority_hardware(listing.category_name, listing.title),
        "effective_price": listing.latest_effective_price,
        "price_regular": listing.latest_price_regular,
        "fx_rate_pen": listing.latest_fx_rate_pen,
        "promo_type": listing.latest_promo_type,
        "promo_min_qty": listing.latest_promo_min_qty,
        "promo_text": listing.latest_promo_text,
        "stock_arequipa": listing.latest_stock_arequipa,
        "stock_lima": listing.latest_stock_lima,
        "stock_total": listing.latest_stock_total,
        "deal_score": listing.latest_deal_score,
        "synced_at": format_lima_iso(listing.latest_synced_at),
        "synced_at_lima": format_lima_short(listing.latest_synced_at),
        "url": listing.url,
        "image_url": raw_img,
        "local_image_url": local_img_url,
    }


def _load_images_map(db: Session, listing_ids: list[int]) -> dict[int, ProductImage]:
    if not listing_ids:
        return {}
    imgs = db.scalars(select(ProductImage).where(ProductImage.listing_id.in_(listing_ids))).all()
    return {img.listing_id: img for img in imgs}


def _resolve_listing_row(
    db: Session,
    listing_id: int | None,
    sku_or_mpn: str | None,
) -> tuple[DistributorListing, str] | None:
    base_stmt = select(DistributorListing, Distributor.code).join(
        Distributor, Distributor.id == DistributorListing.distributor_id
    )
    if listing_id is not None:
        row = db.execute(base_stmt.where(DistributorListing.id == listing_id)).first()
        if row:
            return row[0], row[1]
    if sku_or_mpn:
        key = sku_or_mpn.strip()
        row = db.execute(
            base_stmt.where(
                (DistributorListing.dist_sku.ilike(key))
                | (DistributorListing.part_number.ilike(key))
            ).limit(1)
        ).first()
        if row:
            return row[0], row[1]
        like = f"%{key}%"
        row = db.execute(
            base_stmt.where(
                DistributorListing.title.ilike(like)
                | DistributorListing.dist_sku.ilike(like)
                | DistributorListing.part_number.ilike(like)
            )
            .order_by(desc(DistributorListing.latest_deal_score))
            .limit(1)
        ).first()
        if row:
            return row[0], row[1]
    return None


@register_tool(
    name="search_deals",
    label="Búsqueda BD",
    description=(
        "Busca ofertas, laptops, memorias RAM, tarjetas de video, SSD, monitores y productos en PostgreSQL "
        "filtrando por texto libre, hub logístico (Arequipa/Lima), prioridad RAM/GPU, puntaje mínimo 0-100 y promos por unidad."
    ),
    args_model=SearchDealsArgs,
)
def run_search_deals(db: Session, args: SearchDealsArgs) -> ToolOutcome:
    stmt = (
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(
            DistributorListing.is_active.is_(True),
            DistributorListing.latest_deal_score >= args.min_score,
        )
    )
    if args.in_stock_only:
        stmt = stmt.where(DistributorListing.latest_stock_total > 0)
    if args.hub == "arequipa":
        stmt = stmt.where(DistributorListing.latest_stock_arequipa > 0)
    elif args.hub == "lima":
        stmt = stmt.where(DistributorListing.latest_stock_lima > 0)
    elif args.hub == "arequipa_lima":
        stmt = stmt.where(
            (DistributorListing.latest_stock_arequipa + DistributorListing.latest_stock_lima) > 0
        )
    if args.unit_only:
        stmt = stmt.where(
            DistributorListing.latest_promo_type.in_(("UNIT_DISCOUNT", "GIFT_INCLUDED", "NO_PROMO"))
        )
    if args.tier != "all":
        stmt = stmt.where(DistributorListing.category_tier == args.tier)

    q = args.query.strip()
    if q:
        for token in [t for t in q.split() if len(t) >= 2][:4]:
            like = f"%{token}%"
            stmt = stmt.where(
                DistributorListing.title.ilike(like)
                | DistributorListing.dist_sku.ilike(like)
                | DistributorListing.part_number.ilike(like)
                | DistributorListing.brand_raw.ilike(like)
                | DistributorListing.category_name.ilike(like)
            )

    rows = db.execute(
        stmt.order_by(
            desc(DistributorListing.latest_deal_score),
            desc(DistributorListing.latest_stock_arequipa),
            asc(DistributorListing.latest_effective_price),
        )
    ).all()

    if args.priority_only:
        rows = [
            (l, dcode)
            for l, dcode in rows
            if is_high_priority_hardware(l.category_name, l.title)
        ]

    total = len(rows)
    sliced = rows[: args.limit]
    img_map = _load_images_map(db, [l.id for l, _ in sliced])
    items = [_compact_product_dict(l, dcode, img_map.get(l.id)) for l, dcode in sliced]
    return ToolOutcome(
        result={"total_matches": total, "returned": len(items), "items": items},
        products=items,
    )


@register_tool(
    name="get_product_detail",
    label="Ficha técnica",
    description=(
        "Obtiene el desglose completo de un SKU específico: precio regular/promo, tipo de promoción, "
        "stock exacto por almacén, serie reciente de snapshots con fecha/hora (Lima), comparativa hoy vs ayer, Deal Score y comparativa MPN."
    ),
    args_model=ProductDetailArgs,
)
def run_get_product_detail(db: Session, args: ProductDetailArgs) -> ToolOutcome:
    resolved = _resolve_listing_row(db, args.listing_id, args.sku_or_mpn)
    if not resolved:
        return ToolOutcome(
            result={"found": False, "error": "No se encontró ningún producto con ese identificador."}
        )

    listing, dcode = resolved
    img_map = _load_images_map(db, [listing.id])
    compact = _compact_product_dict(listing, dcode, img_map.get(listing.id))
    history_summary, stock_summary, recent_snapshots = build_listing_history_context(db, listing)

    peers_data = []
    if listing.master_product_id:
        base_stmt = select(DistributorListing, Distributor.code).join(
            Distributor, Distributor.id == DistributorListing.distributor_id
        )
        peer_rows = db.execute(
            base_stmt.where(
                DistributorListing.master_product_id == listing.master_product_id,
                DistributorListing.id != listing.id,
            )
        ).all()
        peers_data = [
            {
                "id": p.id,
                "distributor": pc,
                "dist_sku": p.dist_sku,
                "effective_price": p.latest_effective_price,
                "stock_total": p.latest_stock_total,
                "stock_arequipa": p.latest_stock_arequipa,
                "stock_lima": p.latest_stock_lima,
            }
            for p, pc in peer_rows
        ]

    detail = {
        "found": True,
        "product": {
            **compact,
            "description_small": listing.description_small,
            "warranty": listing.warranty,
            "condition_name": listing.condition_name,
            "score_breakdown": listing.latest_score_breakdown or {},
            "warehouses": listing.latest_warehouses_json or [],
            "transit": listing.latest_transit_json or [],
            "history_summary": history_summary,
            "stock_summary": stock_summary,
            "recent_snapshots": recent_snapshots,
            "cross_distributor_peers": peers_data,
        },
    }
    return ToolOutcome(result=detail, products=[compact])


@register_tool(
    name="get_daily_changes",
    label="Novedades vs ayer",
    description=(
        "Compara snapshots del catálogo completo entre dos fechas (por defecto hoy vs ayer, hora Lima) para "
        "detectar bajadas/subidas de precio, promociones nuevas o finalizadas, cambios de stock y reposiciones en Arequipa/Lima."
    ),
    args_model=DailyChangesArgs,
)
def run_get_daily_changes(db: Session, args: DailyChangesArgs) -> ToolOutcome:
    report = compare_catalog_snapshots(
        db,
        target_date=args.target_date,
        baseline_date=args.baseline_date,
        days_back=args.days_back,
        change_type=args.change_type,
        hub=args.hub,
        priority_only=args.priority_only,
        query=args.query,
        limit=args.limit,
    )
    matched = report.pop("matched_listings", [])
    img_map = _load_images_map(db, [l.id for l, _ in matched])
    cards = [_compact_product_dict(l, dc, img_map.get(l.id)) for l, dc in matched]
    return ToolOutcome(result=report, products=cards)


@register_tool(
    name="compare_products",
    label="Comparativa",
    description=(
        "Compara varios productos lado a lado por IDs o búsqueda (precio efectivo, descuento %, "
        "stock en Arequipa y Lima, compra mínima y puntaje)."
    ),
    args_model=CompareProductsArgs,
)
def run_compare_products(db: Session, args: CompareProductsArgs) -> ToolOutcome:
    if args.listing_ids:
        rows = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.id.in_(args.listing_ids))
        ).all()
        img_map = _load_images_map(db, [l.id for l, _ in rows])
        items = [_compact_product_dict(l, dc, img_map.get(l.id)) for l, dc in rows]
        return ToolOutcome(result={"compared": len(items), "items": items}, products=items)

    search_out = run_search_deals(
        db,
        SearchDealsArgs(
            query=args.query,
            hub=args.hub,
            min_score=0,
            in_stock_only=True,
            limit=args.limit,
        ),
    )
    items = search_out.products
    return ToolOutcome(
        result={
            "compared": len(items),
            "total_matches": search_out.result["total_matches"],
            "items": items,
        },
        products=items,
    )


@register_tool(
    name="get_inventory_summary",
    label="Resumen inventario",
    description=(
        "Devuelve estadísticas globales del catálogo en PostgreSQL: SKUs totales, con stock, "
        "stock en Arequipa y Lima, ofertas >=60 pts, RAM/GPU prioritarias en stock y principales categorías."
    ),
    args_model=EmptyArgs,
)
def run_get_inventory_summary(db: Session, _args: EmptyArgs) -> ToolOutcome:
    all_in_stock = db.scalars(
        select(DistributorListing).where(
            DistributorListing.is_active.is_(True),
            DistributorListing.latest_stock_total > 0,
        )
    ).all()
    total_skus = db.scalar(select(func.count(DistributorListing.id))) or 0
    in_stock = len(all_in_stock)
    aqp_stock = sum(1 for r in all_in_stock if r.latest_stock_arequipa > 0)
    lima_stock = sum(1 for r in all_in_stock if r.latest_stock_lima > 0)
    hp_in_stock = sum(1 for r in all_in_stock if is_high_priority_hardware(r.category_name, r.title))
    unit_deals = sum(
        1 for r in all_in_stock if r.latest_promo_type in ("UNIT_DISCOUNT", "GIFT_INCLUDED")
    )
    high_score_deals = sum(1 for r in all_in_stock if r.latest_deal_score >= 60)

    matched = (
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
    top_cats = [
        {"name": name, "count": cnt}
        for name, cnt in db.execute(
            select(DistributorListing.category_name, func.count(DistributorListing.id))
            .where(DistributorListing.category_name.is_not(None))
            .group_by(DistributorListing.category_name)
            .order_by(desc(func.count(DistributorListing.id)))
            .limit(10)
        ).all()
    ]
    top_out = run_search_deals(
        db, SearchDealsArgs(hub="arequipa_lima", min_score=50, limit=5)
    )
    top_items = top_out.products
    summary = {
        "total_skus": total_skus,
        "in_stock": in_stock,
        "arequipa_in_stock": aqp_stock,
        "lima_in_stock": lima_stock,
        "high_priority_in_stock": hp_in_stock,
        "unit_deals": unit_deals,
        "high_score_deals": high_score_deals,
        "cross_matched_products": matched,
        "top_categories": top_cats,
        "sample_top_deals": top_items,
    }
    return ToolOutcome(result=summary, products=top_items)


@register_tool(
    name="get_sync_and_quota_status",
    label="Cuota Deltron",
    description=(
        "Consulta el estado real de cuota de Deltron (4/4h y 8/24h), ventanas de liberación, "
        "horarios programados 08:00 y 20:00 (Lima) y última corrida registrada."
    ),
    args_model=EmptyArgs,
)
def run_get_sync_and_quota_status(db: Session, _args: EmptyArgs) -> ToolOutcome:
    deltron = DeltronClient()
    ingram = IngramClient()
    return ToolOutcome(
        result={
            "deltron": {
                "configured": deltron.is_configured(),
                "quota": deltron.get_quota_status(db),
            },
            "ingram": {
                "configured": ingram.is_configured(),
                "env": ingram.settings.ingram_env,
            },
        }
    )


@register_tool(
    name="verify_product_live",
    label="Consulta en vivo",
    description=(
        "Consulta EN VIVO precio y stock por almacén de UN SKU específico contra Deltron (/api/precio + /api/stock), "
        "actualiza PostgreSQL y guarda una nueva captura histórica sin gastar cuota de /api/catalogo."
    ),
    args_model=VerifyLiveArgs,
)
def run_verify_product_live(db: Session, args: VerifyLiveArgs) -> ToolOutcome:
    resolved = _resolve_listing_row(db, args.listing_id, args.sku_or_mpn)
    if not resolved:
        return ToolOutcome(result={"ok": False, "error": "No encontré ese producto para verificar en vivo."})
    listing, dcode = resolved
    if dcode != "deltron":
        return ToolOutcome(
            result={"ok": False, "error": f"Verificación individual en vivo solo disponible para Deltron (actual: {dcode})."}
        )

    prev_price = listing.latest_effective_price
    prev_total = listing.latest_stock_total
    prev_aqp = listing.latest_stock_arequipa
    try:
        live = DeltronClient().fetch_live_sku(db, listing.dist_sku)
    except Exception as exc:
        return ToolOutcome(result={"ok": False, "error": str(exc)})

    listing.latest_price_regular = live["price_regular"]
    listing.latest_price_promo = live["price_promo"]
    eff = compute_effective_price(
        live["price_regular"], live["price_promo"], listing.latest_promo_type or "NO_PROMO"
    )
    listing.latest_effective_price = eff
    listing.latest_stock_arequipa = live["stock_arequipa"]
    listing.latest_stock_lima = live["stock_lima"]
    listing.latest_stock_other = live["stock_other"]
    listing.latest_stock_total = live["stock_total"]
    listing.latest_warehouses_json = live["warehouses"]
    listing.latest_synced_at = datetime.now(timezone.utc)

    is_hp = is_high_priority_hardware(listing.category_name, listing.title)
    new_score, bd = compute_deal_score(
        price_regular=listing.latest_price_regular,
        price_promo=listing.latest_price_promo,
        effective_price=listing.latest_effective_price,
        promo_type=listing.latest_promo_type or "NO_PROMO",
        promo_min_qty=listing.latest_promo_min_qty or 1,
        stock_arequipa=listing.latest_stock_arequipa,
        stock_lima=listing.latest_stock_lima,
        stock_other=listing.latest_stock_other,
        category_tier=listing.category_tier,
        is_high_priority=is_hp,
        history=HistoricalStats(),
    )
    listing.latest_deal_score = new_score
    listing.latest_score_breakdown = bd
    db.add(
        PriceSnapshot(
            listing_id=listing.id,
            fx_rate_pen=listing.latest_fx_rate_pen,
            price_regular=listing.latest_price_regular,
            price_promo=listing.latest_price_promo,
            effective_price=listing.latest_effective_price,
            promo_type=listing.latest_promo_type,
            promo_min_qty=listing.latest_promo_min_qty,
            promo_text=listing.latest_promo_text,
            stock_total=listing.latest_stock_total,
            stock_arequipa=listing.latest_stock_arequipa,
            stock_lima=listing.latest_stock_lima,
            stock_other=listing.latest_stock_other,
            deal_score=new_score,
            score_breakdown_json=bd,
        )
    )
    db.commit()

    img_map = _load_images_map(db, [listing.id])
    compact = _compact_product_dict(listing, dcode, img_map.get(listing.id))
    ui_actions = [
        {"type": "refresh_dashboard", "label": "Refrescar vista", "payload": {"listing_id": listing.id}},
        {"type": "open_sku", "label": f"Abrir ficha {listing.dist_sku}", "payload": {"listing_id": listing.id}},
    ]
    return ToolOutcome(
        result={
            "ok": True,
            "sku": listing.dist_sku,
            "previous": {"effective_price": prev_price, "stock_total": prev_total, "stock_arequipa": prev_aqp},
            "current": {
                "effective_price": eff,
                "price_regular": live["price_regular"],
                "stock_total": live["stock_total"],
                "stock_arequipa": live["stock_arequipa"],
                "stock_lima": live["stock_lima"],
                "deal_score": new_score,
            },
            "product": compact,
        },
        products=[compact],
        actions=ui_actions,
    )


@register_tool(
    name="get_alerts_and_rules",
    label="Alertas y reglas",
    description=(
        "Consulta las reglas de alerta configuradas (min_deal_score, canal, activas/pausadas) "
        "y las alertas recientes enviadas en la bandeja."
    ),
    args_model=EmptyArgs,
)
def run_get_alerts_and_rules(db: Session, _args: EmptyArgs) -> ToolOutcome:
    rules = db.scalars(select(AlertRule).order_by(asc(AlertRule.id))).all()
    alerts = db.scalars(select(SentAlert).order_by(desc(SentAlert.created_at)).limit(8)).all()
    unread = db.scalar(select(func.count(SentAlert.id)).where(SentAlert.is_read.is_(False))) or 0
    return ToolOutcome(
        result={
            "unread_count": unread,
            "rules": [
                {
                    "id": r.id,
                    "name": r.name,
                    "min_deal_score": r.min_deal_score,
                    "require_arequipa_or_lima": r.require_arequipa_or_lima,
                    "unit_deals_only": r.unit_deals_only,
                    "channel": r.channel,
                    "cooldown_hours": r.cooldown_hours,
                    "is_active": r.is_active,
                }
                for r in rules
            ],
            "recent_alerts": [
                {
                    "id": a.id,
                    "listing_id": a.listing_id,
                    "title": a.title,
                    "deal_score": a.deal_score,
                    "effective_price": a.effective_price,
                    "channel": a.channel,
                    "is_read": a.is_read,
                    "created_at": a.created_at.isoformat(),
                }
                for a in alerts
            ],
        }
    )


@register_tool(
    name="toggle_or_update_alert_rule",
    label="Edición de regla",
    description=(
        "Modifica el umbral de puntaje mínimo, estado activo o filtro unitario de una regla de alerta existente."
    ),
    args_model=UpdateAlertRuleArgs,
)
def run_toggle_or_update_alert_rule(db: Session, args: UpdateAlertRuleArgs) -> ToolOutcome:
    rule = db.get(AlertRule, args.rule_id)
    if not rule:
        return ToolOutcome(result={"ok": False, "error": f"No existe regla de alerta con ID {args.rule_id}."})
    if args.min_deal_score is not None:
        rule.min_deal_score = args.min_deal_score
    if args.is_active is not None:
        rule.is_active = args.is_active
    if args.unit_deals_only is not None:
        rule.unit_deals_only = args.unit_deals_only
    db.commit()
    db.refresh(rule)
    return ToolOutcome(
        result={
            "ok": True,
            "rule": {
                "id": rule.id,
                "name": rule.name,
                "min_deal_score": rule.min_deal_score,
                "is_active": rule.is_active,
                "unit_deals_only": rule.unit_deals_only,
            },
        },
        actions=[{"type": "refresh_dashboard", "label": "Regla actualizada", "payload": {"rule_id": rule.id}}],
    )


@register_tool(
    name="recover_product_image",
    label="Foto WebP",
    description="Recupera y almacena en caché local WebP la imagen de un producto específico por su listing_id.",
    args_model=RecoverImageArgs,
)
def run_recover_product_image(db: Session, args: RecoverImageArgs) -> ToolOutcome:
    row = db.execute(
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.id == args.listing_id)
    ).first()
    if not row:
        return ToolOutcome(result={"ok": False, "error": "Producto no encontrado."})
    listing, dcode = row
    res = recover_listing_image(db, listing, force_refresh=False, allow_web_search=True)
    img_map = _load_images_map(db, [listing.id])
    compact = _compact_product_dict(listing, dcode, img_map.get(listing.id))
    actions = (
        [{"type": "refresh_dashboard", "label": "Foto guardada", "payload": {"listing_id": listing.id}}]
        if res.status == "cached"
        else []
    )
    return ToolOutcome(
        result={
            "ok": res.status == "cached",
            "status": res.status,
            "source_type": res.source_type,
            "local_image_url": res.local_image_url,
            "product": compact,
        },
        products=[compact],
        actions=actions,
    )


@register_tool(
    name="suggest_dashboard_filter",
    label="Filtro en portada",
    description=(
        "SOLO úsala como complemento secundario cuando el usuario pida explícitamente modificar los filtros "
        "visuales de la pantalla principal ('filtra la portada', 'muéstralo en la tabla'). "
        "NUNCA reemplaces search_deals con esta herramienta ni la llames en lugar de consultar productos."
    ),
    args_model=SuggestDashboardFilterArgs,
)
def run_suggest_dashboard_filter(_db: Session, args: SuggestDashboardFilterArgs) -> ToolOutcome:
    payload = {
        "query": args.query,
        "hub": args.hub,
        "min_score": args.min_score,
        "priority_only": args.priority_only,
        "unit_only": args.unit_only,
    }
    return ToolOutcome(
        result={
            "ok": True,
            "applied_filter": payload,
            "instruction": (
                "Botón UI generado. Si el usuario preguntó por productos, precios u ofertas y aún no llamaste "
                "a search_deals/compare_products, ejecútalo ahora para entregar cifras reales y tarjetas."
            ),
        },
        actions=[{"type": "apply_filter", "label": args.label, "payload": payload}],
    )


@register_tool(
    name="get_user_preference_profile",
    label="Perfil aprendido",
    description=(
        "Consulta el perfil de preferencias aprendido automáticamente a partir de los clics, vistas "
        "y búsquedas del usuario (categorías, marcas, specs, rango de precio, sede preferida y confianza)."
    ),
    args_model=EmptyArgs,
)
def run_get_user_preference_profile(db: Session, _args: EmptyArgs) -> ToolOutcome:
    return ToolOutcome(result=get_user_profile_summary(db))


def execute_tool_call(
    db: Session, name: str, raw_arguments: str | dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate tool parameters via Pydantic and execute registered ORM/live actions."""
    tool = TOOL_REGISTRY.get(name)
    if tool is None:
        return {"error": f"Herramienta desconocida: {name}"}, [], []

    try:
        parsed_args = (
            json.loads(raw_arguments)
            if isinstance(raw_arguments, str) and raw_arguments.strip()
            else (raw_arguments if isinstance(raw_arguments, dict) else {})
        )
    except json.JSONDecodeError:
        return {"error": "Argumentos JSON inválidos para la herramienta."}, [], []

    if not isinstance(parsed_args, dict):
        return {"error": "Los argumentos de herramienta deben ser un objeto JSON."}, [], []

    try:
        validated = tool.args_model(**parsed_args)
    except ValidationError as exc:
        return {"error": f"Parámetros inválidos para {name}: {exc.errors()}"}, [], []

    outcome = tool.handler(db, validated)
    return outcome.result, outcome.products, outcome.actions
