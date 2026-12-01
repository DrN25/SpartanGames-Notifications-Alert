"""Endpoints for implicit user preference tracking, inspection, and reset."""

from typing import Any, Literal
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.intelligence.preferences import (
    delete_preference_feature,
    delete_search_history,
    delete_user_event,
    delete_watched_product,
    get_user_profile_summary,
    load_preference_model,
    record_user_interaction,
    reset_user_profile,
)

router = APIRouter(prefix="/api/preferences", tags=["preferences"])

EventType = Literal[
    "view_detail",
    "tab_switch",
    "dwell_detail",
    "image_fetch",
    "chat_pin",
    "chat_ask",
    "live_verify",
    "external_click",
    "search_filter",
]


class TrackInteractionRequest(BaseModel):
    event_type: EventType
    listing_id: int | None = Field(default=None, ge=1)
    dwell_seconds: float = Field(default=0.0, ge=0.0, le=3600.0)
    surface: str = Field(default="opportunities", max_length=32)
    metadata: dict[str, Any] | None = None
    profile_key: str = Field(default="default", max_length=64)


@router.post("/track")
def track_interaction(
    payload: TrackInteractionRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Record one implicit interaction and update decayed feature preferences."""
    event = record_user_interaction(
        db,
        event_type=payload.event_type,
        listing_id=payload.listing_id,
        dwell_seconds=payload.dwell_seconds,
        surface=payload.surface,
        metadata=payload.metadata,
        profile_key=payload.profile_key,
    )
    model = load_preference_model(db, profile_key=payload.profile_key)
    return {
        "ok": True,
        "event_id": event.id,
        "weight": event.weight,
        "total_events": model.total_events,
        "confidence_pct": round(model.confidence * 100),
    }


@router.get("/profile")
def read_preference_profile(
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Return learned user preferences (categories, brands, specs, hubs, watched SKUs)."""
    return get_user_profile_summary(db, profile_key=profile_key)


@router.delete("/profile")
def clear_preference_profile(
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Reset learned preferences and interaction history."""
    return reset_user_profile(db, profile_key=profile_key)


@router.delete("/searches")
def clear_search_history(
    query: str | None = Query(default=None, max_length=200),
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Delete one searched term or all search_filter history and recompute preferences."""
    return delete_search_history(db, query=query, profile_key=profile_key)


@router.delete("/events/{event_id}")
def remove_interaction_event(
    event_id: int,
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Delete one recorded interaction trace and recompute preferences."""
    return delete_user_event(db, event_id=event_id, profile_key=profile_key)


@router.delete("/products/{listing_id}")
def remove_watched_product(
    listing_id: int,
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Remove all interactions for a specific product and recompute preferences."""
    return delete_watched_product(db, listing_id=listing_id, profile_key=profile_key)


@router.delete("/features")
def remove_preference_feature(
    feature_type: Literal["category", "subcategory", "brand", "keyword", "price_band", "hub"],
    feature_value: str = Query(..., min_length=1, max_length=160),
    profile_key: str = Query(default="default", max_length=64),
    db: Session = Depends(get_db),
) -> dict:
    """Remove a single learned attribute tag without clearing unrelated history."""
    return delete_preference_feature(
        db,
        feature_type=feature_type,
        feature_value=feature_value,
        profile_key=profile_key,
    )
