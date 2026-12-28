"""
Read-only calendar endpoints for the web UI.

The agent reaches Google Calendar through tools that return prose. The
landing page needs the same events as data, so this router exposes a
narrow read-only view of them. There is deliberately no write path here:
creating, updating, and deleting events stays behind the agent, which
carries the confirmation rules described in the README.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.core.clock import DEFAULT_TIMEZONE, LOCAL_ZONE
from src.google_calendar import COLOR_ID_CATEGORY, CalendarNotConnected, GoogleCalendar

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


class CalendarEventResponse(BaseModel):
    title: str
    start: str | None
    end: str | None
    all_day: bool
    location: str | None
    category: str | None


class TodayResponse(BaseModel):
    date: str
    timezone: str
    # False when this user has not connected a calendar, or the connection
    # lapsed. The tile then offers to connect instead of showing a free day.
    connected: bool = True
    events: list[CalendarEventResponse]


def _local_time(value: dict) -> tuple[str | None, bool]:
    """Google sends either dateTime (timed) or date (all-day)."""
    if "dateTime" in value:
        moment = datetime.fromisoformat(value["dateTime"]).astimezone(LOCAL_ZONE)
        return moment.strftime("%H:%M"), False
    return None, True


def _to_response(item: dict) -> CalendarEventResponse:
    start, all_day = _local_time(item.get("start", {}))
    end, _ = _local_time(item.get("end", {}))

    return CalendarEventResponse(
        title=item.get("summary") or "Untitled event",
        start=start,
        end=end,
        all_day=all_day,
        location=item.get("location"),
        category=COLOR_ID_CATEGORY.get(item.get("colorId", "")),
    )


@router.get("/today", response_model=TodayResponse)
def today() -> TodayResponse:
    local_today = datetime.now(LOCAL_ZONE).date()
    start = datetime.combine(local_today, time.min, tzinfo=LOCAL_ZONE)
    end = start + timedelta(days=1)

    try:
        items = GoogleCalendar().list_events(start.isoformat(), end.isoformat())
    except CalendarNotConnected:
        return TodayResponse(
            date=local_today.isoformat(),
            timezone=DEFAULT_TIMEZONE,
            connected=False,
            events=[],
        )
    except Exception as exc:
        # The token can expire or the OAuth setup may never have been run.
        # Say which, rather than returning an empty day that looks free.
        raise HTTPException(status_code=502, detail=f"Calendar unavailable: {exc}") from exc

    return TodayResponse(
        date=local_today.isoformat(),
        timezone=DEFAULT_TIMEZONE,
        events=[_to_response(item) for item in items],
    )
