"""The agent's calendar tools. Google itself is reached through `src.google_calendar`."""

from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator, model_validator

from src.core.clock import DEFAULT_TIMEZONE, LOCAL_ZONE, utc_now
from src.google_calendar import CATEGORY_COLOR_ID, GoogleCalendar

CalendarCategory = Literal[
    "career",
    "learning",
    "personal",
    "finance",
    "health",
    "travel",
    "important",
]


class CalendarEventDraft(BaseModel):
    title: str = Field(description="Event title.")
    event_date: str = Field(description="Event date in YYYY-MM-DD format.")
    start_time: str | None = Field(
        default=None,
        description="Start time in HH:MM 24-hour format or ISO datetime. Omit for an all-day event.",
    )
    end_time: str | None = Field(
        default=None,
        description="End time in HH:MM 24-hour format or ISO datetime. If omitted with start_time, defaults to 1 hour.",
    )
    timezone: str = Field(default=DEFAULT_TIMEZONE)
    category: CalendarCategory = Field(default="important")
    description: str | None = None
    location: str | None = None

    @field_validator("title", "event_date", "timezone")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Field cannot be blank.")
        return value.strip()


class CreateGoogleCalendarEventsInput(BaseModel):
    events: list[CalendarEventDraft] = Field(
        description="One or more Google Calendar events to create."
    )
    confirmed_by_user: bool = Field(
        default=False,
        description="Required when creating 3 or more events in one tool call.",
    )

    @model_validator(mode="after")
    def validate_batch_confirmation(self):
        if len(self.events) == 0:
            raise ValueError("At least one event is required.")
        if len(self.events) >= 3 and not self.confirmed_by_user:
            raise ValueError("Creating 3 or more calendar events requires explicit user confirmation.")
        return self


class ListGoogleCalendarEventsInput(BaseModel):
    time_min: str | None = Field(
        default=None,
        description="Lower time bound as YYYY-MM-DD or ISO datetime. Defaults to now.",
    )
    time_max: str | None = Field(
        default=None,
        description="Upper time bound as YYYY-MM-DD or ISO datetime. Optional.",
    )
    query: str | None = Field(
        default=None,
        description="Free-text search query for matching calendar events.",
    )
    max_results: int = Field(
        default=10,
        ge=1,
        le=10,
        description="Maximum events to return.",
    )


# Names an event twice, so a stale id cannot change the wrong one. A comment, not
# a docstring: the model is sent the docstrings of these classes.
class CalendarEventReference(BaseModel):
    event_id: str = Field(description="Google Calendar event ID from latest list_google_calendar_events result.")
    expected_title: str = Field(description="Current event title from latest list_google_calendar_events result.")

    @field_validator("event_id", "expected_title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Field cannot be blank.")
        return value.strip()


class UpdateGoogleCalendarEventPatch(CalendarEventReference):
    new_title: str | None = None
    new_event_date: str | None = Field(
        default=None,
        description="New event date in YYYY-MM-DD format.",
    )
    new_start_time: str | None = Field(
        default=None,
        description="New start time in HH:MM 24-hour format or ISO datetime. Omit with new_event_date to keep all-day events all-day or keep timed events at their current start time.",
    )
    new_end_time: str | None = Field(
        default=None,
        description="New end time in HH:MM 24-hour format or ISO datetime. If omitted with new_start_time, defaults to 1 hour.",
    )
    new_timezone: str = Field(default=DEFAULT_TIMEZONE)
    new_category: CalendarCategory | None = None
    new_description: str | None = None
    new_location: str | None = None


class UpdateGoogleCalendarEventsInput(BaseModel):
    updates: list[UpdateGoogleCalendarEventPatch]
    confirmed_by_user: bool = Field(
        default=False,
        description="Required when updating 3 or more events in one tool call.",
    )

    @model_validator(mode="after")
    def validate_update_confirmation(self):
        if len(self.updates) == 0:
            raise ValueError("At least one update is required.")
        if len(self.updates) >= 3 and not self.confirmed_by_user:
            raise ValueError("Updating 3 or more calendar events requires explicit user confirmation.")
        return self


class DeleteGoogleCalendarEventsInput(BaseModel):
    delete_events: list[CalendarEventReference]
    confirmed_by_user: bool = Field(
        default=False,
        description="Required for all Google Calendar deletions.",
    )

    @model_validator(mode="after")
    def validate_delete_confirmation(self):
        if len(self.delete_events) == 0:
            raise ValueError("At least one event is required.")
        if not self.confirmed_by_user:
            raise ValueError("Deleting calendar events requires explicit user confirmation.")
        return self


