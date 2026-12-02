"""Reusable time-series & cross-day catalog comparison queries over PriceSnapshot."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.orm import Session

from app.connectors.deltron import PERU_TZ, _as_utc
from app.db.models import Distributor, DistributorListing, PriceSnapshot, SyncRun
from app.intelligence.categories import is_high_priority_hardware

ChangeType = Literal[
    "all",
    "price_drops",
    "price_increases",
    "new_promos",
    "ended_promos",
    "stock_changes",
]
HubFilter = Literal["all", "arequipa", "lima", "arequipa_lima"]

_INACTIVE_PROMO_TYPES = {None, "", "NO_PROMO", "UNKNOWN"}
_PRICE_EPSILON = 0.01


@dataclass(frozen=True)
class SnapshotPoint:
    """Lightweight projection of one PriceSnapshot row for cross-date diffing."""

    listing_id: int
    captured_at: datetime
    effective_price: float | None
    price_regular: float | None
    price_promo: float | None
    promo_type: str | None
    promo_min_qty: int
    stock_total: int
    stock_arequipa: int
    stock_lima: int
    deal_score: int


def lima_now(now_utc: datetime | None = None) -> datetime:
    """Return the current timestamp (or given UTC datetime) localized to America/Lima."""
    base = _as_utc(now_utc) or datetime.now(timezone.utc)
    return base.astimezone(PERU_TZ)


def format_lima_iso(dt: datetime | None) -> str | None:
    """Format a UTC or naive datetime as ISO-8601 in America/Lima (-05:00)."""
    utc_dt = _as_utc(dt)
    return utc_dt.astimezone(PERU_TZ).isoformat() if utc_dt else None


def format_lima_short(dt: datetime | None) -> str | None:
    """Format a UTC or naive datetime as YYYY-MM-DD HH:MM (Lima)."""
    utc_dt = _as_utc(dt)
    return utc_dt.astimezone(PERU_TZ).strftime("%Y-%m-%d %H:%M") if utc_dt else None


def lima_date(dt: datetime | None) -> date | None:
    """Convert a datetime to its calendar date in America/Lima."""
    utc_dt = _as_utc(dt)
    return utc_dt.astimezone(PERU_TZ).date() if utc_dt else None


def parse_lima_date(raw: str | None) -> date | None:
    """Parse strict YYYY-MM-DD date string or raise ValueError."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    return date.fromisoformat(cleaned)


def _lima_day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    start_lima = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=PERU_TZ)
    start_utc = start_lima.astimezone(timezone.utc)
    return start_utc, start_utc + timedelta(days=1)


def _is_active_promo(promo_type: str | None) -> bool:
    return promo_type not in _INACTIVE_PROMO_TYPES


def _pct_delta(old_val: float | None, new_val: float | None) -> float | None:
    if old_val is None or new_val is None or old_val <= 0:
        return None
    return round(((new_val - old_val) / old_val) * 100.0, 2)


def _price_delta(old_val: float | None, new_val: float | None) -> float | None:
    if old_val is None or new_val is None:
        return None
    return round(new_val - old_val, 2)


def _list_recent_capture_dates_lima(db: Session, limit: int = 7) -> list[str]:
    """Return recent calendar dates (YYYY-MM-DD, Lima) with stored snapshots."""
    dates: list[str] = []
    seen: set[str] = set()

    run_times = db.scalars(
        select(SyncRun.started_at)
        .where(SyncRun.status == "completed")
        .order_by(desc(SyncRun.started_at))
        .limit(40)
    ).all()
    for ts in run_times:
        d = lima_date(ts)
        if d:
            key = d.isoformat()
            if key not in seen:
                seen.add(key)
                dates.append(key)
                if len(dates) >= limit:
                    return dates

    snap_times = db.scalars(
        select(PriceSnapshot.captured_at)
        .order_by(desc(PriceSnapshot.captured_at))
        .limit(60)
    ).all()
    for ts in snap_times:
        d = lima_date(ts)
        if d:
            key = d.isoformat()
            if key not in seen:
                seen.add(key)
                dates.append(key)
                if len(dates) >= limit:
                    break
    return dates


