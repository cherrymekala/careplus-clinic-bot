"""Messaging platform adapters for incoming/outgoing payload normalization."""

import os
import json
import urllib.request
import urllib.error
from typing import Dict, List, Tuple


SUPPORTED_PLATFORMS = {"web", "whatsapp", "telegram", "slack"}


def parse_incoming_message(platform: str, payload: Dict) -> Tuple[str, str]:
    """Normalize incoming payload and return (user_id, text)."""
    source = (platform or "web").lower()

    if source == "whatsapp":
        msg = (payload.get("messages") or [{}])[0]
        text = msg.get("text", {}).get("body", "")
        user_id = msg.get("from", "whatsapp_user")
        return user_id, text

    if source == "telegram":
        message = payload.get("message", {})
        text = message.get("text", "")
        chat = message.get("chat", {})
        user_id = str(chat.get("id", "telegram_user"))
        return user_id, text

    if source == "slack":
        event = payload.get("event", {})
        text = event.get("text", "")
        user_id = event.get("user", "slack_user")
        return user_id, text

    # Default web payload shape
    text = payload.get("text", "")
    user_id = payload.get("user_id", "web_user")
    return user_id, text


def format_outgoing_message(platform: str, text: str, options: List[str] | None = None) -> Dict:
    """Convert bot response into platform-specific payload shape."""
    source = (platform or "web").lower()
    clean_options = options or []

    if source == "whatsapp":
        if clean_options:
            text = f"{text}\n\nOptions: " + ", ".join(clean_options)
        return {"type": "text", "text": {"body": text}}

    if source == "telegram":
        if clean_options:
            text = f"{text}\n\nOptions: " + " | ".join(clean_options)
        return {"text": text}

    if source == "slack":
        return {
            "text": text,
            "metadata": {"options": clean_options},
        }

    return {
        "content": text,
        "options": clean_options,
    }


def _extract_text_from_payload(platform: str, payload: Dict) -> str:
    source = (platform or "web").lower()
    if source == "whatsapp":
        return payload.get("text", {}).get("body", "")
    if source == "telegram":
        return payload.get("text", "")
    if source == "slack":
        return payload.get("text", "")
    return payload.get("content", "")


def _send_whatsapp_message(to_number: str, text: str) -> Tuple[bool, str]:
    token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    api_version = os.getenv("WHATSAPP_API_VERSION", "v21.0").strip()
    if not token or not phone_number_id:
        return False, "Missing WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID"

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": text[:4096]},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status in (200, 201):
                return True, "sent"
        return False, "Unexpected WhatsApp response"
    except urllib.error.HTTPError as e:
        return False, f"WhatsApp HTTPError: {e.code}"
    except Exception as e:
        return False, f"WhatsApp error: {e}"


def _send_telegram_message(chat_id: str, text: str) -> Tuple[bool, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False, "Missing TELEGRAM_BOT_TOKEN"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = {"chat_id": chat_id, "text": text[:4096]}
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status in (200, 201):
                return True, "sent"
        return False, "Unexpected Telegram response"
    except urllib.error.HTTPError as e:
        return False, f"Telegram HTTPError: {e.code}"
    except Exception as e:
        return False, f"Telegram error: {e}"


def _send_slack_message(text: str, webhook_url: str | None = None) -> Tuple[bool, str]:
    url = (webhook_url or os.getenv("SLACK_INCOMING_WEBHOOK_URL", "")).strip()
    if not url:
        return False, "Missing SLACK_INCOMING_WEBHOOK_URL"
    body = {"text": text}
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status in (200, 201):
                return True, "sent"
        return False, "Unexpected Slack response"
    except urllib.error.HTTPError as e:
        return False, f"Slack HTTPError: {e.code}"
    except Exception as e:
        return False, f"Slack error: {e}"


def send_platform_message(
    platform: str,
    recipient_id: str,
    formatted_payload: Dict,
    *,
    slack_webhook_url: str | None = None,
) -> Dict:
    """Send bot response using real provider APIs for supported platforms."""
    source = (platform or "web").lower()
    text = _extract_text_from_payload(source, formatted_payload)
    if not text:
        return {"ok": False, "error": "No message text to send"}

    if source == "whatsapp":
        ok, detail = _send_whatsapp_message(recipient_id, text)
        return {"ok": ok, "provider": "whatsapp", "detail": detail}

    if source == "telegram":
        ok, detail = _send_telegram_message(recipient_id, text)
        return {"ok": ok, "provider": "telegram", "detail": detail}

    if source == "slack":
        ok, detail = _send_slack_message(text, webhook_url=slack_webhook_url)
        return {"ok": ok, "provider": "slack", "detail": detail}

    return {"ok": True, "provider": "web", "detail": "No external provider send needed"}
