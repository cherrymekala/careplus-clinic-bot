"""Calendar integration helpers for generating .ics invites."""

import os
import importlib
from pathlib import Path
from datetime import datetime, timedelta


def _parse_slot_to_24h(time_slot: str) -> str:
    """Convert a slot like '2:00 PM' to '14:00'."""
    slot = (time_slot or "").strip()
    if not slot:
        return "09:00"
    parsed = datetime.strptime(slot, "%I:%M %p")
    return parsed.strftime("%H:%M")


def create_calendar_invite(
    booking_id: str,
    doctor_name: str,
    speciality: str,
    appointment_date: str,
    time_slot: str,
    customer_name: str = "Patient",
    duration_minutes: int = 60,
) -> str:
    """Create an ICS calendar file for a confirmed booking and return path."""
    start_hhmm = _parse_slot_to_24h(time_slot)
    start_dt = datetime.strptime(f"{appointment_date} {start_hhmm}", "%Y-%m-%d %H:%M")
    end_dt = start_dt + timedelta(minutes=duration_minutes)

    dtstamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    dtstart = start_dt.strftime("%Y%m%dT%H%M%S")
    dtend = end_dt.strftime("%Y%m%dT%H%M%S")

    root = Path(__file__).resolve().parents[1]
    invite_dir = root / "data" / "calendar_invites"
    invite_dir.mkdir(parents=True, exist_ok=True)
    invite_file = invite_dir / f"{booking_id}.ics"

    summary = f"Clinic Appointment - {doctor_name}"
    description = (
        f"Booking ID: {booking_id}\\n"
        f"Patient: {customer_name}\\n"
        f"Doctor: {doctor_name}\\n"
        f"Speciality: {speciality}"
    )

    ics_content = "\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//CarePlus Clinic//Booking Bot//EN",
            "BEGIN:VEVENT",
            f"UID:{booking_id}@careplus.local",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART:{dtstart}",
            f"DTEND:{dtend}",
            f"SUMMARY:{summary}",
            f"DESCRIPTION:{description}",
            "LOCATION:CarePlus Clinic",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )

    invite_file.write_text(ics_content, encoding="utf-8")
    return str(invite_file)


def create_google_calendar_event(
    booking_id: str,
    doctor_name: str,
    speciality: str,
    appointment_date: str,
    time_slot: str,
    customer_name: str = "Patient",
    duration_minutes: int = 60,
) -> dict:
    """Create a Google Calendar event when credentials exist.

    Required environment variables:
    - GOOGLE_SERVICE_ACCOUNT_FILE: path to service-account json
    - GOOGLE_CALENDAR_ID: target calendar id

    Returns:
        {"ok": bool, "event_id": str|None, "event_link": str|None, "error": str|None}
    """
    try:
        service_account = importlib.import_module("google.oauth2.service_account")
        discovery = importlib.import_module("googleapiclient.discovery")
        build = getattr(discovery, "build")
    except Exception:
        return {
            "ok": False,
            "event_id": None,
            "event_link": None,
            "error": "google-api-python-client is not installed",
        }

    cred_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID", "").strip()
    if not cred_file or not calendar_id:
        return {
            "ok": False,
            "event_id": None,
            "event_link": None,
            "error": "Missing GOOGLE_SERVICE_ACCOUNT_FILE or GOOGLE_CALENDAR_ID",
        }

    start_hhmm = _parse_slot_to_24h(time_slot)
    start_dt = datetime.strptime(f"{appointment_date} {start_hhmm}", "%Y-%m-%d %H:%M")
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    timezone = os.getenv("CLINIC_TIMEZONE", "Asia/Kolkata")

    credentials = service_account.Credentials.from_service_account_file(
        cred_file,
        scopes=["https://www.googleapis.com/auth/calendar"],
    )
    service = build("calendar", "v3", credentials=credentials, cache_discovery=False)

    event_body = {
        "summary": f"Clinic Appointment - {doctor_name}",
        "description": (
            f"Booking ID: {booking_id}\n"
            f"Patient: {customer_name}\n"
            f"Doctor: {doctor_name}\n"
            f"Speciality: {speciality}"
        ),
        "start": {"dateTime": start_dt.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end_dt.isoformat(), "timeZone": timezone},
        "location": "CarePlus Clinic",
    }

    event = (
        service.events()
        .insert(calendarId=calendar_id, body=event_body)
        .execute()
    )
    return {
        "ok": True,
        "event_id": event.get("id"),
        "event_link": event.get("htmlLink"),
        "error": None,
    }


def create_calendar_artifact(
    booking_id: str,
    doctor_name: str,
    speciality: str,
    appointment_date: str,
    time_slot: str,
    customer_name: str = "Patient",
    duration_minutes: int = 60,
) -> dict:
    """Create Google Calendar event first, with ICS fallback for reliability."""
    try:
        google_result = create_google_calendar_event(
            booking_id=booking_id,
            doctor_name=doctor_name,
            speciality=speciality,
            appointment_date=appointment_date,
            time_slot=time_slot,
            customer_name=customer_name,
            duration_minutes=duration_minutes,
        )
        if google_result.get("ok"):
            return {
                "provider": "google",
                "event_link": google_result.get("event_link"),
                "event_id": google_result.get("event_id"),
                "invite_path": None,
                "error": None,
            }

        invite_path = create_calendar_invite(
            booking_id=booking_id,
            doctor_name=doctor_name,
            speciality=speciality,
            appointment_date=appointment_date,
            time_slot=time_slot,
            customer_name=customer_name,
            duration_minutes=duration_minutes,
        )
        return {
            "provider": "ics",
            "event_link": None,
            "event_id": None,
            "invite_path": invite_path,
            "error": google_result.get("error"),
        }
    except Exception as e:
        invite_path = create_calendar_invite(
            booking_id=booking_id,
            doctor_name=doctor_name,
            speciality=speciality,
            appointment_date=appointment_date,
            time_slot=time_slot,
            customer_name=customer_name,
            duration_minutes=duration_minutes,
        )
        return {
            "provider": "ics",
            "event_link": None,
            "event_id": None,
            "invite_path": invite_path,
            "error": str(e),
        }
