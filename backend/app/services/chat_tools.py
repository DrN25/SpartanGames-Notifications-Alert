"""Validated deterministic PostgreSQL tools exposed to the OpenRouter assistant."""

from __future__ import annotations

import json
from typing import Any, Literal
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.connectors.deltron import DeltronClient
from app.connectors.ingram import IngramClient
from app.db.models import (
    Distributor,
    DistributorListing,
    MasterProduct,
    PriceSnapshot,
    ProductImage,
)
from app.services.image_pipeline import (
    is_placeholder_image_url,
    recover_listing_image,
)


class SearchDealsArgs(BaseModel):
    query: str = Field(default="", max_length=120)
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = "arequipa_lima"
    min_score: int = Field(default=0, ge=0, le=100)
    unit_only: bool = False
    in_stock_only: bool = True
    tier: Literal["all", "core", "extended", "software", "accessories_other"] = "all"
    limit: int = Field(default=6, ge=1, le=12)


class ProductDetailArgs(BaseModel):
    listing_id: int | None = Field(default=None, ge=1)
    sku_or_mpn: str | None = Field(default=None, max_length=120)


class CompareProductsArgs(BaseModel):
    query: str = Field(default="", max_length=120)
    listing_ids: list[int] = Field(default_factory=list, max_length=6)
    hub: Literal["all", "arequipa", "lima", "arequipa_lima"] = "all"
    limit: int = Field(default=5, ge=2, le=6)


class EmptyArgs(BaseModel):
    pass


class RecoverImageArgs(BaseModel):
    listing_id: int = Field(..., ge=1)


TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_deals",
            "description": (
                "Busca ofertas, laptops, SSD, monitores, componentes y productos en PostgreSQL "
                "filtrando por texto libre, hub logístico (Arequipa/Lima), puntaje mínimo 0-100 y promociones por unidad."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Palabra clave, marca, modelo, SKU o MPN (ej. 'Lenovo', 'SSD', 'monitor', 'NV3').",
                    },
                    "hub": {
                        "type": "string",
                        "enum": ["all", "arequipa", "lima", "arequipa_lima"],
                        "description": "Filtro de almacén. Usa 'arequipa' si piden entrega local en Arequipa, o 'arequipa_lima' por defecto.",
                    },
                    "min_score": {
                        "type": "integer",
                        "description": "Puntaje Deal Score mínimo de 0 a 100 (usa 0 si buscas un producto específico para no ocultarlo).",
                    },
                    "unit_only": {
                        "type": "boolean",
                        "description": "Si es true, excluye promos que exigen comprar por volumen o combo.",
                    },
                    "in_stock_only": {
                        "type": "boolean",
                        "description": "Si es true, exige stock > 0.",
                    },
                    "tier": {
                        "type": "string",
                        "enum": ["all", "core", "extended", "software", "accessories_other"],
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Cantidad máxima de resultados (1 a 12).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_product_detail",
            "description": (
                "Obtiene el desglose completo de un SKU específico: precio regular/promo, tipo de promoción, "
                "stock exacto por almacén, desglose del Deal Score, resumen histórico de precios y comparativa por MPN."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "listing_id": {"type": "integer", "description": "ID interno del listado."},
                    "sku_or_mpn": {
                        "type": "string",
                        "description": "SKU del mayorista (ej. NBLEN82YU00X6LM) o MPN (ej. 82YU00X6LM).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_products",
            "description": (
                "Compara varios productos lado a lado por IDs o búsqueda (precio efectivo, descuento %, "
                "stock en Arequipa y Lima, compra mínima y puntaje)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Término común para comparar modelos similares."},
                    "listing_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Lista opcional de IDs internos a comparar.",
                    },
                    "hub": {
                        "type": "string",
                        "enum": ["all", "arequipa", "lima", "arequipa_lima"],
                    },
                    "limit": {"type": "integer", "description": "Entre 2 y 6 productos."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_inventory_summary",
            "description": (
                "Devuelve estadísticas globales del catálogo en PostgreSQL: SKUs totales, con stock, "
                "stock en Arequipa y Lima, ofertas >=60 pts y principales categorías."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sync_and_quota_status",
            "description": (
                "Consulta el estado real de cuota de Deltron (4/4h y 8/24h), ventanas de liberación, "
                "próxima sincronización automática y última corrida registrada."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recover_product_image",
            "description": (
                "Recupera y almacena en caché local la imagen de un producto específico por su listing_id "
                "cuando el usuario pida buscar o actualizar la foto."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "listing_id": {"type": "integer", "description": "ID interno del listado."}
                },
                "required": ["listing_id"],
            },
        },
    },
]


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
        "url": listing.url,
        "image_url": raw_img,
        "local_image_url": local_img_url,
    }


def _load_images_map(db: Session, listing_ids: list[int]) -> dict[int, ProductImage]:
    if not listing_ids:
        return {}
    imgs = db.scalars(select(ProductImage).where(ProductImage.listing_id.in_(listing_ids))).all()
    return {img.listing_id: img for img in imgs}


def run_search_deals(db: Session, args: SearchDealsArgs) -> tuple[dict[str, Any], list[dict[str, Any]]]:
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

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(
            desc(DistributorListing.latest_deal_score),
            desc(DistributorListing.latest_stock_arequipa),
            asc(DistributorListing.latest_effective_price),
        ).limit(args.limit)
    ).all()

    img_map = _load_images_map(db, [l.id for l, _ in rows])
    items = [_compact_product_dict(l, dcode, img_map.get(l.id)) for l, dcode in rows]
    return {"total_matches": total, "returned": len(items), "items": items}, items


