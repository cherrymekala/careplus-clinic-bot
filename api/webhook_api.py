"""FastAPI webhook server for messaging platform integrations."""

from typing import Optional, List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from agents.booking_agent import create_initial_state, process_platform_message
from data.db import (
    init_db,
    load_webhook_session_state,
    save_webhook_session_state,
    get_customer_preferences,
    upsert_customer_preferences,
)
from services.messaging_service import SUPPORTED_PLATFORMS, send_platform_message
from services.reminder_scheduler import start_reminder_scheduler


app = FastAPI(title="CarePlus Webhook API", version="1.0.0")
_scheduler = None


class WebhookRequest(BaseModel):
    user_id: Optional[str] = None
    payload: dict


class PreferenceRequest(BaseModel):
    preferred_channels: List[str]
    quiet_start: str = "22:00"
    quiet_end: str = "07:00"
    timezone: str = "Asia/Kolkata"
    telegram_chat_id: Optional[str] = None
    slack_webhook_url: Optional[str] = None
    whatsapp_number: Optional[str] = None


@app.on_event("startup")
def on_startup() -> None:
    """Initialize DB and start reminder scheduler once."""
    global _scheduler
    init_db()
    if _scheduler is None:
        _scheduler = start_reminder_scheduler()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "careplus-webhook-api"}


@app.post("/webhook/{platform}")
def webhook(platform: str, req: WebhookRequest) -> dict:
    channel = platform.lower().strip()
    if channel not in SUPPORTED_PLATFORMS:
        raise HTTPException(status_code=400, detail=f"Unsupported platform: {channel}")

    session_user_id = req.user_id or req.payload.get("user_id") or "anonymous_user"
    session_key = f"{channel}:{session_user_id}"
    state = load_webhook_session_state(session_key) or create_initial_state()

    response_payload = process_platform_message(
        state=state,
        platform=channel,
        payload=req.payload,
        thread_id=session_key,
    )

    save_webhook_session_state(session_key, state)

    dispatch_result = None
    if channel != "web":
        preferences = get_customer_preferences(session_user_id)
        dispatch_result = send_platform_message(
            channel,
            session_user_id,
            response_payload,
            slack_webhook_url=preferences.get("slack_webhook_url"),
        )

    return {
        "platform": channel,
        "user_id": session_user_id,
        "response": response_payload,
        "dispatch": dispatch_result,
    }


@app.get("/preferences/{customer_id}")
def get_preferences(customer_id: str) -> dict:
    return {"customer_id": customer_id, "preferences": get_customer_preferences(customer_id)}


@app.post("/preferences/{customer_id}")
def set_preferences(customer_id: str, req: PreferenceRequest) -> dict:
    upsert_customer_preferences(
        customer_id=customer_id,
        preferred_channels=req.preferred_channels,
        quiet_start=req.quiet_start,
        quiet_end=req.quiet_end,
        timezone=req.timezone,
        telegram_chat_id=req.telegram_chat_id,
        slack_webhook_url=req.slack_webhook_url,
        whatsapp_number=req.whatsapp_number,
    )
    return {"ok": True, "customer_id": customer_id, "preferences": get_customer_preferences(customer_id)}
