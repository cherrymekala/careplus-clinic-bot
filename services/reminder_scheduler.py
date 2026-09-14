"""APScheduler-based reminder scheduler for upcoming appointments."""

from datetime import datetime, timedelta
from typing import Tuple
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from data.db import (
    get_upcoming_bookings_with_customer_between,
    get_customer_preferences,
    has_reminder_been_sent,
    mark_reminder_sent,
)
from services.notification_service import send_booking_notifications


def _build_windows(now: datetime) -> Tuple[Tuple[str, datetime, datetime], ...]:
    """Build reminder windows around target times with a small tolerance."""
    tolerance_minutes = 5
    targets = [
        ("T-24H", now + timedelta(hours=24)),
        ("T-1H", now + timedelta(hours=1)),
    ]
    windows = []
    for reminder_type, target in targets:
        start = target - timedelta(minutes=tolerance_minutes)
        end = target + timedelta(minutes=tolerance_minutes)
        windows.append((reminder_type, start, end))
    return tuple(windows)


def _is_within_quiet_hours(now_local: datetime, quiet_start: str, quiet_end: str) -> bool:
    """Return True if current local time is inside quiet-hours window."""
    now_hhmm = now_local.strftime("%H:%M")
    start = (quiet_start or "22:00").strip()
    end = (quiet_end or "07:00").strip()

    if start == end:
        return True
    if start < end:
        return start <= now_hhmm < end
    # Overnight window, e.g. 22:00 -> 07:00
    return now_hhmm >= start or now_hhmm < end


def run_reminder_scan() -> None:
    """Scan upcoming bookings and send reminders if due and not already sent."""
    now = datetime.now()
    for reminder_type, start, end in _build_windows(now):
        bookings = get_upcoming_bookings_with_customer_between(start, end)
        for booking in bookings:
            (
                booking_id,
                customer_id,
                appointment_date,
                appointment_time,
                cust_name,
                cust_phone,
                doctor_name,
                _,
            ) = booking

            if has_reminder_been_sent(booking_id, reminder_type):
                continue

            preferences = get_customer_preferences(customer_id)
            preferred_channels = preferences.get("preferred_channels", ["sms", "whatsapp"])
            timezone = preferences.get("timezone", "Asia/Kolkata")
            quiet_start = preferences.get("quiet_start", "22:00")
            quiet_end = preferences.get("quiet_end", "07:00")

            try:
                local_now = datetime.now(ZoneInfo(timezone))
            except Exception:
                local_now = datetime.now()

            if _is_within_quiet_hours(local_now, quiet_start, quiet_end):
                continue

            target_phone = preferences.get("whatsapp_number") or cust_phone

            send_booking_notifications(
                booking_id=booking_id,
                customer_name=cust_name,
                customer_phone=target_phone,
                doctor_name=doctor_name,
                appointment_date=appointment_date,
                time_slot=appointment_time,
                channels=preferred_channels,
                telegram_chat_id=preferences.get("telegram_chat_id"),
                slack_webhook_url=preferences.get("slack_webhook_url"),
            )
            mark_reminder_sent(booking_id, reminder_type)


def start_reminder_scheduler() -> BackgroundScheduler:
    """Start APScheduler in background and run periodic reminder scans."""
    scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(run_reminder_scan, "interval", minutes=5, id="booking_reminder_scan", replace_existing=True)
    scheduler.start()
    return scheduler
