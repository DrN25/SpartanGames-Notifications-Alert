"""Official Meta WhatsApp Cloud API notifier."""

import httpx

from app.config import get_settings


class WhatsAppNotifier:
    """Dispatches formatted deal alerts to a WhatsApp recipient via Meta Cloud API."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(
            self.settings.whatsapp_token
            and self.settings.whatsapp_phone_number_id
            and self.settings.whatsapp_recipient_number
        )

    def send_text(self, message_body: str, *, recipient: str | None = None) -> dict:
        """Send a plain WhatsApp message (falls back to dry-run payload when unconfigured)."""
        target = (recipient or self.settings.whatsapp_recipient_number).strip()
        if not self.is_configured():
            return {
                "sent": False,
                "status": "skipped_unconfigured",
                "preview": message_body,
            }

        url = (
            f"https://graph.facebook.com/{self.settings.whatsapp_api_version}"
            f"/{self.settings.whatsapp_phone_number_id}/messages"
        )
        resp = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {self.settings.whatsapp_token}",
                "Content-Type": "application/json",
            },
            json={
                "messaging_product": "whatsapp",
                "to": target,
                "type": "text",
                "text": {"preview_url": True, "body": message_body[:4096]},
            },
            timeout=20.0,
        )
        data = resp.json()
        if resp.status_code >= 400:
            return {"sent": False, "status": "failed", "error": data}

        msg_id = (data.get("messages") or [{}])[0].get("id")
        return {"sent": True, "status": "sent", "external_id": msg_id}


def format_deal_whatsapp_message(deal: dict) -> str:
    """Format a compact, high-signal Spanish WhatsApp alert message."""
    score = deal.get("latest_deal_score", 0)
    title = deal.get("title", "")
    sku = deal.get("dist_sku", "")
    mpn = deal.get("part_number") or "N/A"
    reg = deal.get("latest_price_regular")
    eff = deal.get("latest_effective_price")
    promo = deal.get("latest_price_promo")
    aqp = deal.get("latest_stock_arequipa", 0)
    lima = deal.get("latest_stock_lima", 0)
    other = deal.get("latest_stock_other", 0)
    dist = deal.get("distributor_code", "deltron").upper()

    price_line = f"${eff:.2f} + IGV" if eff else "N/A"
    if reg and eff and eff < reg:
        pct = (reg - eff) / reg * 100
        price_line = f"${eff:.2f} + IGV (antes ${reg:.2f}, -{pct:.1f}%)"
    elif promo and reg and promo < reg:
        pct = (reg - promo) / reg * 100
        price_line = f"Base ${reg:.2f} | Promo ${promo:.2f} (-{pct:.1f}%)"

    lines = [
        f"🔥 *Oferta {dist} | Puntaje {score}/100*",
        f"*{title}*",
        f"• SKU: `{sku}` | MPN: `{mpn}`",
        f"• Precio: {price_line}",
        f"• Stock: Arequipa ({aqp}) · Lima ({lima}) · Otros ({other})",
    ]
    if deal.get("latest_promo_text"):
        lines.append(f"• Promo: {deal['latest_promo_text'][:180]}")
    if deal.get("url"):
        lines.append(deal["url"])
    return "\n".join(lines)
