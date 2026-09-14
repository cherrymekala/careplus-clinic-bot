from pathlib import Path
import sys
import uuid

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from data.db import (
    init_db,
    create_customer,
    load_webhook_session_state,
    save_webhook_session_state,
    get_customer_preferences,
    upsert_customer_preferences,
)
from services.reminder_scheduler import _is_within_quiet_hours


def test_webhook_state_persistence_roundtrip():
    init_db()
    state = {"stage": "greeting", "messages": [{"role": "assistant", "content": "Hi"}]}
    save_webhook_session_state("web:user1", state)
    loaded = load_webhook_session_state("web:user1")
    assert loaded is not None
    assert loaded["stage"] == "greeting"


def test_customer_preferences_upsert_and_fetch():
    init_db()
    customer_id = f"CUST-PREF-{uuid.uuid4().hex[:6].upper()}"
    create_customer(customer_id, "Pref User", "9000000000")
    upsert_customer_preferences(
        customer_id=customer_id,
        preferred_channels=["sms", "whatsapp", "telegram"],
        quiet_start="23:00",
        quiet_end="06:00",
        timezone="Asia/Kolkata",
        telegram_chat_id="123456",
        whatsapp_number="9000000000",
    )
    prefs = get_customer_preferences(customer_id)
    assert "telegram" in prefs["preferred_channels"]
    assert prefs["quiet_start"] == "23:00"


def test_quiet_hours_logic():
    class FakeNow:
        def __init__(self, hhmm):
            self.hhmm = hhmm

        def strftime(self, _):
            return self.hhmm

    assert _is_within_quiet_hours(FakeNow("23:30"), "22:00", "07:00") is True
    assert _is_within_quiet_hours(FakeNow("10:00"), "22:00", "07:00") is False
