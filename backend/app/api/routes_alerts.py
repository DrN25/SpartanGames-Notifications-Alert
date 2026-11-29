"""Alert rules, in-app notifications inbox, and WhatsApp test endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import AlertRule, SentAlert
from app.db.session import get_db
from app.notifications.whatsapp import WhatsAppNotifier

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertRuleUpdate(BaseModel):
    name: str | None = None
    min_deal_score: int | None = Field(default=None, ge=0, le=100)
    require_arequipa_or_lima: bool | None = None
    unit_deals_only: bool | None = None
    allowed_tiers_json: list[str] | None = None
    keywords_json: list[str] | None = None
    channel: str | None = Field(default=None, pattern="^(in_app|whatsapp|both)$")
    cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    is_active: bool | None = None


class WhatsAppTestRequest(BaseModel):
    message: str = "🔔 Prueba de Notifications Alert: conexión WhatsApp funcionando correctamente."
    recipient: str | None = None


@router.get("/inbox")
def list_sent_alerts(limit: int = 50, db: Session = Depends(get_db)) -> dict:
    """List generated in-app and WhatsApp deal alerts."""
    rows = db.scalars(select(SentAlert).order_by(desc(SentAlert.created_at)).limit(limit)).all()
    unread = sum(1 for r in rows if not r.is_read)
    return {
        "unread_count": unread,
        "items": [
            {
                "id": r.id,
                "listing_id": r.listing_id,
                "channel": r.channel,
                "deal_score": r.deal_score,
                "effective_price": r.effective_price,
                "title": r.title,
                "message_body": r.message_body,
                "llm_insight": r.llm_insight,
                "status": r.status,
                "is_read": r.is_read,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/inbox/{alert_id}/read")
def mark_alert_read(alert_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.get(SentAlert, alert_id)
    if not row:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")
    row.is_read = True
    db.commit()
    return {"ok": True}


@router.get("/rules")
def get_rules(db: Session = Depends(get_db)) -> list[dict]:
    rules = db.scalars(select(AlertRule)).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "min_deal_score": r.min_deal_score,
            "require_arequipa_or_lima": r.require_arequipa_or_lima,
            "unit_deals_only": r.unit_deals_only,
            "allowed_tiers_json": r.allowed_tiers_json,
            "keywords_json": r.keywords_json,
            "channel": r.channel,
            "cooldown_hours": r.cooldown_hours,
            "is_active": r.is_active,
        }
        for r in rules
    ]


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: int, body: AlertRuleUpdate, db: Session = Depends(get_db)) -> dict:
    rule = db.get(AlertRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    for field_name, val in body.model_dump(exclude_unset=True).items():
        setattr(rule, field_name, val)
    db.commit()
    return {"ok": True}


@router.get("/integrations")
def integration_health() -> dict:
    """Expose non-secret integration configuration status for the Settings page."""
    settings = get_settings()
    wa = WhatsAppNotifier()
    return {
        "openrouter": {
            "configured": bool(settings.openrouter_api_key),
            "model": settings.openrouter_model,
        },
        "whatsapp": {
            "configured": wa.is_configured(),
            "recipient_configured": bool(settings.whatsapp_recipient_number),
        },
    }


@router.post("/whatsapp/test")
def test_whatsapp(body: WhatsAppTestRequest) -> dict:
    """Send a test WhatsApp message (returns dry-run preview if Meta Cloud API isn't configured yet)."""
    wa = WhatsAppNotifier()
    return wa.send_text(body.message, recipient=body.recipient)
