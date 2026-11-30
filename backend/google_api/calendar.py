from .credentials import credentials_for
from googleapiclient.discovery import build
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import re
import logging
from typing import Dict, Any
from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleCalendar:
    def __init__(self, token: UserToken):
        creds = credentials_for(token)
        self.service = build('calendar', 'v3', credentials=creds)

    @staticmethod
    def normalize_event(entities):
        data = dict(entities)
        zone = ZoneInfo(data.get("timezone", "UTC"))
        today = datetime.now(zone).date()
        date = str(data.get("date", "")).strip().lower()
        weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        if date in {"today", "tomorrow"}:
            date = (today + timedelta(days=int(date == "tomorrow"))).isoformat()
        elif date.removeprefix("next ") in weekdays:
            days = (weekdays.index(date.removeprefix("next ")) - today.weekday()) % 7
            date = (today + timedelta(days=days or 7)).isoformat()
        time = str(data.get("time", "")).strip().lower()
        time = {"noon": "12:00", "midnight": "00:00"}.get(time, time)
        match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?", time)
        if not match:
            raise ValueError("Specify a valid event time")
        hour, minute, second, period = match.groups()
        hour = int(hour)
        if period:
            if not 1 <= hour <= 12:
                raise ValueError("Invalid 12-hour time")
            hour = hour % 12 + 12 * (period == "pm")
        start = datetime.fromisoformat(f"{date}T{hour:02}:{minute or '00'}:{second or '00'}")
        if start.replace(tzinfo=zone, fold=0).utcoffset() != start.replace(tzinfo=zone, fold=1).utcoffset():
            raise ValueError("Choose a time outside the daylight-saving clock change")
        if data.get("reminder_minutes") is not None:
            minutes = int(data["reminder_minutes"])
            if not 0 <= minutes <= 40320:
                raise ValueError("Reminder must be between 0 and 40320 minutes")
            data["reminder_minutes"] = minutes
        duration = int(data.get("duration_minutes", 60))
        if not 1 <= duration <= 10080 or not data.get("title"):
            raise ValueError("Specify a title and duration between 1 and 10080 minutes")
        data.update(date=start.date().isoformat(), time=start.time().isoformat(),
                    timezone=zone.key, duration_minutes=duration)
        return data

    def create_event(self, entities: Dict[str, Any]):
        try:
            data = self.normalize_event(entities)
            title = data["title"]
            description = data.get("description")
            attendees = data.get("attendees", [])
            reminder_minutes = data.get("reminder_minutes")
            zone = ZoneInfo(data["timezone"])
            start_dt = datetime.fromisoformat(f"{data['date']}T{data['time']}").replace(tzinfo=zone)
            end_dt = (start_dt.astimezone(timezone.utc) + timedelta(minutes=data["duration_minutes"])).astimezone(zone)
            event_body = {
                'summary': title,
                'description': description,
                'start': {'dateTime': start_dt.isoformat(), 'timeZone': zone.key},
                'end': {'dateTime': end_dt.isoformat(), 'timeZone': zone.key},
            }
            if attendees:
                event_body['attendees'] = [{'email': a} for a in attendees if isinstance(a, str)]

            if reminder_minutes is not None:
                event_body["reminders"] = {"useDefault": False, "overrides": [
                    {"method": "popup", "minutes": reminder_minutes}
                ]}

            created = self.service.events().insert(calendarId='primary', body=event_body).execute()
            # normalize for reply
            return {
                'success': True,
                'event': {
                    'id': created.get('id'),
                    'summary': created.get('summary'),
                    'start': created.get('start', {}).get('dateTime') or created.get('start', {}).get('date'),
                    'end': created.get('end', {}).get('dateTime') or created.get('end', {}).get('date'),
                    'htmlLink': created.get('htmlLink')
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def list_events(self, max_results: int = 30) -> list:
        """
        Fetch upcoming calendar events for RAG indexing.
        Returns a list of raw event dicts from the Google Calendar API.
        """
        try:
            now = datetime.now(timezone.utc).isoformat()
            result = (
                self.service.events()
                .list(
                    calendarId='primary',
                    timeMin=now,
                    maxResults=max_results,
                    singleEvents=True,
                    orderBy='startTime',
                )
                .execute()
            )
            return result.get('items', [])
        except Exception as exc:
            raise RuntimeError("Calendar sync failed") from exc
