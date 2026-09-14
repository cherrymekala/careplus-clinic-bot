"""Notification integration helpers for booking confirmations."""

from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional

from services.messaging_service import send_platform_message


SUPPORTED_CHANNELS = {"sms", "email", "whatsapp", "telegram", "slack"}


def _notification_log_path() -> Path:
    root = Path(__file__).resolve().parents[1]
    log_dir = root / "data"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "notifications.log"


def _format_message(
    booking_id: str,
    customer_name: str,
    doctor_name: str,
    appointment_date: str,
    time_slot: str,
) -> str:
    return (
        f"Booking {booking_id} confirmed for {customer_name}. "
        f"Doctor: {doctor_name}. Date: {appointment_date}. Time: {time_slot}."
    )


def send_booking_notifications(
    booking_id: str,
    customer_name: str,
    customer_phone: str,
    doctor_name: str,
    appointment_date: str,
    time_slot: str,
    channels: Optional[List[str]] = None,
    telegram_chat_id: Optional[str] = None,
    slack_webhook_url: Optional[str] = None,
) -> Dict[str, List[str]]:
    """Send booking notifications and append delivery events to a local log."""
    selected_channels = channels or ["sms", "whatsapp"]
    sent = []
    failed = []
    message = _format_message(
        booking_id,
        customer_name,
        doctor_name,
        appointment_date,
        time_slot,
    )

    log_file = _notification_log_path()
    timestamp = datetime.utcnow().isoformat()
    lines = []

    for channel in selected_channels:
        if channel not in SUPPORTED_CHANNELS:
            failed.append(channel)
            lines.append(f"{timestamp} | FAILED | {channel} | Unsupported channel")
            continue

        if channel in {"sms", "email"}:
            # Local simulation for sms/email. Replace with provider APIs if needed.
            target = customer_phone if channel == "sms" else "customer@example.com"
            sent.append(channel)
            lines.append(f"{timestamp} | SENT | {channel} | to={target} | {message}")
            continue

        if channel == "whatsapp":
            result = send_platform_message(
                "whatsapp",
                customer_phone,
                {"type": "text", "text": {"body": message}},
            )
            if result.get("ok"):
                sent.append(channel)
                lines.append(f"{timestamp} | SENT | whatsapp | to={customer_phone} | {message}")
            else:
                failed.append(channel)
                lines.append(f"{timestamp} | FAILED | whatsapp | {result.get('detail')}")
            continue

        if channel == "telegram":
            if not telegram_chat_id:
                failed.append(channel)
                lines.append(f"{timestamp} | FAILED | telegram | Missing telegram_chat_id")
                continue
            result = send_platform_message(
                "telegram",
                telegram_chat_id,
                {"text": message},
            )
            if result.get("ok"):
                sent.append(channel)
                lines.append(f"{timestamp} | SENT | telegram | to={telegram_chat_id} | {message}")
            else:
                failed.append(channel)
                lines.append(f"{timestamp} | FAILED | telegram | {result.get('detail')}")
            continue

        if channel == "slack":
            result = send_platform_message(
                "slack",
                "slack",
                {"text": message},
                slack_webhook_url=slack_webhook_url,
            )
            if result.get("ok"):
                sent.append(channel)
                lines.append(f"{timestamp} | SENT | slack | {message}")
            else:
                failed.append(channel)
                lines.append(f"{timestamp} | FAILED | slack | {result.get('detail')}")
            continue

    with log_file.open("a", encoding="utf-8") as f:
        for line in lines:
            f.write(line + "\n")

    return {"sent": sent, "failed": failed}