# --- Event times ----------------------------------------------------


def _parse_time(value: str) -> time:
    """Read `HH:MM`, or the wall-clock time of a full ISO date-time."""
    cleaned = value.strip().replace("Z", "+00:00")
    if "T" in cleaned:
        return datetime.fromisoformat(cleaned).time()
    return time.fromisoformat(cleaned)


def _day_start(value: str) -> str:
    """A search bound for Google: a plain date means the start of that day here."""
    cleaned = value.strip()
    if "T" in cleaned:
        return cleaned
    return datetime.combine(date.fromisoformat(cleaned), time.min, tzinfo=LOCAL_ZONE).isoformat()


def _all_day(day: date) -> dict[str, Any]:
    return {
        "start": {"date": day.isoformat()},
        "end": {"date": (day + timedelta(days=1)).isoformat()},
    }


def _timed(day: date, start_time: time, end_time: time | None, timezone: str) -> dict[str, Any]:
    """Without an end time the event lasts an hour."""
    start = datetime.combine(day, start_time)
    end = datetime.combine(day, end_time) if end_time is not None else start + timedelta(hours=1)
    if end <= start:
        raise ValueError("The end time must be after the start time.")

    return {
        "start": {"dateTime": start.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": timezone},
    }


# --- What is sent to Google -----------------------------------------


def _new_event_body(event: CalendarEventDraft) -> dict[str, Any]:
    body: dict[str, Any] = {
        "summary": event.title,
        "colorId": CATEGORY_COLOR_ID[event.category],
    }
    if event.description:
        body["description"] = event.description
    if event.location:
        body["location"] = event.location

    day = date.fromisoformat(event.event_date)
    if event.start_time is None:
        return body | _all_day(day)

    end_time = _parse_time(event.end_time) if event.end_time is not None else None
    return body | _timed(day, _parse_time(event.start_time), end_time, event.timezone)


def _changed_event_body(current: dict[str, Any], update: UpdateGoogleCalendarEventPatch) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if update.new_title is not None:
        body["summary"] = update.new_title
    if update.new_category is not None:
        body["colorId"] = CATEGORY_COLOR_ID[update.new_category]
    if update.new_description is not None:
        body["description"] = update.new_description
    if update.new_location is not None:
        body["location"] = update.new_location

    if update.new_event_date or update.new_start_time is not None or update.new_end_time is not None:
        body |= _changed_times(current, update)

    return body


def _changed_times(current: dict[str, Any], update: UpdateGoogleCalendarEventPatch) -> dict[str, Any]:
    """The new start and end, keeping whatever the update leaves out."""
    current_start = current["start"]
    is_all_day = "date" in current_start
    start = datetime.fromisoformat(current_start["date"] if is_all_day else current_start["dateTime"])

    day = date.fromisoformat(update.new_event_date) if update.new_event_date else start.date()
    new_start = _parse_time(update.new_start_time) if update.new_start_time is not None else None
    new_end = _parse_time(update.new_end_time) if update.new_end_time is not None else None

    if is_all_day and new_start is None:
        if new_end is not None:
            raise ValueError("new_end_time cannot be set without new_start_time for an all-day event.")
        return _all_day(day)

    if new_start is None:
        new_start = start.time()
        if new_end is None:
            new_end = datetime.fromisoformat(current["end"]["dateTime"]).time()

    return _timed(day, new_start, new_end, update.new_timezone)


# --- What the agent reads back --------------------------------------


def _event_details(index: int, event: dict[str, Any]) -> str:
    start = event.get("start", {})
    end = event.get("end", {})
    if "date" in start:
        when = f"all-day {start['date']}"
    else:
        when = f"{start.get('dateTime')} -> {end.get('dateTime')}"

    return (
        f"[{index}] {event.get('summary', '(no title)')}\n"
        f"id: {event.get('id', '')}\n"
        f"when: {when}\n"
        f"colorId: {event.get('colorId', 'default')}\n"
        f"link: {event.get('htmlLink', '')}"
    )


def _outcome(done_heading: str, done: list[str], failed_heading: str, failed: list[str]) -> str:
    """One event failing does not stop the others, so a result can hold both lists."""
    parts = []
    if done:
        parts.append(f"{done_heading}:\n" + "\n".join(done))
    if failed:
        parts.append(f"{failed_heading}:\n" + "\n".join(failed))
    return "\n\n".join(parts)


def _expected_event(calendar: GoogleCalendar, reference: CalendarEventReference) -> dict[str, Any]:
    """The event a reference names, refused if its title is not the expected one."""
    event = calendar.get_event(reference.event_id)
    title = event.get("summary", "")
    if reference.expected_title.strip().lower() != title.strip().lower():
        raise ValueError(
            f"expected title did not match current title '{title}'. List events again before retrying."
        )
    return event


# --- Tools ----------------------------------------------------------
#
# The input models refuse an unconfirmed batch or deletion before a tool runs,
# so `confirmed_by_user` is not checked again below.


@tool("create_google_calendar_events", args_schema=CreateGoogleCalendarEventsInput)
def create_google_calendar_events(
    events: list[CalendarEventDraft],
    confirmed_by_user: bool = False,
) -> str:
    """
    Create one or more Google Calendar events.

    Rules:
    - One or two events can be created without confirmation.
    - Three or more events require confirmed_by_user=True.
    """
    try:
        calendar = GoogleCalendar()
    except Exception as exc:
        return f"Could not connect to Google Calendar: {exc}"

    created: list[str] = []
    failed: list[str] = []

    for i, draft in enumerate(events):
        try:
            event = calendar.create_event(_new_event_body(draft))
            created.append(f"[{i}] {event.get('summary', draft.title)} - {event.get('htmlLink', '')}")
        except Exception as exc:
            failed.append(f"[{i}] {draft.title}: {exc}")

    return _outcome(
        "Created Google Calendar event(s)", created,
        "Failed Google Calendar event(s)", failed,
    )


@tool("list_google_calendar_events", args_schema=ListGoogleCalendarEventsInput)
def list_google_calendar_events(
    time_min: str | None = None,
    time_max: str | None = None,
    query: str | None = None,
    max_results: int = 10,
) -> str:
    """
    List upcoming Google Calendar events.

    Use this before updating or deleting calendar events so the agent has
    a fresh event_id and expected title.
    """
    try:
        events = GoogleCalendar().list_events(
            time_min=_day_start(time_min) if time_min is not None else utc_now(),
            time_max=_day_start(time_max) if time_max is not None else None,
            query=query or None,
            max_results=max_results,
        )
    except Exception as exc:
        return f"Could not list Google Calendar events: {exc}"

    if not events:
        return "No matching Google Calendar events found."

    return "Google Calendar events:\n\n" + "\n\n".join(
        _event_details(i, event) for i, event in enumerate(events)
    )


@tool("update_google_calendar_events", args_schema=UpdateGoogleCalendarEventsInput)
def update_google_calendar_events(
    updates: list[UpdateGoogleCalendarEventPatch],
    confirmed_by_user: bool = False,
) -> str:
    """
    Update one or more Google Calendar events smart.
    - Must use event_id + expected_title from a fresh list_google_calendar_events result.
    - Updating 1 or 2 events does not require confirmation.
    - Updating 3 or more events requires confirmed_by_user=True.
    """
    try:
        calendar = GoogleCalendar()
    except Exception as exc:
        return f"Could not connect to Google Calendar: {exc}"

    updated: list[str] = []
    failed: list[str] = []

    for i, update in enumerate(updates):
        try:
            current = _expected_event(calendar, update)
            body = _changed_event_body(current, update)
            if not body:
                raise ValueError("no update fields were provided.")

            event = calendar.update_event(update.event_id, body)
            updated.append(f"[{i}] {event.get('summary', update.expected_title)} - {event.get('htmlLink', '')}")
        except Exception as exc:
            failed.append(f"[{i}] {update.expected_title}: {exc}")

    return _outcome(
        "Updated Google Calendar event(s)", updated,
        "Failed Google Calendar update(s)", failed,
    )


@tool("delete_google_calendar_events", args_schema=DeleteGoogleCalendarEventsInput)
def delete_google_calendar_events(
    delete_events: list[CalendarEventReference],
    confirmed_by_user: bool = False,
) -> str:
    """
    Delete one or more Google Calendar events.

    Rules:
    - Must use event_id + expected_title from a fresh list_google_calendar_events result.
    - All deletions require confirmed_by_user=True.
    """
    try:
        calendar = GoogleCalendar()
    except Exception as exc:
        return f"Could not connect to Google Calendar: {exc}"

    deleted: list[str] = []
    failed: list[str] = []

    for i, reference in enumerate(delete_events):
        try:
            event = _expected_event(calendar, reference)
            calendar.delete_event(reference.event_id)
            deleted.append(f"[{i}] {event.get('summary', '')}")
        except Exception as exc:
            failed.append(f"[{i}] {reference.expected_title}: {exc}")

    return _outcome(
        "Deleted Google Calendar event(s)", deleted,
        "Failed Google Calendar deletion(s)", failed,
    )
