"""WhatsApp Cloud API delivery for approved reminder templates."""

import logging
import re

import httpx

from app.config import settings
from app.services.customers import normalize_phone

log = logging.getLogger(__name__)


class WhatsAppDeliveryError(RuntimeError):
    """A reminder could not be confirmed as accepted by WhatsApp."""


def is_demo_recipient(phone: str) -> bool:
    if not settings.DEMO_CUSTOMER_PHONE:
        return False
    try:
        return normalize_phone(phone) == normalize_phone(settings.DEMO_CUSTOMER_PHONE)
    except ValueError:
        return False


def send_reminder(
    *,
    phone: str,
    greeting: str,
    shop_name: str,
    amount: str,
    payment_url: str,
) -> str:
    """Send an approved four-parameter utility template and return its WhatsApp message ID."""
    if not settings.whatsapp_live:
        raise WhatsAppDeliveryError("WhatsApp credentials and an approved template are required.")
    if not settings.whatsapp_ready:
        raise WhatsAppDeliveryError("WhatsApp reminders require a public HTTPS BASE_URL.")
    if settings.DEMO_MODE or not settings.SIMULATED_PAYMENTS or not settings.DEMO_CUSTOMER_PHONE:
        raise WhatsAppDeliveryError("Live WhatsApp demo delivery is not fully configured.")
    if not is_demo_recipient(phone):
        raise WhatsAppDeliveryError("Live demo reminders are restricted to DEMO_CUSTOMER_PHONE.")
    if not re.fullmatch(r"v\d+\.\d+", settings.WHATSAPP_API_VERSION):
        raise WhatsAppDeliveryError("WHATSAPP_API_VERSION is invalid.")
    if not settings.WHATSAPP_PHONE_NUMBER_ID.isdigit():
        raise WhatsAppDeliveryError("WHATSAPP_PHONE_NUMBER_ID is invalid.")
    if not re.fullmatch(r"[A-Za-z0-9_]+", settings.WHATSAPP_TEMPLATE_NAME):
        raise WhatsAppDeliveryError("WHATSAPP_TEMPLATE_NAME is invalid.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", settings.WHATSAPP_TEMPLATE_LANG):
        raise WhatsAppDeliveryError("WHATSAPP_TEMPLATE_LANG is invalid.")

    try:
        recipient = normalize_phone(phone).lstrip("+")
    except ValueError as exc:
        raise WhatsAppDeliveryError("Customer phone number is invalid.") from exc

    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "template",
        "template": {
            "name": settings.WHATSAPP_TEMPLATE_NAME,
            "language": {"code": settings.WHATSAPP_TEMPLATE_LANG},
            "components": [{
                "type": "body",
                "parameters": [
                    {"type": "text", "text": greeting},
                    {"type": "text", "text": shop_name},
                    {"type": "text", "text": amount},
                    {"type": "text", "text": payment_url},
                ],
            }],
        },
    }
    url = (f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/"
           f"{settings.WHATSAPP_PHONE_NUMBER_ID}/messages")
    try:
        response = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"},
            json=payload,
            timeout=20.0,
        )
    except httpx.RequestError as exc:
        log.warning("WhatsApp request failed (%s)", type(exc).__name__)
        raise WhatsAppDeliveryError("Could not reach WhatsApp.") from exc

    if response.is_error:
        log.warning("WhatsApp rejected a reminder (HTTP %s)", response.status_code)
        raise WhatsAppDeliveryError(f"WhatsApp rejected the reminder (HTTP {response.status_code}).")
    try:
        body = response.json()
    except ValueError as exc:
        raise WhatsAppDeliveryError("WhatsApp returned an unreadable response.") from exc
    messages = body.get("messages") if isinstance(body, dict) else None
    message_id = messages[0].get("id") if isinstance(messages, list) and messages and isinstance(messages[0], dict) else None
    if not isinstance(message_id, str) or not message_id:
        raise WhatsAppDeliveryError("WhatsApp did not confirm a message ID.")
    return message_id
