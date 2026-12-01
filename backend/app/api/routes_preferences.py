"""Endpoints for implicit user preference tracking, inspection, and reset."""

from typing import Any, Literal
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.intelligence.preferences import (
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
