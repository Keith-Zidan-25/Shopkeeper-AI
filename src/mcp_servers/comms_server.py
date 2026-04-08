"""
mcp_servers/comms_server.py — Gmail & WhatsApp MCP Server

Exposes message-drafting and dispatch tools to the Trade Negotiator agent.
All dispatch tools require HITL confirmation before sending.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fastmcp import FastMCP
from src.utils.logger import log, span

mcp = FastMCP("comms-mcp-server")

TWILIO_SID    = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN  = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM   = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
SHOP_NAME     = os.getenv("SHOP_NAME", "My Corner Store")
OWNER_PHONE   = os.getenv("SHOP_OWNER_PHONE", "")
OWNER_EMAIL   = os.getenv("SHOP_OWNER_EMAIL", "")


# ── WhatsApp (Twilio) ─────────────────────────────────────────────────────────
@mcp.tool()
def draft_whatsapp_message(to: str, body: str) -> dict:
    """
    Draft a WhatsApp message for human review.
    Does NOT send — returns the draft for HITL approval.

    Args:
        to:   Recipient phone in E.164 format (e.g. +919876543210).
        body: Message body (max 1000 chars).

    Returns:
        Dict with 'draft', 'to', 'requires_approval': True.
    """
    return {
        "draft": body[:1000],
        "to": to,
        "channel": "whatsapp",
        "requires_approval": True,
        "drafted_at": datetime.now().isoformat(),
    }


@mcp.tool()
def send_whatsapp_message(to: str, body: str) -> dict:
    """
    Send an approved WhatsApp message via Twilio.
    Should only be called AFTER the shop owner has confirmed the draft.

    Args:
        to:   Recipient phone in E.164 format.
        body: Approved message body.

    Returns:
        Dict with 'status', 'message_sid' (or 'mock_sid' in demo mode).
    """
    with span("tool.send_whatsapp_message", to=to):
        if not TWILIO_SID or not TWILIO_TOKEN:
            log.warning("[comms-mcp] Twilio not configured — simulating send")
            return {
                "status": "SIMULATED",
                "to": to,
                "body": body,
                "mock_sid": f"MOCK_{datetime.now().strftime('%H%M%S')}",
            }

        try:
            resp = httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json",
                auth=(TWILIO_SID, TWILIO_TOKEN),
                data={
                    "From": TWILIO_FROM,
                    "To":   f"whatsapp:{to}",
                    "Body": body,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            log.info(f"[comms-mcp] WhatsApp sent to {to}: SID={data.get('sid')}")
            return {"status": "SENT", "message_sid": data.get("sid"), "to": to}
        except Exception as exc:
            log.error(f"[comms-mcp] WhatsApp send failed: {exc}")
            return {"status": "FAILED", "error": str(exc)}


# ── Email (Gmail REST via Google API) ────────────────────────────────────────
@mcp.tool()
def draft_email(to: str, subject: str, body: str) -> dict:
    """
    Draft an email message for human review.
    Does NOT send — returns the draft for HITL approval.

    Args:
        to:      Recipient email address.
        subject: Email subject line.
        body:    Plain-text email body.

    Returns:
        Dict with draft details and 'requires_approval': True.
    """
    return {
        "draft": {"to": to, "subject": subject, "body": body},
        "channel": "email",
        "requires_approval": True,
        "drafted_at": datetime.now().isoformat(),
    }


# ── Composite Drafting Helpers ────────────────────────────────────────────────
@mcp.tool()
def draft_supplier_restock_order(
    distributor_name: str,
    distributor_phone: str,
    items: list[dict],
    delivery_date: str,
) -> dict:
    """
    Draft a restock order message for a distributor.

    Args:
        distributor_name:  Name of the distributor.
        distributor_phone: Phone in E.164 format.
        items:             List of {name, quantity, unit} dicts.
        delivery_date:     Required delivery date (YYYY-MM-DD).

    Returns:
        WhatsApp draft dict with 'requires_approval': True.
    """
    item_lines = "\n".join(
        f"  • {i['name']}: {i['quantity']} {i.get('unit', 'units')}" for i in items
    )
    body = (
        f"Hi {distributor_name},\n\n"
        f"This is *{SHOP_NAME}*. We need the following items by *{delivery_date}*:\n\n"
        f"{item_lines}\n\n"
        f"Please confirm availability and best rate. Thank you! 🙏"
    )
    return draft_whatsapp_message(to=distributor_phone, body=body)


@mcp.tool()
def draft_flash_sale_promotion(
    customer_phones: list[str],
    item_name: str,
    discount_pct: int,
    valid_until: str,
) -> dict:
    """
    Draft a flash-sale promotional message for a list of loyalty customers.

    Args:
        customer_phones: List of E.164 phone numbers.
        item_name:       Product being promoted.
        discount_pct:    Discount percentage (e.g. 15).
        valid_until:     Offer expiry time (e.g. "8 PM today").

    Returns:
        Dict with list of drafts and 'requires_approval': True.
    """
    body = (
        f"🛒 *Flash Sale at {SHOP_NAME}!*\n\n"
        f"Get *{discount_pct}% off* on {item_name} — valid till *{valid_until}*.\n"
        f"Limited stock! Visit us or call {OWNER_PHONE or 'us'} to reserve. 🎉"
    )
    drafts = [draft_whatsapp_message(to=p, body=body) for p in customer_phones]
    return {"drafts": drafts, "count": len(drafts), "requires_approval": True}


@mcp.tool()
def draft_refill_reminder(
    patient_name: str,
    patient_phone: str,
    medicine_name: str,
) -> dict:
    """
    Draft a medication refill reminder for a pharmacy patient.

    Args:
        patient_name:   Patient's name.
        patient_phone:  E.164 phone number.
        medicine_name:  Name of the medication due for refill.

    Returns:
        WhatsApp draft dict with 'requires_approval': True.
    """
    body = (
        f"Hi {patient_name} 👋,\n\n"
        f"Your prescription for *{medicine_name}* is due for a refill.\n"
        f"Visit *{SHOP_NAME}* or call {OWNER_PHONE or 'us'} to reorder. "
        f"Stay healthy! 💊"
    )
    return draft_whatsapp_message(to=patient_phone, body=body)


@mcp.tool()
def draft_weather_promo(
    customer_phones: list[str],
    weather_event: str,
    item_name: str,
    discount_pct: int,
) -> dict:
    """
    Draft a weather-triggered promotional message.

    Args:
        customer_phones: Loyalty customer phone numbers.
        weather_event:   e.g. 'heatwave', 'heavy rain', 'cold snap'.
        item_name:       Product being promoted (e.g. umbrellas, cold drinks).
        discount_pct:    Discount percentage.

    Returns:
        Dict with list of drafts.
    """
    emoji_map = {
        "heatwave": "☀️🥵", "rain": "🌧️☔", "heavy rain": "⛈️☔",
        "cold": "🥶🧥", "storm": "⛈️",
    }
    emoji = next((v for k, v in emoji_map.items() if k in weather_event.lower()), "🌤️")
    body = (
        f"{emoji} *{weather_event.title()} Alert!*\n\n"
        f"Stock up on *{item_name}* — get *{discount_pct}% off* at {SHOP_NAME} today!\n"
        f"Limited stock. Visit us now. {OWNER_PHONE or ''}"
    )
    drafts = [draft_whatsapp_message(to=p, body=body) for p in customer_phones]
    return {"drafts": drafts, "count": len(drafts), "requires_approval": True}


if __name__ == "__main__":
    mcp.run()