def run_get_product_detail(
    db: Session, args: ProductDetailArgs
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    row = None
    base_stmt = select(DistributorListing, Distributor.code).join(
        Distributor, Distributor.id == DistributorListing.distributor_id
    )
    if args.listing_id is not None:
        row = db.execute(base_stmt.where(DistributorListing.id == args.listing_id)).first()
    elif args.sku_or_mpn:
        key = args.sku_or_mpn.strip()
        row = db.execute(
            base_stmt.where(
                (DistributorListing.dist_sku.ilike(key))
                | (DistributorListing.part_number.ilike(key))
            ).limit(1)
        ).first()
        if not row:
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

    if not row:
        return {"found": False, "error": "No se encontró ningún producto con ese identificador."}, []

    listing, dcode = row
    img_map = _load_images_map(db, [listing.id])
    compact = _compact_product_dict(listing, dcode, img_map.get(listing.id))

    snaps = db.scalars(
        select(PriceSnapshot)
        .where(PriceSnapshot.listing_id == listing.id)
        .order_by(asc(PriceSnapshot.captured_at))
        .limit(90)
    ).all()
    eff_prices = [s.effective_price for s in snaps if s.effective_price is not None]
    history_summary = {
        "points_count": len(snaps),
        "min_effective_price": min(eff_prices) if eff_prices else listing.latest_effective_price,
        "max_effective_price": max(eff_prices) if eff_prices else listing.latest_effective_price,
        "avg_effective_price": (
            round(sum(eff_prices) / len(eff_prices), 2) if eff_prices else listing.latest_effective_price
        ),
    }

    peers_data = []
    if listing.master_product_id:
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
            "cross_distributor_peers": peers_data,
        },
    }
    return detail, [compact]


def run_compare_products(
    db: Session, args: CompareProductsArgs
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if args.listing_ids:
        rows = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.id.in_(args.listing_ids))
        ).all()
        img_map = _load_images_map(db, [l.id for l, _ in rows])
        items = [_compact_product_dict(l, dc, img_map.get(l.id)) for l, dc in rows]
        return {"compared": len(items), "items": items}, items

    search_res, items = run_search_deals(
        db,
        SearchDealsArgs(
            query=args.query,
            hub=args.hub,
            min_score=0,
            in_stock_only=True,
            limit=args.limit,
        ),
    )
    return {"compared": len(items), "total_matches": search_res["total_matches"], "items": items}, items


def run_get_inventory_summary(db: Session) -> tuple[dict[str, Any], list[dict[str, Any]]]:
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
    _, top_items = run_search_deals(
        db, SearchDealsArgs(hub="arequipa_lima", min_score=50, limit=5)
    )
    summary = {
        "total_skus": total_skus,
        "in_stock": in_stock,
        "arequipa_in_stock": aqp_stock,
        "lima_in_stock": lima_stock,
        "unit_deals": unit_deals,
        "high_score_deals": high_score_deals,
        "cross_matched_products": matched,
        "top_categories": top_cats,
        "sample_top_deals": top_items,
    }
    return summary, top_items


def run_get_sync_and_quota_status(db: Session) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    deltron = DeltronClient()
    ingram = IngramClient()
    return {
        "deltron": {
            "configured": deltron.is_configured(),
            "quota": deltron.get_quota_status(db),
        },
        "ingram": {
            "configured": ingram.is_configured(),
            "env": ingram.settings.ingram_env,
        },
    }, []


def run_recover_product_image(
    db: Session, args: RecoverImageArgs
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    row = db.execute(
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.id == args.listing_id)
    ).first()
    if not row:
        return {"ok": False, "error": "Producto no encontrado."}, []
    listing, dcode = row
    res = recover_listing_image(db, listing, force_refresh=False, allow_web_search=True)
    img_map = _load_images_map(db, [listing.id])
    compact = _compact_product_dict(listing, dcode, img_map.get(listing.id))
    return {
        "ok": res.status == "cached",
        "status": res.status,
        "source_type": res.source_type,
        "local_image_url": res.local_image_url,
        "product": compact,
    }, [compact]


def execute_tool_call(
    db: Session, name: str, raw_arguments: str | dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validate tool parameters via Pydantic and execute deterministic ORM read queries."""
    try:
        parsed_args = (
            json.loads(raw_arguments)
            if isinstance(raw_arguments, str) and raw_arguments.strip()
            else (raw_arguments if isinstance(raw_arguments, dict) else {})
        )
    except json.JSONDecodeError:
        return {"error": "Argumentos JSON inválidos para la herramienta."}, []

    try:
        if name == "search_deals":
            return run_search_deals(db, SearchDealsArgs(**parsed_args))
        if name == "get_product_detail":
            return run_get_product_detail(db, ProductDetailArgs(**parsed_args))
        if name == "compare_products":
            return run_compare_products(db, CompareProductsArgs(**parsed_args))
        if name == "get_inventory_summary":
            EmptyArgs(**parsed_args)
            return run_get_inventory_summary(db)
        if name == "get_sync_and_quota_status":
            EmptyArgs(**parsed_args)
            return run_get_sync_and_quota_status(db)
        if name == "recover_product_image":
            return run_recover_product_image(db, RecoverImageArgs(**parsed_args))
        return {"error": f"Herramienta desconocida: {name}"}, []
    except ValidationError as exc:
        return {"error": f"Parámetros inválidos para {name}: {exc.errors()}"}, []
