from datetime import datetime, timedelta
from unittest.mock import MagicMock
import pytest
from backend.google_api.calendar import GoogleCalendar


def test_local_noon_duration_and_zero_reminder():
    calendar = object.__new__(GoogleCalendar)
    calendar.service = MagicMock()
    calendar.create_event(
        {
            "title": "Standup",
            "date": "2026-11-30",
            "time": "noon",
            "timezone": "Asia/Kolkata",
            "duration_minutes": 15,
            "reminder_minutes": 0,
        }
    )
    body = calendar.service.events.return_value.insert.call_args.kwargs["body"]
    assert body["start"] == {"dateTime": "2026-11-30T12:00:00+05:30", "timeZone": "Asia/Kolkata"}
    assert datetime.fromisoformat(body["end"]["dateTime"]) - datetime.fromisoformat(
        body["start"]["dateTime"]
    ) == timedelta(minutes=15)
    assert body["reminders"]["overrides"][0]["minutes"] == 0


def test_weekday_and_invalid_time():
    event = {"title": "Call", "date": "next Monday", "time": "3pm"}
    assert datetime.fromisoformat(GoogleCalendar.normalize_event(event)["date"]).weekday() == 0
    with pytest.raises(ValueError):
        GoogleCalendar.normalize_event({**event, "time": "later"})
