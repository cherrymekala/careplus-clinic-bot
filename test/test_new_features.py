from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.calendar_service import create_calendar_invite
from services.notification_service import send_booking_notifications
from services.i18n_service import detect_language_from_text, tr
from services.messaging_service import parse_incoming_message, format_outgoing_message


def test_calendar_invite_created():
    invite_path = create_calendar_invite(
        booking_id="BKG-TEST01",
        doctor_name="Dr. Test",
        speciality="General Physician",
        appointment_date="2026-04-16",
        time_slot="2:00 PM",
        customer_name="Jane Doe",
    )
    assert Path(invite_path).exists()


def test_notifications_log_result():
    result = send_booking_notifications(
        booking_id="BKG-TEST02",
        customer_name="Jane Doe",
        customer_phone="9999999999",
        doctor_name="Dr. Test",
        appointment_date="2026-04-16",
        time_slot="3:00 PM",
        channels=["sms", "whatsapp"],
    )
    assert "sms" in result["sent"]
    assert "whatsapp" in result["sent"]


def test_i18n_detection_and_translation():
    language = detect_language_from_text("please respond in tamil", "en")
    assert language == "ta"
    text = tr(language, "welcome")
    assert isinstance(text, str)
    assert len(text) > 0


def test_messaging_adapters():
    user_id, text = parse_incoming_message("telegram", {
        "message": {"text": "Hi", "chat": {"id": 1234}}
    })
    assert user_id == "1234"
    assert text == "Hi"

    payload = format_outgoing_message("web", "Hello", ["A", "B"])
    assert payload["content"] == "Hello"
    assert payload["options"] == ["A", "B"]
