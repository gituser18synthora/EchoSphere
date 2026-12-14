"""Pinbot (Pinnacle) WhatsApp partner API: inbound webhooks and sending.

Pinbot relays the Meta WhatsApp Cloud API. Its inbound webhook carries
Meta's payload (``entry → changes → value → messages``) and its send API
takes Meta's message body at ``POST {base}/v3/{phone_number_id}/messages``
with the channel's key in an ``apikey`` header. These shapes come from the
integration that already runs against Pinbot on the preprod backend.

The API key is a secret: it is sent only in the header and never logged.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from shared.config import get_settings

logger = logging.getLogger(__name__)

# WhatsApp's limit for one text message body.
MAX_TEXT_LENGTH = 4096
_SEND_TIMEOUT_SECONDS = 15.0
# Message kinds the bot reads as text. Everything else (voice notes, photos
# without a caption, stickers, locations) gets a "please type" reply.
TEXT_KINDS = frozenset({"text", "interactive", "button"})


@dataclass(frozen=True)
class InboundMessage:
    message_id: str
    # The person's WhatsApp number (wa_id), digits only.
    sender: str
    # The business number the message was sent to, digits only.
    business_number: str
    phone_number_id: str
    customer_name: str | None
    kind: str
    # What the person wrote: the text, a button/list choice or a caption.
    text: str
    timestamp: int | None


class PinbotError(Exception):
    """A send failed. The message names the HTTP status, never the key."""


def digits(value: object) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _message_text(message: dict) -> str:
    kind = str(message.get("type") or "").lower()
    if kind == "text":
        return str((message.get("text") or {}).get("body") or "").strip()
    if kind == "interactive":
        interactive = message.get("interactive") or {}
        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
        # The title is what the person tapped and read; the id is ours.
        return str(reply.get("title") or reply.get("id") or "").strip()
    if kind == "button":  # quick-reply button on a template message
        button = message.get("button") or {}
        return str(button.get("text") or button.get("payload") or "").strip()
    media = message.get(kind) if isinstance(message.get(kind), dict) else {}
    return str(media.get("caption") or "").strip()


def parse_inbound(payload: object) -> list[InboundMessage]:
    """Every person-sent message in a webhook payload, in order.

    Delivery/read status callbacks carry no ``messages`` and yield nothing;
    a malformed payload yields nothing rather than raising.
    """
    if not isinstance(payload, dict):
        return []
    found: list[InboundMessage] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            value = (change or {}).get("value") if isinstance(change, dict) else None
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            names = {
                digits(contact.get("wa_id")): str(
                    ((contact.get("profile") or {}).get("name") or "")
                ).strip() or None
                for contact in value.get("contacts") or []
                if isinstance(contact, dict)
            }
            for message in value.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                sender = digits(message.get("from"))
                message_id = str(message.get("id") or "").strip()
                if not sender or not message_id:
                    continue
                kind = str(message.get("type") or "text").lower()
                try:
                    timestamp = int(message.get("timestamp"))
                except (TypeError, ValueError):
                    timestamp = None
                found.append(InboundMessage(
                    message_id=message_id,
                    sender=sender,
                    business_number=digits(metadata.get("display_phone_number")),
                    phone_number_id=str(metadata.get("phone_number_id") or ""),
                    customer_name=names.get(sender),
                    kind=kind,
                    text=_message_text(message),
                    timestamp=timestamp,
                ))
    return found


def is_readable(message: InboundMessage) -> bool:
    """Whether the bot can answer this message as typed text."""
    return message.kind in TEXT_KINDS and bool(message.text)


async def send_text(
    *,
    api_key: str,
    phone_number_id: str,
    to: str,
    text: str,
    base_url: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> str | None:
    """Send one text message; returns WhatsApp's message id when given."""
    base = (base_url or get_settings().pinbot_api_base_url).rstrip("/")
    url = f"{base}/v3/{quote(str(phone_number_id), safe='')}/messages"
    body = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": digits(to),
        "type": "text",
        "text": {"preview_url": False, "body": text[:MAX_TEXT_LENGTH]},
    }
    headers = {"apikey": api_key, "Content-Type": "application/json"}
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=_SEND_TIMEOUT_SECONDS)
    try:
        response = await http.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise PinbotError(f"Pinbot send failed ({exc.__class__.__name__})") from None
    finally:
        if owns_client:
            await http.aclose()
    if response.status_code >= 400:
        raise PinbotError(f"Pinbot send failed: HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError:
        return None
    messages = data.get("messages") if isinstance(data, dict) else None
    if isinstance(messages, list) and messages and isinstance(messages[0], dict):
        return str(messages[0].get("id") or "") or None
    # Pinbot answers some refusals with HTTP 200 and a failure body, e.g.
    # {"code": 100, "status": "failed", "message": "WABA number is Inactive"}.
    if isinstance(data, dict) and (
        str(data.get("status") or "").lower() in ("failed", "error") or data.get("error")
    ):
        reason = data.get("message")
        if not isinstance(reason, str) and isinstance(data.get("error"), dict):
            reason = data["error"].get("message")
        reason = " ".join(str(reason or "no reason given").split())[:200]
        raise PinbotError(f"Pinbot refused the message: {reason}")
    return None