def build_listing_history_context(
    db: Session,
    listing: DistributorListing,
    *,
    recent_limit: int = 14,
    stats_limit: int = 90,
    now_utc: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Build dated snapshot history, day-over-day comparison, and stock/price summaries for one SKU."""
    fetch_limit = max(recent_limit, stats_limit)
    # Order DESC before slicing so long-running SKUs never truncate recent captures.
    desc_snaps = db.scalars(
        select(PriceSnapshot)
        .where(PriceSnapshot.listing_id == listing.id)
        .order_by(desc(PriceSnapshot.captured_at), desc(PriceSnapshot.id))
        .limit(fetch_limit)
    ).all()
    snaps = list(reversed(desc_snaps))

    eff_prices = [s.effective_price for s in snaps if s.effective_price is not None]
    stock_totals = [s.stock_total for s in snaps]

    today_lima = lima_now(now_utc).date()
    yesterday_lima = today_lima - timedelta(days=1)

    latest_today = next((s for s in reversed(snaps) if lima_date(s.captured_at) == today_lima), None)
    latest_yesterday = next(
        (s for s in reversed(snaps) if lima_date(s.captured_at) == yesterday_lima), None
    )

    latest_vs_previous: dict[str, Any] | None = None
    if len(snaps) >= 2:
        prev, curr = snaps[-2], snaps[-1]
        latest_vs_previous = {
            "prev_captured_at_lima": format_lima_short(prev.captured_at),
            "curr_captured_at_lima": format_lima_short(curr.captured_at),
            "prev_effective_price": prev.effective_price,
            "curr_effective_price": curr.effective_price,
            "price_delta_usd": _price_delta(prev.effective_price, curr.effective_price),
            "price_delta_pct": _pct_delta(prev.effective_price, curr.effective_price),
            "prev_promo_type": prev.promo_type,
            "curr_promo_type": curr.promo_type,
            "stock_delta_total": curr.stock_total - prev.stock_total,
            "stock_delta_aqp": curr.stock_arequipa - prev.stock_arequipa,
            "stock_delta_lima": curr.stock_lima - prev.stock_lima,
        }

    today_vs_yesterday = {
        "today_date": today_lima.isoformat(),
        "yesterday_date": yesterday_lima.isoformat(),
        "has_today": latest_today is not None,
        "has_yesterday": latest_yesterday is not None,
        "today_captured_at_lima": format_lima_short(latest_today.captured_at) if latest_today else None,
        "yesterday_captured_at_lima": (
            format_lima_short(latest_yesterday.captured_at) if latest_yesterday else None
        ),
        "today_price": latest_today.effective_price if latest_today else None,
        "yesterday_price": latest_yesterday.effective_price if latest_yesterday else None,
        "price_delta_usd": (
            _price_delta(latest_yesterday.effective_price, latest_today.effective_price)
            if (latest_today and latest_yesterday)
            else None
        ),
        "price_delta_pct": (
            _pct_delta(latest_yesterday.effective_price, latest_today.effective_price)
            if (latest_today and latest_yesterday)
            else None
        ),
        "today_promo_type": latest_today.promo_type if latest_today else None,
        "yesterday_promo_type": latest_yesterday.promo_type if latest_yesterday else None,
        "stock_delta_total": (
            (latest_today.stock_total - latest_yesterday.stock_total)
            if (latest_today and latest_yesterday)
            else None
        ),
        "stock_delta_aqp": (
            (latest_today.stock_arequipa - latest_yesterday.stock_arequipa)
            if (latest_today and latest_yesterday)
            else None
        ),
    }

    history_summary = {
        "points_count": len(snaps),
        "first_captured_at_lima": format_lima_short(snaps[0].captured_at) if snaps else None,
        "last_captured_at_lima": format_lima_short(snaps[-1].captured_at) if snaps else None,
        "min_effective_price": min(eff_prices) if eff_prices else listing.latest_effective_price,
        "max_effective_price": max(eff_prices) if eff_prices else listing.latest_effective_price,
        "avg_effective_price": (
            round(sum(eff_prices) / len(eff_prices), 2)
            if eff_prices
            else listing.latest_effective_price
        ),
        "latest_vs_previous": latest_vs_previous,
        "today_vs_yesterday": today_vs_yesterday,
    }

    stock_summary = {
        "points_count": len(snaps),
        "current_total": listing.latest_stock_total,
        "current_arequipa": listing.latest_stock_arequipa,
        "current_lima": listing.latest_stock_lima,
        "min_total": min(stock_totals) if stock_totals else listing.latest_stock_total,
        "max_total": max(stock_totals) if stock_totals else listing.latest_stock_total,
        "delta_total_vs_prev": (snaps[-1].stock_total - snaps[-2].stock_total) if len(snaps) >= 2 else None,
        "delta_aqp_vs_prev": (
            (snaps[-1].stock_arequipa - snaps[-2].stock_arequipa) if len(snaps) >= 2 else None
        ),
        "delta_lima_vs_prev": (snaps[-1].stock_lima - snaps[-2].stock_lima) if len(snaps) >= 2 else None,
    }

    recent_snapshots = [
        {
            "captured_at": format_lima_iso(s.captured_at),
            "captured_at_lima": format_lima_short(s.captured_at),
            "effective_price": s.effective_price,
            "price_regular": s.price_regular,
            "price_promo": s.price_promo,
            "promo_type": s.promo_type,
            "promo_min_qty": s.promo_min_qty,
            "stock_arequipa": s.stock_arequipa,
            "stock_lima": s.stock_lima,
            "stock_total": s.stock_total,
            "deal_score": s.deal_score,
        }
        for s in reversed(snaps[-recent_limit:])
    ]
    return history_summary, stock_summary, recent_snapshots


def _listing_matches_filters(
    listing: DistributorListing,
    *,
    hub: HubFilter,
    priority_only: bool,
    query: str,
) -> bool:
    if hub == "arequipa" and listing.latest_stock_arequipa <= 0:
        return False
    if hub == "lima" and listing.latest_stock_lima <= 0:
        return False
    if hub == "arequipa_lima" and (listing.latest_stock_arequipa + listing.latest_stock_lima) <= 0:
        return False
    if priority_only and not is_high_priority_hardware(listing.category_name, listing.title):
        return False
    q = query.strip().lower()
    if q:
        haystack = " ".join(
            part
            for part in (
                listing.title,
                listing.dist_sku,
                listing.part_number,
                listing.brand_raw,
                listing.category_name,
            )
            if part
        ).lower()
        for token in [t for t in q.split() if len(t) >= 2][:4]:
            if token not in haystack:
                return False
    return True


def _load_window_latest_points(
    db: Session,
    *,
    base_start: datetime,
    base_end: datetime,
    tgt_start: datetime,
    tgt_end: datetime,
) -> tuple[dict[int, SnapshotPoint], dict[int, SnapshotPoint]]:
    rows = db.execute(
        select(
            PriceSnapshot.listing_id,
            PriceSnapshot.captured_at,
            PriceSnapshot.effective_price,
            PriceSnapshot.price_regular,
            PriceSnapshot.price_promo,
            PriceSnapshot.promo_type,
            PriceSnapshot.promo_min_qty,
            PriceSnapshot.stock_total,
            PriceSnapshot.stock_arequipa,
            PriceSnapshot.stock_lima,
            PriceSnapshot.deal_score,
        ).where(
            or_(
                and_(PriceSnapshot.captured_at >= base_start, PriceSnapshot.captured_at < base_end),
                and_(PriceSnapshot.captured_at >= tgt_start, PriceSnapshot.captured_at < tgt_end),
            )
        )
    ).all()

    base_latest: dict[int, SnapshotPoint] = {}
    tgt_latest: dict[int, SnapshotPoint] = {}
    for row in rows:
        cap_utc = _as_utc(row[1])
        if cap_utc is None:
            continue
        point = SnapshotPoint(
            listing_id=row[0],
            captured_at=cap_utc,
            effective_price=row[2],
            price_regular=row[3],
            price_promo=row[4],
            promo_type=row[5],
            promo_min_qty=row[6],
            stock_total=row[7],
            stock_arequipa=row[8],
            stock_lima=row[9],
            deal_score=row[10],
        )
        if tgt_start <= cap_utc < tgt_end:
            prev = tgt_latest.get(point.listing_id)
            if prev is None or point.captured_at >= prev.captured_at:
                tgt_latest[point.listing_id] = point
        elif base_start <= cap_utc < base_end:
            prev = base_latest.get(point.listing_id)
            if prev is None or point.captured_at >= prev.captured_at:
                base_latest[point.listing_id] = point
    return base_latest, tgt_latest


def _classify_pair(base: SnapshotPoint, tgt: SnapshotPoint) -> dict[str, Any] | None:
    p_delta = _price_delta(base.effective_price, tgt.effective_price)
    p_pct = _pct_delta(base.effective_price, tgt.effective_price)
    price_dropped = p_delta is not None and p_delta <= -_PRICE_EPSILON
    price_increased = p_delta is not None and p_delta >= _PRICE_EPSILON

    was_promo = _is_active_promo(base.promo_type)
    is_promo = _is_active_promo(tgt.promo_type)
    new_promo = (not was_promo and is_promo) or (
        is_promo and base.promo_min_qty > 1 and tgt.promo_min_qty == 1
    )
    ended_promo = was_promo and not is_promo

    s_delta_total = tgt.stock_total - base.stock_total
    s_delta_aqp = tgt.stock_arequipa - base.stock_arequipa
    s_delta_lima = tgt.stock_lima - base.stock_lima
    stock_changed = (s_delta_total != 0) or (s_delta_aqp != 0) or (s_delta_lima != 0)
    aqp_restocked = base.stock_arequipa == 0 and tgt.stock_arequipa > 0

    if not (price_dropped or price_increased or new_promo or ended_promo or stock_changed):
        return None

    return {
        "price_dropped": price_dropped,
        "price_increased": price_increased,
        "price_delta_usd": p_delta,
        "price_delta_pct": p_pct,
        "new_promo": new_promo,
        "ended_promo": ended_promo,
        "stock_changed": stock_changed,
        "aqp_restocked": aqp_restocked,
        "stock_delta_total": s_delta_total,
        "stock_delta_aqp": s_delta_aqp,
        "stock_delta_lima": s_delta_lima,
        "score_delta": tgt.deal_score - base.deal_score,
        "baseline": {
            "captured_at_lima": format_lima_short(base.captured_at),
            "effective_price": base.effective_price,
            "promo_type": base.promo_type,
            "promo_min_qty": base.promo_min_qty,
            "stock_arequipa": base.stock_arequipa,
            "stock_lima": base.stock_lima,
            "stock_total": base.stock_total,
            "deal_score": base.deal_score,
        },
        "target": {
            "captured_at_lima": format_lima_short(tgt.captured_at),
            "effective_price": tgt.effective_price,
            "promo_type": tgt.promo_type,
            "promo_min_qty": tgt.promo_min_qty,
            "stock_arequipa": tgt.stock_arequipa,
            "stock_lima": tgt.stock_lima,
            "stock_total": tgt.stock_total,
            "deal_score": tgt.deal_score,
        },
    }


def _matches_change_type(diff: dict[str, Any], change_type: ChangeType) -> bool:
    if change_type == "price_drops":
        return diff["price_dropped"]
    if change_type == "price_increases":
        return diff["price_increased"]
    if change_type == "new_promos":
        return diff["new_promo"]
    if change_type == "ended_promos":
        return diff["ended_promo"]
    if change_type == "stock_changes":
        return diff["stock_changed"]
    return True


def _change_rank_key(diff: dict[str, Any], listing: DistributorListing, change_type: ChangeType) -> tuple:
    if change_type == "price_drops":
        return (1, abs(diff["price_delta_pct"] or 0.0), listing.latest_deal_score)
    if change_type == "price_increases":
        return (1, abs(diff["price_delta_pct"] or 0.0), listing.latest_stock_total)
    if change_type == "new_promos":
        return (1 if listing.latest_stock_arequipa > 0 else 0, listing.latest_deal_score, abs(diff["price_delta_pct"] or 0.0))
    if change_type == "stock_changes":
        return (1 if diff["aqp_restocked"] else 0, abs(diff["stock_delta_aqp"]), abs(diff["stock_delta_total"]))
    # "all": prioritize drops & new promos first, then Arequipa restocks, then major stock moves
    priority_bucket = 0
    if diff["price_dropped"] or diff["new_promo"]:
        priority_bucket = 3
    elif diff["aqp_restocked"] or diff["stock_delta_aqp"] != 0:
        priority_bucket = 2
    elif diff["price_increased"] or diff["ended_promo"]:
        priority_bucket = 1
    return (priority_bucket, abs(diff["price_delta_pct"] or 0.0), listing.latest_deal_score, abs(diff["stock_delta_total"]))


def compare_catalog_snapshots(
    db: Session,
    *,
    target_date: str | None = None,
    baseline_date: str | None = None,
    days_back: int = 1,
    change_type: ChangeType = "all",
    hub: HubFilter = "all",
    priority_only: bool = False,
    query: str = "",
    limit: int = 8,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Compare the latest snapshot on target_date (default: today Lima) against baseline_date (default: yesterday Lima)."""
    try:
        tgt_day = parse_lima_date(target_date) or lima_now(now_utc).date()
        base_day = parse_lima_date(baseline_date) or (tgt_day - timedelta(days=days_back))
    except ValueError:
        return {
            "ok": False,
            "error": "Formato de fecha inválido. Usa YYYY-MM-DD (ej. 2026-12-01).",
            "selected_changes": [],
            "matched_listings": [],
        }

    if base_day >= tgt_day:
        return {
            "ok": False,
            "error": (
                f"La fecha base ({base_day.isoformat()}) debe ser anterior a la fecha objetivo ({tgt_day.isoformat()})."
            ),
            "selected_changes": [],
            "matched_listings": [],
        }

    base_start, base_end = _lima_day_bounds_utc(base_day)
    tgt_start, tgt_end = _lima_day_bounds_utc(tgt_day)
    base_latest, tgt_latest = _load_window_latest_points(
        db,
        base_start=base_start,
        base_end=base_end,
        tgt_start=tgt_start,
        tgt_end=tgt_end,
    )
    available_dates = _list_recent_capture_dates_lima(db)

    base_max_ts = max((p.captured_at for p in base_latest.values()), default=None)
    tgt_max_ts = max((p.captured_at for p in tgt_latest.values()), default=None)

    common_ids = set(base_latest.keys()) & set(tgt_latest.keys())
    new_ids = set(tgt_latest.keys()) - set(base_latest.keys())
    raw_diffs: dict[int, dict[str, Any]] = {}
    for lid in common_ids:
        diff = _classify_pair(base_latest[lid], tgt_latest[lid])
        if diff is not None:
            raw_diffs[lid] = diff

    candidate_ids = list(set(raw_diffs.keys()) | new_ids)
    listings_by_id: dict[int, tuple[DistributorListing, str]] = {}
    if candidate_ids:
        rows = db.execute(
            select(DistributorListing, Distributor.code)
            .join(Distributor, Distributor.id == DistributorListing.distributor_id)
            .where(DistributorListing.id.in_(candidate_ids))
        ).all()
        for listing, dcode in rows:
            if _listing_matches_filters(
                listing,
                hub=hub,
                priority_only=priority_only,
                query=query,
            ):
                listings_by_id[listing.id] = (listing, dcode)

    filtered_diffs = [
        (lid, listings_by_id[lid][0], listings_by_id[lid][1], raw_diffs[lid])
        for lid in raw_diffs
        if lid in listings_by_id
    ]
    new_listings_filtered = [
        (lid, listings_by_id[lid][0], listings_by_id[lid][1], tgt_latest[lid])
        for lid in new_ids
        if lid in listings_by_id
    ]

    summary = {
        "compared_skus": len(common_ids),
        "changed_skus": len(filtered_diffs),
        "price_drops_count": sum(1 for _, _, _, d in filtered_diffs if d["price_dropped"]),
        "price_increases_count": sum(1 for _, _, _, d in filtered_diffs if d["price_increased"]),
        "new_promos_count": sum(1 for _, _, _, d in filtered_diffs if d["new_promo"]),
        "ended_promos_count": sum(1 for _, _, _, d in filtered_diffs if d["ended_promo"]),
        "stock_changed_count": sum(1 for _, _, _, d in filtered_diffs if d["stock_changed"]),
        "arequipa_stock_changed_count": sum(
            1 for _, _, _, d in filtered_diffs if d["stock_delta_aqp"] != 0
        ),
        "arequipa_restocked_count": sum(1 for _, _, _, d in filtered_diffs if d["aqp_restocked"]),
        "new_skus_count": len(new_listings_filtered),
    }

    typed = [
        item for item in filtered_diffs if _matches_change_type(item[3], change_type)
    ]
    typed.sort(key=lambda item: _change_rank_key(item[3], item[1], change_type), reverse=True)
    top_changed = typed[:limit]

    selected_changes = [
        {
            "listing_id": listing.id,
            "distributor": dcode,
            "dist_sku": listing.dist_sku,
            "part_number": listing.part_number,
            "title": listing.title,
            "category_name": listing.category_name,
            "promo_text": listing.latest_promo_text,
            **diff,
        }
        for _, listing, dcode, diff in top_changed
    ]

    new_skus_sample = [
        {
            "listing_id": listing.id,
            "distributor": dcode,
            "dist_sku": listing.dist_sku,
            "title": listing.title,
            "effective_price": point.effective_price,
            "promo_type": point.promo_type,
            "stock_arequipa": point.stock_arequipa,
            "stock_lima": point.stock_lima,
            "stock_total": point.stock_total,
            "captured_at_lima": format_lima_short(point.captured_at),
        }
        for _, listing, dcode, point in sorted(
            new_listings_filtered,
            key=lambda x: (x[1].latest_deal_score, x[1].latest_stock_total),
            reverse=True,
        )[: min(4, limit)]
    ]

    return {
        "ok": True,
        "target_date_lima": tgt_day.isoformat(),
        "baseline_date_lima": base_day.isoformat(),
        "target_skus_captured": len(tgt_latest),
        "baseline_skus_captured": len(base_latest),
        "target_latest_capture_at_lima": format_lima_short(tgt_max_ts),
        "baseline_latest_capture_at_lima": format_lima_short(base_max_ts),
        "available_dates_lima": available_dates,
        "filters_applied": {
            "change_type": change_type,
            "hub": hub,
            "priority_only": priority_only,
            "query": query,
        },
        "summary": summary,
        "selected_changes": selected_changes,
        "new_skus_sample": new_skus_sample,
        "matched_listings": [(listing, dcode) for _, listing, dcode, _ in top_changed],
    }
