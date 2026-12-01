"""Implicit-feedback user preference engine using exponential time decay & log1p feature scoring."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
from typing import Any

from sqlalchemy import asc, delete, desc, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    DistributorListing,
    UserInteractionEvent,
    UserPreferenceFeature,
    UserProductAffinity,
)
from app.intelligence.categories import normalize_brand

# Half-life of 14 days so recent hardware interest smoothly adapts over time
DECAY_HALF_LIFE_DAYS = 14.0
DECAY_LAMBDA = math.log(2.0) / DECAY_HALF_LIFE_DAYS

# Intent weights ordered from soft browsing signals to high-intent buying actions
EVENT_BASE_WEIGHTS: dict[str, float] = {
    "view_detail": 2.0,
    "tab_switch": 1.4,
    "dwell_detail": 2.2,
    "image_fetch": 1.8,
    "chat_pin": 3.5,
    "chat_ask": 4.2,
    "live_verify": 5.0,
    "external_click": 6.5,
    "search_filter": 1.4,
}

# Family weights sum cleanly to 100 pts (with direct SKU boost up to +15 capped at 100)
FAMILY_MAX_PTS: dict[str, float] = {
    "category": 32.0,
    "subcategory": 16.0,
    "brand": 20.0,
    "keyword": 18.0,
    "price_band": 8.0,
    "hub": 6.0,
}

TECH_KEYWORD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("DDR5", re.compile(r"\bDDR5\b|PC5-", re.IGNORECASE)),
    ("DDR4", re.compile(r"\bDDR4\b|PC4-", re.IGNORECASE)),
    ("RTX", re.compile(r"\bRTX\s?\d{3,4}", re.IGNORECASE)),
    ("GTX", re.compile(r"\bGTX\s?\d{3,4}", re.IGNORECASE)),
    ("RADEON RX", re.compile(r"\bRX\s?\d{3,4}", re.IGNORECASE)),
    ("NVME M.2", re.compile(r"\bNVME\b|\bM\.?2\b", re.IGNORECASE)),
    ("SSD", re.compile(r"\bSSD\b", re.IGNORECASE)),
    ("RYZEN 9", re.compile(r"\b(?:RYZEN\s*9|R9)[-\s]", re.IGNORECASE)),
    ("RYZEN 7", re.compile(r"\b(?:RYZEN\s*7|R7)[-\s]", re.IGNORECASE)),
    ("RYZEN 5", re.compile(r"\b(?:RYZEN\s*5|R5)[-\s]", re.IGNORECASE)),
    ("CORE ULTRA", re.compile(r"\bCORE\s*(?:ULTRA|3|5|7|9)\b", re.IGNORECASE)),
    ("CORE I7/I9", re.compile(r"\bI[79]-\d{4,5}", re.IGNORECASE)),
    ("CORE I5", re.compile(r"\bI5-\d{4,5}", re.IGNORECASE)),
    ("32GB+", re.compile(r"\b(?:32|64)\s?G[B]?\b", re.IGNORECASE)),
    ("16GB", re.compile(r"\b16\s?G[B]?\b", re.IGNORECASE)),
    ("1TB+", re.compile(r"\b(?:1|2|4)\s?TB\b", re.IGNORECASE)),
    ("IPS / GAMING HZ", re.compile(r"\b(?:IPS|144HZ|165HZ|180HZ|240HZ)\b", re.IGNORECASE)),
    ("WIFI 6", re.compile(r"\bWI-?FI\s*6E?\b|\bAX\d{4}\b", re.IGNORECASE)),
]


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def decay_multiplier(last_at: datetime | None, now: datetime) -> float:
    """Compute exponential decay factor exp(-lambda * age_days)."""
    delta_sec = max(0.0, (now - _ensure_utc(last_at)).total_seconds())
    age_days = delta_sec / 86400.0
    return math.exp(-DECAY_LAMBDA * age_days)


def price_band_label(effective_price: float | None) -> str | None:
    if effective_price is None or effective_price <= 0:
        return None
    if effective_price < 60:
        return "Económico (<$60)"
    if effective_price < 200:
        return "Medio ($60–$200)"
    if effective_price < 600:
        return "Performance ($200–$600)"
    if effective_price < 1200:
        return "Gama Alta ($600–$1,200)"
    return "Workstation ($1,200+)"


def extract_listing_features(listing: DistributorListing) -> list[tuple[str, str, float]]:
    """Extract normalized multi-attribute features and relative weights from a product listing."""
    features: list[tuple[str, str, float]] = []

    if listing.category_name:
        features.append(("category", listing.category_name.strip().upper(), 1.0))
    if listing.subcategory_name:
        features.append(("subcategory", listing.subcategory_name.strip().upper(), 0.9))

    brand = normalize_brand(listing.brand_raw)
    if brand and brand not in ("GENERICO", "SIN MARCA", "UNKNOWN"):
        features.append(("brand", brand, 1.0))

    text_blob = f"{listing.title or ''} {listing.description_small or ''}"
    matched_kw = 0
    for label, pattern in TECH_KEYWORD_PATTERNS:
        if pattern.search(text_blob):
            features.append(("keyword", label, 0.85))
            matched_kw += 1
            if matched_kw >= 4:
                break

    band = price_band_label(listing.latest_effective_price)
    if band:
        features.append(("price_band", band, 0.8))

    if listing.latest_stock_arequipa > 0:
        features.append(("hub", "AREQUIPA", 1.0))
    elif listing.latest_stock_lima > 0:
        features.append(("hub", "LIMA", 0.75))

    return features


def compute_event_weight(event_type: str, dwell_seconds: float = 0.0) -> float:
    """Calculate implicit intent weight using log1p dwell-time scaling (capped cleanly)."""
    base = EVENT_BASE_WEIGHTS.get(event_type, 1.5)
    if event_type == "dwell_detail":
        clamped_sec = max(1.0, min(dwell_seconds, 240.0))
        # Log-saturation around 45s reading time: ~0.4x at 4s, ~1.0x at 45s, capped at 1.8x
        dwell_mult = min(1.8, math.log1p(clamped_sec) / math.log1p(45.0))
        return round(base * max(0.35, dwell_mult), 3)
    return base


def _upsert_feature_weight(
    db: Session,
    *,
    profile_key: str,
    feature_type: str,
    feature_value: str,
    add_weight: float,
    now: datetime,
    existing_map: dict[tuple[str, str], UserPreferenceFeature],
) -> None:
    if not feature_value or add_weight <= 0:
        return
    clean_val = feature_value[:158]
    key = (feature_type, clean_val)
    row = existing_map.get(key)
    if row is None:
        row = UserPreferenceFeature(
            profile_key=profile_key,
            feature_type=feature_type,
            feature_value=clean_val,
            raw_weight=add_weight,
            decayed_weight=add_weight,
            interaction_count=1,
            last_interacted_at=now,
        )
        db.add(row)
        existing_map[key] = row
    else:
        prev_decayed = row.decayed_weight * decay_multiplier(row.last_interacted_at, now)
        row.raw_weight = round(row.raw_weight + add_weight, 4)
        row.decayed_weight = round(prev_decayed + add_weight, 4)
        row.interaction_count += 1
        row.last_interacted_at = now


def _apply_event_to_state(
    db: Session,
    *,
    event: UserInteractionEvent,
    listing: DistributorListing | None,
    existing_feats: dict[tuple[str, str], UserPreferenceFeature],
    existing_affs: dict[int, UserProductAffinity],
) -> None:
    """Apply one interaction event onto mutable feature and product affinity state."""
    now = _ensure_utc(event.created_at)
    weight = float(event.weight)
    profile_key = event.profile_key

    if listing is not None:
        for ftype, fval, rel_weight in extract_listing_features(listing):
            _upsert_feature_weight(
                db,
                profile_key=profile_key,
                feature_type=ftype,
                feature_value=fval,
                add_weight=weight * rel_weight,
                now=now,
                existing_map=existing_feats,
            )

        aff = existing_affs.get(listing.id)
        if aff is None:
            aff = UserProductAffinity(
                profile_key=profile_key,
                listing_id=listing.id,
                view_count=0,
                live_verify_count=0,
                external_click_count=0,
                chat_count=0,
                total_dwell_seconds=0.0,
                decayed_interest=weight,
                last_interacted_at=now,
            )
            db.add(aff)
            existing_affs[listing.id] = aff
        else:
            aff.decayed_interest = round(
                aff.decayed_interest * decay_multiplier(aff.last_interacted_at, now) + weight, 4
            )
            aff.last_interacted_at = now

        if event.event_type == "view_detail":
            aff.view_count += 1
        elif event.event_type == "live_verify":
            aff.live_verify_count += 1
        elif event.event_type == "external_click":
            aff.external_click_count += 1
        elif event.event_type in ("chat_ask", "chat_pin"):
            aff.chat_count += 1
        elif event.event_type == "dwell_detail":
            aff.total_dwell_seconds = round(aff.total_dwell_seconds + max(0.0, float(event.dwell_seconds)), 1)

    elif event.metadata_json:
        metadata = event.metadata_json
        hub = str(metadata.get("hub") or "").lower()
        if hub == "arequipa":
            _upsert_feature_weight(
                db,
                profile_key=profile_key,
                feature_type="hub",
                feature_value="AREQUIPA",
                add_weight=weight,
                now=now,
                existing_map=existing_feats,
            )
        elif hub == "lima":
            _upsert_feature_weight(
                db,
                profile_key=profile_key,
                feature_type="hub",
                feature_value="LIMA",
                add_weight=weight,
                now=now,
                existing_map=existing_feats,
            )

        if metadata.get("priority_only"):
            for cat_name in ("MEMORIAS RAM", "TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO"):
                _upsert_feature_weight(
                    db,
                    profile_key=profile_key,
                    feature_type="category",
                    feature_value=cat_name,
                    add_weight=weight * 0.8,
                    now=now,
                    existing_map=existing_feats,
                )

        query_txt = str(metadata.get("query") or "").strip()
        if query_txt:
            for label, pattern in TECH_KEYWORD_PATTERNS:
                if pattern.search(query_txt):
                    _upsert_feature_weight(
                        db,
                        profile_key=profile_key,
                        feature_type="keyword",
                        feature_value=label,
                        add_weight=weight,
                        now=now,
                        existing_map=existing_feats,
                    )
            for token in re.findall(r"[A-Za-z0-9]{3,}", query_txt.upper())[:2]:
                if token in ("KINGSTON", "CORSAIR", "ASUS", "LENOVO", "GIGABYTE", "MSI", "LG", "SAMSUNG", "HP", "AMD", "INTEL", "TEAMGROUP", "CRUCIAL", "NVIDIA"):
                    _upsert_feature_weight(
                        db,
                        profile_key=profile_key,
                        feature_type="brand",
                        feature_value=token,
                        add_weight=weight,
                        now=now,
                        existing_map=existing_feats,
                    )


def record_user_interaction(
    db: Session,
    *,
    event_type: str,
    listing_id: int | None = None,
    dwell_seconds: float = 0.0,
    surface: str = "opportunities",
    metadata: dict[str, Any] | None = None,
    profile_key: str = "default",
    now_utc: datetime | None = None,
) -> UserInteractionEvent:
    """Persist one implicit signal and incrementally update decayed preference & product tables."""
    now = now_utc or datetime.now(timezone.utc)
    weight = compute_event_weight(event_type, dwell_seconds)

    listing = db.get(DistributorListing, listing_id) if listing_id is not None else None
    event = UserInteractionEvent(
        profile_key=profile_key,
        listing_id=listing.id if listing else None,
        event_type=event_type,
        surface=surface[:32],
        dwell_seconds=max(0.0, float(dwell_seconds)),
        weight=weight,
        metadata_json=metadata,
        created_at=now,
    )
    db.add(event)

    existing_feats = {
        (row.feature_type, row.feature_value): row
        for row in db.scalars(
            select(UserPreferenceFeature).where(UserPreferenceFeature.profile_key == profile_key)
        ).all()
    }
    existing_affs: dict[int, UserProductAffinity] = {}
    if listing is not None:
        aff = db.scalar(
            select(UserProductAffinity).where(
                UserProductAffinity.profile_key == profile_key,
                UserProductAffinity.listing_id == listing.id,
            )
        )
        if aff is not None:
            existing_affs[listing.id] = aff

    _apply_event_to_state(
        db,
        event=event,
        listing=listing,
        existing_feats=existing_feats,
        existing_affs=existing_affs,
    )

    db.commit()
    db.refresh(event)
    return event


def rebuild_profile_aggregates(db: Session, *, profile_key: str = "default") -> None:
    """Recompute feature weights and product affinities deterministically from remaining events."""
    db.execute(delete(UserPreferenceFeature).where(UserPreferenceFeature.profile_key == profile_key))
    db.execute(delete(UserProductAffinity).where(UserProductAffinity.profile_key == profile_key))
    db.flush()

    events = db.scalars(
        select(UserInteractionEvent)
        .where(UserInteractionEvent.profile_key == profile_key)
        .order_by(asc(UserInteractionEvent.created_at), asc(UserInteractionEvent.id))
    ).all()
    if not events:
        db.commit()
        return

    listing_ids = {ev.listing_id for ev in events if ev.listing_id is not None}
    listings_by_id: dict[int, DistributorListing] = {}
    if listing_ids:
        for lst in db.scalars(select(DistributorListing).where(DistributorListing.id.in_(listing_ids))).all():
            listings_by_id[lst.id] = lst

    feats: dict[tuple[str, str], UserPreferenceFeature] = {}
    affs: dict[int, UserProductAffinity] = {}
    for ev in events:
        lst = listings_by_id.get(ev.listing_id) if ev.listing_id is not None else None
        _apply_event_to_state(db, event=ev, listing=lst, existing_feats=feats, existing_affs=affs)

    db.commit()


@dataclass
class LoadedPreferenceModel:
    profile_key: str
    total_events: int
    effective_interactions: float
    confidence: float
    feature_weights: dict[tuple[str, str], float]
    family_max: dict[str, float]
    product_affinity: dict[int, UserProductAffinity]
    now: datetime


def load_preference_model(
    db: Session,
    *,
    profile_key: str = "default",
    now_utc: datetime | None = None,
) -> LoadedPreferenceModel:
    """Load current decayed user weights into memory for fast O(N) batch scoring."""
    now = now_utc or datetime.now(timezone.utc)
    feat_rows = db.scalars(
        select(UserPreferenceFeature).where(UserPreferenceFeature.profile_key == profile_key)
    ).all()
    aff_rows = db.scalars(
        select(UserProductAffinity).where(UserProductAffinity.profile_key == profile_key)
    ).all()
    total_events = (
        db.scalar(
            select(func.count(UserInteractionEvent.id)).where(
                UserInteractionEvent.profile_key == profile_key
            )
        )
        or 0
    )

    feature_weights: dict[tuple[str, str], float] = {}
    family_max: dict[str, float] = {}
    cat_sum = 0.0

    for row in feat_rows:
        live_decayed = row.decayed_weight * decay_multiplier(row.last_interacted_at, now)
        if live_decayed < 0.05:
            continue
        feature_weights[(row.feature_type, row.feature_value)] = live_decayed
        prev_max = family_max.get(row.feature_type, 0.0)
        if live_decayed > prev_max:
            family_max[row.feature_type] = live_decayed
        if row.feature_type == "category":
            cat_sum += live_decayed

    # Confidence grows smoothly with active usage: ~35% after 5 weighted pts, ~85% after 22 pts
    effective_interactions = max(cat_sum, sum(family_max.values()) * 0.45)
    confidence = 1.0 - math.exp(-effective_interactions / 12.0) if effective_interactions > 0 else 0.0

    product_map = {row.listing_id: row for row in aff_rows}
    return LoadedPreferenceModel(
        profile_key=profile_key,
        total_events=total_events,
        effective_interactions=round(effective_interactions, 2),
        confidence=round(min(1.0, max(0.0, confidence)), 3),
        feature_weights=feature_weights,
        family_max=family_max,
        product_affinity=product_map,
        now=now,
    )


def score_listing_for_user(
    listing: DistributorListing,
    model: LoadedPreferenceModel,
) -> dict[str, Any]:
    """Compute explainable personalized affinity (0-100) and blended recommended_score (0-100)."""
    if model.confidence <= 0.0 or not model.feature_weights:
        return {
            "preference_score": 0,
            "recommended_score": listing.latest_deal_score,
            "confidence": 0.0,
            "reasons": [],
            "user_views": 0,
        }

    # Aggregate best-matching decayed score per attribute family (with log1p saturation)
    best_by_family: dict[str, tuple[float, str]] = {}
    for ftype, fval, rel in extract_listing_features(listing):
        fmax = model.family_max.get(ftype, 0.0)
        w = model.feature_weights.get((ftype, fval), 0.0)
        if fmax <= 0 or w <= 0:
            continue
        # Sub-linear normalization avoids single popular item monopolizing the profile
        norm = math.log1p(w) / math.log1p(fmax)
        scaled = FAMILY_MAX_PTS.get(ftype, 0.0) * norm * rel
        prev_val, _ = best_by_family.get(ftype, (0.0, ""))
        if scaled > prev_val:
            best_by_family[ftype] = (scaled, fval)

    raw_pref = sum(val for val, _ in best_by_family.values())

    # Direct product interaction signal boosts recently verified/inspected items cleanly
    aff_row = model.product_affinity.get(listing.id)
    user_views = aff_row.view_count if aff_row else 0
    if aff_row:
        live_item_w = aff_row.decayed_interest * decay_multiplier(aff_row.last_interacted_at, model.now)
        raw_pref += min(14.0, 5.5 * math.log1p(live_item_w))

    pref_score = int(round(max(0.0, min(100.0, raw_pref * (0.45 + 0.55 * model.confidence)))))

    # Blend objective deal_score with personal preference up to 48% once profile confidence matures
    alpha = 0.48 * model.confidence
    recommended_score = int(round((1.0 - alpha) * listing.latest_deal_score + alpha * pref_score))

    reasons: list[str] = []
    if "category" in best_by_family and best_by_family["category"][0] >= 8.0:
        reasons.append(f"Categoría afín: {best_by_family['category'][1]}")
    if "brand" in best_by_family and best_by_family["brand"][0] >= 5.0:
        reasons.append(f"Marca: {best_by_family['brand'][1]}")
    if "keyword" in best_by_family and best_by_family["keyword"][0] >= 4.0:
        reasons.append(f"Spec: {best_by_family['keyword'][1]}")
    if user_views > 0:
        reasons.append(f"Consultado {user_views}x")
    elif "hub" in best_by_family and best_by_family["hub"][0] >= 2.5:
        reasons.append(f"Hub: {best_by_family['hub'][1]}")

    return {
        "preference_score": pref_score,
        "recommended_score": recommended_score,
        "confidence": model.confidence,
        "reasons": reasons[:3],
        "user_views": user_views,
    }


def get_user_profile_summary(
    db: Session,
    *,
    profile_key: str = "default",
) -> dict[str, Any]:
    """Return transparent summary of learned preferences for UI widget and AI Copilot."""
    model = load_preference_model(db, profile_key=profile_key)

    def top_features(ftype: str, limit: int = 5) -> list[dict[str, Any]]:
        pairs = [
            (val, w)
            for (ft, val), w in model.feature_weights.items()
            if ft == ftype
        ]
        pairs.sort(key=lambda x: x[1], reverse=True)
        fmax = pairs[0][1] if pairs else 1.0
        return [
            {
                "name": val,
                "weight": round(w, 2),
                "share_pct": round((w / fmax) * 100),
            }
            for val, w in pairs[:limit]
        ]

    top_aff = db.execute(
        select(UserProductAffinity, DistributorListing)
        .join(DistributorListing, DistributorListing.id == UserProductAffinity.listing_id)
        .where(UserProductAffinity.profile_key == profile_key)
        .order_by(desc(UserProductAffinity.decayed_interest))
        .limit(6)
    ).all()

    recent = db.execute(
        select(UserInteractionEvent, DistributorListing.title, DistributorListing.dist_sku)
        .outerjoin(DistributorListing, DistributorListing.id == UserInteractionEvent.listing_id)
        .where(UserInteractionEvent.profile_key == profile_key)
        .order_by(desc(UserInteractionEvent.created_at), desc(UserInteractionEvent.id))
        .limit(12)
    ).all()

    search_events = db.scalars(
        select(UserInteractionEvent)
        .where(
            UserInteractionEvent.profile_key == profile_key,
            UserInteractionEvent.event_type == "search_filter",
        )
        .order_by(desc(UserInteractionEvent.created_at), desc(UserInteractionEvent.id))
        .limit(80)
    ).all()

    grouped_searches: dict[str, dict[str, Any]] = {}
    for ev in search_events:
        meta = ev.metadata_json or {}
        q_raw = str(meta.get("query") or "").strip()
        if not q_raw:
            continue
        norm_q = q_raw.lower()
        existing_q = grouped_searches.get(norm_q)
        if existing_q is None:
            grouped_searches[norm_q] = {
                "query": q_raw,
                "hub": meta.get("hub"),
                "count": 1,
                "latest_event_id": ev.id,
                "last_searched_at": ev.created_at.isoformat(),
            }
        else:
            existing_q["count"] += 1

    hubs = top_features("hub", 2)
    return {
        "profile_key": profile_key,
        "total_events": model.total_events,
        "effective_interactions": model.effective_interactions,
        "confidence_pct": round(model.confidence * 100),
        "preferred_hub": hubs[0]["name"] if hubs else None,
        "top_categories": top_features("category", 5),
        "top_brands": top_features("brand", 5),
        "top_keywords": top_features("keyword", 6),
        "top_price_bands": top_features("price_band", 3),
        "recent_searches": list(grouped_searches.values())[:15],
        "top_watched_products": [
            {
                "listing_id": listing.id,
                "dist_sku": listing.dist_sku,
                "title": listing.title,
                "effective_price": listing.latest_effective_price,
                "deal_score": listing.latest_deal_score,
                "view_count": aff.view_count,
                "live_verify_count": aff.live_verify_count,
                "external_click_count": aff.external_click_count,
                "total_dwell_seconds": aff.total_dwell_seconds,
                "decayed_interest": round(aff.decayed_interest, 2),
            }
            for aff, listing in top_aff
        ],
        "recent_events": [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "surface": ev.surface,
                "dwell_seconds": ev.dwell_seconds,
                "weight": ev.weight,
                "listing_id": ev.listing_id,
                "dist_sku": sku,
                "title": title,
                "query_text": (ev.metadata_json or {}).get("query"),
                "created_at": ev.created_at.isoformat(),
            }
            for ev, title, sku in recent
        ],
    }


def delete_user_event(
    db: Session,
    *,
    event_id: int,
    profile_key: str = "default",
) -> dict[str, Any]:
    """Delete a single interaction event and deterministically rebuild preferences."""
    res = db.execute(
        delete(UserInteractionEvent).where(
            UserInteractionEvent.id == event_id,
            UserInteractionEvent.profile_key == profile_key,
        )
    )
    deleted = int(res.rowcount or 0)
    if deleted > 0:
        rebuild_profile_aggregates(db, profile_key=profile_key)
    else:
        db.commit()
    return {"ok": True, "deleted": deleted}


def delete_search_history(
    db: Session,
    *,
    query: str | None = None,
    profile_key: str = "default",
) -> dict[str, Any]:
    """Delete recorded search_filter events (single query or all) and recompute preferences."""
    events = db.scalars(
        select(UserInteractionEvent).where(
            UserInteractionEvent.profile_key == profile_key,
            UserInteractionEvent.event_type == "search_filter",
        )
    ).all()

    target_norm = query.strip().lower() if query and query.strip() else None
    delete_ids: list[int] = []
    for ev in events:
        ev_q = str((ev.metadata_json or {}).get("query") or "").strip().lower()
        if target_norm is None:
            delete_ids.append(ev.id)
        elif ev_q == target_norm:
            delete_ids.append(ev.id)

    if delete_ids:
        db.execute(delete(UserInteractionEvent).where(UserInteractionEvent.id.in_(delete_ids)))
        rebuild_profile_aggregates(db, profile_key=profile_key)
    return {"ok": True, "deleted": len(delete_ids)}


def delete_watched_product(
    db: Session,
    *,
    listing_id: int,
    profile_key: str = "default",
) -> dict[str, Any]:
    """Forget all interactions tied to one listing and recompute preferences."""
    res = db.execute(
        delete(UserInteractionEvent).where(
            UserInteractionEvent.profile_key == profile_key,
            UserInteractionEvent.listing_id == listing_id,
        )
    )
    deleted = int(res.rowcount or 0)
    if deleted > 0:
        rebuild_profile_aggregates(db, profile_key=profile_key)
    return {"ok": True, "deleted": deleted}


def delete_preference_feature(
    db: Session,
    *,
    feature_type: str,
    feature_value: str,
    profile_key: str = "default",
) -> dict[str, Any]:
    """Remove a specific learned preference attribute row (brand/keyword/category/hub)."""
    res = db.execute(
        delete(UserPreferenceFeature).where(
            UserPreferenceFeature.profile_key == profile_key,
            UserPreferenceFeature.feature_type == feature_type,
            UserPreferenceFeature.feature_value == feature_value,
        )
    )
    db.commit()
    return {"ok": True, "deleted": int(res.rowcount or 0)}


def reset_user_profile(db: Session, *, profile_key: str = "default") -> dict[str, bool]:
    """Clear learned preference history for the given profile key."""
    db.execute(delete(UserInteractionEvent).where(UserInteractionEvent.profile_key == profile_key))
    db.execute(delete(UserPreferenceFeature).where(UserPreferenceFeature.profile_key == profile_key))
    db.execute(delete(UserProductAffinity).where(UserProductAffinity.profile_key == profile_key))
    db.commit()
    return {"ok": True}
