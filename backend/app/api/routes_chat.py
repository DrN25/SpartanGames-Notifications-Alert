"""FastAPI routes for conversational OpenRouter procurement assistant."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.db.models import ChatMessage, ChatSession
from app.db.session import get_db
from app.services.chat_service import derive_contextual_actions, process_chat_turn
from app.services.chat_tools import get_tool_labels

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    message: str = Field(..., min_length=1, max_length=2000)
    context_listing_id: int | None = Field(default=None, ge=1)
    context_sku: str | None = Field(default=None, max_length=80)


@router.post("")
async def send_chat_message(payload: ChatRequest, db: Session = Depends(get_db)) -> dict:
    """Process a chat turn via OpenRouter (with tool calling) or deterministic DB fallback."""
    return await process_chat_turn(
        db,
        session_id=payload.session_id,
        message=payload.message,
        context_listing_id=payload.context_listing_id,
        context_sku=payload.context_sku,
    )


@router.get("/sessions/{session_id}")
def get_chat_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    """Retrieve stored messages for an existing conversation thread."""
    session = db.get(ChatSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión de chat no encontrada")

    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(asc(ChatMessage.id))
    ).all()

    return {
        "session_id": session.id,
        "title": session.title,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "mode": m.mode,
                "model": m.model_used,
                "used_tools": m.used_tools_json or [],
                "tool_labels": get_tool_labels(m.used_tools_json or []),
                "products": m.products_json or [],
                "actions": (
                    derive_contextual_actions(m.used_tools_json or [], m.products_json or [])
                    if m.role == "assistant"
                    else []
                ),
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ],
    }


@router.delete("/sessions/{session_id}")
def delete_chat_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    """Delete a conversation thread and its messages."""
    session = db.get(ChatSession, session_id)
    if session:
        db.delete(session)
        db.commit()
    return {"ok": True}
