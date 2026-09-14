from pathlib import Path
import sys
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.calendar_service import create_calendar_artifact
from services.reminder_scheduler import _build_windows


def test_calendar_artifact_fallback_or_google():
    result = create_calendar_artifact(
        booking_id="BKG-CAL-001",
        doctor_name="Dr. Integration",
        speciality="General Physician",
        appointment_date="2026-04-16",
        time_slot="2:00 PM",
        customer_name="John",
    )
    assert result["provider"] in {"google", "ics"}
    if result["provider"] == "ics":
        assert Path(result["invite_path"]).exists()


def test_scheduler_window_generation():
    now = datetime(2026, 4, 15, 10, 0, 0)
    windows = _build_windows(now)
    reminder_types = {w[0] for w in windows}
    assert reminder_types == {"T-24H", "T-1H"}
