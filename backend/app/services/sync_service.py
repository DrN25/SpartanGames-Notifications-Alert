"""Catalog ingestion, MPN matching, historical scoring, and alert evaluation pipeline."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.connectors.base import NormalizedItem
from app.connectors.deltron import DeltronClient, last_scheduled_lima_slot
from app.connectors.ingram import IngramClient
from app.db.models import (
    AlertRule,
    Distributor,
    DistributorListing,
    MasterProduct,
    PriceSnapshot,
    PromoClassificationCache,
    SentAlert,
    SyncRun,
)
from app.intelligence.analyst import analyze_top_deals_with_llm
from app.intelligence.categories import (
    classify_category_tier,
    is_high_priority_hardware,
    normalize_brand,
    normalize_mpn,
)
from app.intelligence.promo_classifier import (
    PromoVerdict,
    classify_promo_rules,
    classify_promo_with_openrouter,
    make_promo_hash,
)
from app.intelligence.scorer import (
    HistoricalStats,
    compute_deal_score,
    compute_effective_price,
    compute_historical_stats,
)
from app.notifications.whatsapp import WhatsAppNotifier, format_deal_whatsapp_message


def ensure_seed_data(db: Session) -> None:
    """Seed distributors and a sensible default alert rule if absent."""
    for code, name in (("deltron", "Grupo Deltron S.A."), ("ingram", "Ingram Micro Perú")):
        if not db.scalar(select(Distributor).where(Distributor.code == code)):
            db.add(Distributor(code=code, name=name, currency="USD", tax_included=False))

    if not db.scalar(select(AlertRule)):
        db.add(
            AlertRule(
                name="Ofertas Top Arequipa/Lima (Puntaje >= 65)",
                min_deal_score=65,
                require_arequipa_or_lima=False,
                unit_deals_only=True,
                allowed_tiers_json=["core", "extended", "software"],
                keywords_json=[],
                channel="both",
                cooldown_hours=72,
                is_active=True,
            )
        )
    db.commit()


def _resolve_master_product(
    item: NormalizedItem,
    category_tier: str,
    masters_by_key: dict[tuple[str, str], MasterProduct],
    masters_by_upc: dict[str, MasterProduct],
    db: Session,
) -> MasterProduct | None:
    brand_norm = normalize_brand(item.brand_raw)
    mpn_norm = normalize_mpn(item.part_number)

    if item.ean_upc and item.ean_upc in masters_by_upc:
        return masters_by_upc[item.ean_upc]

    if brand_norm and mpn_norm:
        key = (brand_norm, mpn_norm)
        existing = masters_by_key.get(key)
        if existing:
            if item.ean_upc and not existing.ean_upc:
                existing.ean_upc = item.ean_upc
                masters_by_upc[item.ean_upc] = existing
            return existing

        master = MasterProduct(
            brand_normalized=brand_norm,
            mpn_normalized=mpn_norm,
            mpn_raw=item.part_number or mpn_norm,
            ean_upc=item.ean_upc,
            canonical_name=item.title,
            category_name=item.category_name,
            category_tier=category_tier,
            image_url=item.image_url,
        )
        db.add(master)
        masters_by_key[key] = master
        if item.ean_upc:
            masters_by_upc[item.ean_upc] = master
        return master
    return None


def _classify_cached(
    raw_text: str | None,
    price_regular: float | None,
    price_promo: float | None,
    cache_map: dict[str, PromoClassificationCache],
    db: Session,
    *,
    allow_llm: bool,
) -> PromoVerdict:
    text = (raw_text or "").strip()
    if not text and not price_promo:
        return PromoVerdict(promo_type="NO_PROMO", reasoning="Sin promoción")

    key = make_promo_hash(text, price_regular, price_promo)
    cached = cache_map.get(key)
    if cached:
        return PromoVerdict(
            promo_type=cached.promo_type,
            min_qty=cached.min_qty,
            gift_description=cached.gift_description,
            combo_required=cached.combo_required,
            classified_by=cached.classified_by,
            confidence=cached.confidence,
            reasoning=cached.reasoning,
        )

    verdict = classify_promo_rules(text, price_regular, price_promo)
    if verdict is None and allow_llm and text:
        verdict = classify_promo_with_openrouter(text, price_regular, price_promo)
    if verdict is None:
        is_lower = bool(price_regular and price_promo and price_promo < price_regular)
        verdict = PromoVerdict(
            promo_type="UNIT_DISCOUNT" if is_lower else "UNKNOWN",
            min_qty=1,
            classified_by="fallback",
            confidence=0.6,
            reasoning="Clasificación por defecto",
        )

    if text:
        row = PromoClassificationCache(
            text_hash=key,
            raw_text=text,
            promo_type=verdict.promo_type,
            min_qty=verdict.min_qty,
            gift_description=verdict.gift_description,
            combo_required=verdict.combo_required,
            classified_by=verdict.classified_by,
            confidence=verdict.confidence,
            reasoning=verdict.reasoning,
        )
        db.add(row)
        cache_map[key] = row
    return verdict


def ingest_items(
    db: Session,
    *,
    distributor_code: str,
    trigger_type: str,
    endpoint: str,
    items: list[NormalizedItem],
    allow_llm_classification: bool = True,
) -> dict:
    """Persist normalized distributor items, compute Deal Scores, and evaluate alert rules."""
    ensure_seed_data(db)
    distributor = db.scalar(select(Distributor).where(Distributor.code == distributor_code))
    if not distributor:
        raise ValueError(f"Distribuidor desconocido: {distributor_code}")

    sync_run = SyncRun(
        distributor_code=distributor_code,
        trigger_type=trigger_type,
        endpoint=endpoint,
        status="running",
    )
    db.add(sync_run)
    db.flush()

    now = datetime.now(timezone.utc)
    masters = db.scalars(select(MasterProduct)).all()
    masters_by_key = {(m.brand_normalized, m.mpn_normalized): m for m in masters}
    masters_by_upc = {m.ean_upc: m for m in masters if m.ean_upc}

    listings = db.scalars(
        select(DistributorListing).where(DistributorListing.distributor_id == distributor.id)
    ).all()
    listings_by_sku = {l.dist_sku: l for l in listings}

    # Preload 90-day effective prices per listing in a single query
    cutoff_90d = now - timedelta(days=90)
    hist_rows = db.execute(
        select(PriceSnapshot.listing_id, PriceSnapshot.effective_price)
        .join(DistributorListing, DistributorListing.id == PriceSnapshot.listing_id)
        .where(
            DistributorListing.distributor_id == distributor.id,
            PriceSnapshot.captured_at >= cutoff_90d,
            PriceSnapshot.effective_price.is_not(None),
        )
        .order_by(PriceSnapshot.captured_at.asc())
    ).all()
    hist_map: dict[int, list[float]] = defaultdict(list)
    for lid, eff in hist_rows:
        hist_map[lid].append(float(eff))

    # Preload lowest active in-stock competing distributor price per master_product_id
    comp_rows = db.execute(
        select(DistributorListing.master_product_id, DistributorListing.latest_effective_price)
        .where(
            DistributorListing.distributor_id != distributor.id,
            DistributorListing.master_product_id.is_not(None),
            DistributorListing.latest_stock_total > 0,
            DistributorListing.latest_effective_price.is_not(None),
        )
    ).all()
    comp_min_price: dict[int, float] = {}
    for mpid, cprice in comp_rows:
        if mpid not in comp_min_price or float(cprice) < comp_min_price[mpid]:
            comp_min_price[mpid] = float(cprice)

    promo_cache_map = {
        c.text_hash: c for c in db.scalars(select(PromoClassificationCache)).all()
    }

    in_stock_count = 0
    promos_found = 0
    top_score = 0
    seen_skus: set[str] = set()
    updated_listings: list[DistributorListing] = []

    for item in items:
        seen_skus.add(item.dist_sku)
        cat_tier = classify_category_tier(item.category_name)
        master = _resolve_master_product(item, cat_tier, masters_by_key, masters_by_upc, db)

        listing = listings_by_sku.get(item.dist_sku)
        if not listing:
            listing = DistributorListing(
                distributor_id=distributor.id,
                dist_sku=item.dist_sku,
                title=item.title,
            )
            db.add(listing)
            listings_by_sku[item.dist_sku] = listing

        listing.master_product = master
        listing.mini_code = item.mini_code
        listing.part_number = item.part_number
        listing.brand_raw = item.brand_raw
        listing.title = item.title
        listing.description_small = item.description_small
        listing.category_name = item.category_name
        listing.subcategory_name = item.subcategory_name
        listing.category_tier = cat_tier
        listing.use_type_name = item.use_type_name
        listing.condition_name = item.condition_name
        listing.warranty = item.warranty
        listing.url = item.url
        listing.image_url = item.image_url
        listing.is_active = True

        verdict = _classify_cached(
            item.promo_text,
            item.price_regular,
            item.price_promo,
            promo_cache_map,
            db,
            allow_llm=allow_llm_classification,
        )
        effective_price = compute_effective_price(item.price_regular, item.price_promo, verdict.promo_type)

        hist_stats = (
            compute_historical_stats(hist_map.get(listing.id, []))
            if listing.id
            else HistoricalStats()
        )
        competitor_price = comp_min_price.get(master.id) if (master and master.id) else None

        score, breakdown = compute_deal_score(
            price_regular=item.price_regular,
            price_promo=item.price_promo,
            effective_price=effective_price,
            promo_type=verdict.promo_type,
            promo_min_qty=verdict.min_qty,
            stock_arequipa=item.stock_arequipa,
            stock_lima=item.stock_lima,
            stock_other=item.stock_other,
            category_tier=cat_tier,
            history=hist_stats,
            competitor_price=competitor_price,
            is_high_priority=is_high_priority_hardware(item.category_name, item.title),
        )

        total_stock = item.stock_arequipa + item.stock_lima + item.stock_other
        if total_stock > 0:
            in_stock_count += 1
        if verdict.promo_type not in ("NO_PROMO", "UNKNOWN"):
            promos_found += 1
        top_score = max(top_score, score)

        listing.latest_price_regular = item.price_regular
        listing.latest_price_promo = item.price_promo
        listing.latest_effective_price = effective_price
        listing.latest_fx_rate_pen = item.fx_rate_pen
        listing.latest_promo_type = verdict.promo_type
        listing.latest_promo_min_qty = verdict.min_qty
        listing.latest_promo_text = item.promo_text
        listing.latest_stock_total = total_stock
        listing.latest_stock_arequipa = item.stock_arequipa
        listing.latest_stock_lima = item.stock_lima
        listing.latest_stock_other = item.stock_other
        listing.latest_warehouses_json = item.warehouses_json
        listing.latest_transit_json = item.transit_json
        listing.latest_deal_score = score
        listing.latest_score_breakdown = breakdown
        listing.latest_synced_at = now
        updated_listings.append(listing)

        db.add(
            PriceSnapshot(
                listing=listing,
                sync_run_id=sync_run.id,
                captured_at=now,
                currency="USD",
                fx_rate_pen=item.fx_rate_pen,
                price_regular=item.price_regular,
                price_promo=item.price_promo,
                effective_price=effective_price,
                promo_type=verdict.promo_type,
                promo_min_qty=verdict.min_qty,
                promo_text=item.promo_text,
                stock_total=total_stock,
                stock_arequipa=item.stock_arequipa,
                stock_lima=item.stock_lima,
                stock_other=item.stock_other,
                deal_score=score,
                score_breakdown_json=breakdown,
            )
        )

    # Flush so new listings get IDs before alert evaluation
    db.flush()

    sync_run.status = "completed"
    sync_run.items_fetched = len(items)
    sync_run.items_in_stock = in_stock_count
    sync_run.promos_found = promos_found
    sync_run.top_score = top_score
    sync_run.finished_at = datetime.now(timezone.utc)
    db.commit()

    alerts_created = evaluate_alerts(
        db,
        distributor_code=distributor_code,
        allow_llm=allow_llm_classification,
    )
    return {
        "sync_run_id": sync_run.id,
        "distributor": distributor_code,
        "items_fetched": len(items),
        "items_in_stock": in_stock_count,
        "promos_found": promos_found,
        "top_score": top_score,
        "alerts_created": alerts_created,
    }


def evaluate_alerts(
    db: Session,
    *,
    distributor_code: str | None = None,
    allow_llm: bool = True,
) -> int:
    """Evaluate active alert rules against latest listings and dispatch in-app / WhatsApp alerts."""
    rules = db.scalars(select(AlertRule).where(AlertRule.is_active.is_(True))).all()
    if not rules:
        return 0

    query = (
        select(DistributorListing, Distributor.code)
        .join(Distributor, Distributor.id == DistributorListing.distributor_id)
        .where(DistributorListing.is_active.is_(True), DistributorListing.latest_stock_total > 0)
    )
    if distributor_code:
        query = query.where(Distributor.code == distributor_code)
    rows = db.execute(query.order_by(desc(DistributorListing.latest_deal_score))).all()

    now = datetime.now(timezone.utc)
    wa = WhatsAppNotifier()
    created_count = 0

    for rule in rules:
        allowed_tiers = set(rule.allowed_tiers_json or ["core", "extended", "software"])
        keywords = [k.strip().lower() for k in (rule.keywords_json or []) if k.strip()]
        cooldown_cutoff = now - timedelta(hours=rule.cooldown_hours)

        matched_dicts: list[tuple[DistributorListing, dict]] = []
        for listing, dcode in rows:
            if listing.latest_deal_score < rule.min_deal_score:
                continue
            if listing.category_tier not in allowed_tiers:
                continue
            if rule.require_arequipa_or_lima and (listing.latest_stock_arequipa + listing.latest_stock_lima) <= 0:
                continue
            if rule.unit_deals_only and listing.latest_promo_type in ("VOLUME_TIER", "BUNDLE_COMBO", "PRICE_HIGHER_GIFT"):
                continue
            if keywords and not any(kw in listing.title.lower() for kw in keywords):
                continue

            recent = db.scalar(
                select(SentAlert).where(
                    SentAlert.listing_id == listing.id,
                    SentAlert.created_at >= cooldown_cutoff,
                )
            )
            if recent and (
                listing.latest_effective_price is None
                or recent.effective_price is None
                or listing.latest_effective_price >= recent.effective_price * 0.98
            ):
                continue

            deal_dict = {
                "dist_sku": listing.dist_sku,
                "distributor_code": dcode,
                "part_number": listing.part_number,
                "brand_raw": listing.brand_raw,
                "category_name": listing.category_name,
                "title": listing.title,
                "url": listing.url,
                "latest_price_regular": listing.latest_price_regular,
                "latest_price_promo": listing.latest_price_promo,
                "latest_effective_price": listing.latest_effective_price,
                "latest_promo_type": listing.latest_promo_type,
                "latest_promo_text": listing.latest_promo_text,
                "latest_stock_arequipa": listing.latest_stock_arequipa,
                "latest_stock_lima": listing.latest_stock_lima,
                "latest_stock_total": listing.latest_stock_total,
                "latest_stock_other": listing.latest_stock_other,
                "latest_deal_score": listing.latest_deal_score,
            }
            matched_dicts.append((listing, deal_dict))
            if len(matched_dicts) >= 15:
                break

        if not matched_dicts:
            continue

        llm_result = (
            analyze_top_deals_with_llm([d for _, d in matched_dicts])
            if allow_llm
            else {"insights": {}}
        )
        insights = llm_result.get("insights", {})

        for listing, deal_dict in matched_dicts:
            sku_insight = insights.get(listing.dist_sku) or {}
            if sku_insight and sku_insight.get("recommended") is False:
                continue

            msg = format_deal_whatsapp_message(deal_dict)
            note = sku_insight.get("note")
            if note:
                msg = f"{msg}\n🤖 {note}"

            wa_status = "in_app_only"
            external_id = None
            if rule.channel in ("whatsapp", "both"):
                res = wa.send_text(msg)
                wa_status = res.get("status", "skipped_unconfigured")
                external_id = res.get("external_id")

            db.add(
                SentAlert(
                    listing_id=listing.id,
                    rule_id=rule.id,
                    channel=rule.channel,
                    deal_score=listing.latest_deal_score,
                    effective_price=listing.latest_effective_price,
                    title=f"[{listing.latest_deal_score}/100] {listing.title[:200]}",
                    message_body=msg,
                    llm_insight=note,
                    status=wa_status,
                    external_id=external_id,
                )
            )
            created_count += 1

    db.commit()
    return created_count


def sync_deltron(db: Session, *, trigger_type: str = "manual", use_cache_if_exists: bool = False) -> dict:
    """Sync Deltron catalog (either from live API or cached probe file)."""
    client = DeltronClient()
    if use_cache_if_exists:
        items = client.load_cached_catalog()
        return ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="cache_import",
            endpoint="cache://deltron_catalogo_raw.json",
            items=items,
        )

    quota = client.get_quota_status(db)
    if not quota["can_sync_catalog"]:
        raise RuntimeError(
            f"Cuota de /api/catalogo alcanzada ({quota['used_4h']}/{quota['limit_4h']} en 4h, "
            f"{quota['used_24h']}/{quota['limit_24h']} en 24h). Usa la caché o espera."
        )
    items = client.fetch_catalog(db)
    return ingest_items(
        db,
        distributor_code="deltron",
        trigger_type=trigger_type,
        endpoint="/api/catalogo",
        items=items,
    )


def sync_ingram(db: Session, *, trigger_type: str = "manual") -> dict:
    """Sync Ingram Micro Peru catalog via Reseller API v6."""
    client = IngramClient()
    if not client.is_configured():
        raise RuntimeError("Ingram Micro API aún no tiene CLIENT_ID/CLIENT_SECRET configurados (en revisión).")
    items = client.fetch_catalog(db)
    return ingest_items(
        db,
        distributor_code="ingram",
        trigger_type=trigger_type,
        endpoint="/resellers/v6/catalog+priceandavailability",
        items=items,
    )


def should_run_catchup_sync(
    db: Session,
    *,
    distributor_code: str,
    now_utc: datetime | None = None,
) -> bool:
    """Return True if no completed live sync happened since the latest 08:00 or 20:00 Lima slot."""
    now = now_utc or datetime.now(timezone.utc)
    last_slot = last_scheduled_lima_slot(now)

    stmt = (
        select(SyncRun.id)
        .where(
            SyncRun.distributor_code == distributor_code,
            SyncRun.trigger_type.in_(("cron", "manual")),
            SyncRun.status == "completed",
            SyncRun.started_at >= last_slot,
        )
        .limit(1)
    )
    if distributor_code == "deltron":
        stmt = stmt.where(SyncRun.endpoint == "/api/catalogo")

    return db.scalar(stmt) is None


def run_catchup_sync_if_missed(db: Session) -> dict:
    """Run missed 08:00/20:00 syncs on irregular local startup without exceeding quota."""
    outcome: dict[str, str] = {}
    now = datetime.now(timezone.utc)

    deltron = DeltronClient()
    if deltron.is_configured() and should_run_catchup_sync(db, distributor_code="deltron", now_utc=now):
        quota = deltron.get_quota_status(db)
        if quota["can_sync_catalog"]:
            try:
                res = sync_deltron(db, trigger_type="cron")
                outcome["deltron"] = f"catchup_ok:{res['items_fetched']}"
            except Exception as exc:
                outcome["deltron"] = f"catchup_error:{exc}"
        else:
            outcome["deltron"] = "quota_limit_skipped"
    else:
        outcome["deltron"] = "up_to_date"

    ingram = IngramClient()
    if ingram.is_configured() and should_run_catchup_sync(db, distributor_code="ingram", now_utc=now):
        try:
            res = sync_ingram(db, trigger_type="cron")
            outcome["ingram"] = f"catchup_ok:{res['items_fetched']}"
        except Exception as exc:
            outcome["ingram"] = f"catchup_error:{exc}"
    else:
        outcome["ingram"] = "skipped_or_up_to_date"

    return outcome
