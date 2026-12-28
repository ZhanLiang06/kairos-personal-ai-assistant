"""The agent's calendar tools, against a stand-in for Google."""

import pytest
from pydantic import ValidationError

from src.tools import google_calendar as tools

TIMED = {
    "id": "a",
    "summary": "Dentist",
    "start": {"dateTime": "2026-08-17T09:00:00+08:00"},
    "end": {"dateTime": "2026-08-17T10:30:00+08:00"},
}
ALL_DAY = {"id": "b", "summary": "Trip", "start": {"date": "2026-08-18"}, "end": {"date": "2026-08-19"}}


class FakeCalendar:
    def __init__(self):
        self.events = {"a": TIMED, "b": ALL_DAY}
        self.sent = []
        self.searches = []

    def list_events(self, **search):
        self.searches.append(search)
        return list(self.events.values())

    def get_event(self, event_id):
        return self.events[event_id]

    def create_event(self, body):
        self.sent.append(body)
        return body

    def update_event(self, event_id, body):
        self.sent.append(body)
        return self.events[event_id] | body

    def delete_event(self, event_id):
        del self.events[event_id]


@pytest.fixture
def calendar(monkeypatch):
    fake = FakeCalendar()
    monkeypatch.setattr(tools, "GoogleCalendar", lambda: fake)
    return fake


def times(body):
    return body["start"].get("dateTime") or body["start"]["date"], body["end"].get("dateTime") or body["end"]["date"]


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, ("2026-08-31", "2026-09-01")),
        ({"start_time": "23:30"}, ("2026-08-31T23:30:00", "2026-09-01T00:30:00")),
        ({"start_time": "09:00", "end_time": "09:15"}, ("2026-08-31T09:00:00", "2026-08-31T09:15:00")),
        ({"start_time": "2026-08-31T09:00:00Z"}, ("2026-08-31T09:00:00", "2026-08-31T10:00:00")),
    ],
)
def test_the_times_of_a_new_event(calendar, fields, expected):
    result = tools.create_google_calendar_events.invoke(
        {"events": [{"title": "Call", "event_date": "2026-08-31", **fields}]}
    )
    assert result.startswith("Created Google Calendar event(s):\n[0] Call")
    assert times(calendar.sent[0]) == expected


def test_one_bad_event_does_not_stop_the_others(calendar):
    good = {"title": "Good", "event_date": "2026-08-31"}
    bad = {"title": "Bad", "event_date": "2026-08-31", "start_time": "10:00", "end_time": "09:00"}

    result = tools.create_google_calendar_events.invoke({"events": [bad, good]})

    assert "Created Google Calendar event(s):\n[1] Good" in result
    assert "Failed Google Calendar event(s):\n[0] Bad: The end time must be after the start time." in result


@pytest.mark.parametrize(
    ("event", "changes", "expected"),
    [
        (TIMED, {"new_event_date": "2026-08-20"}, ("2026-08-20T09:00:00", "2026-08-20T10:30:00")),
        (TIMED, {"new_start_time": "11:00"}, ("2026-08-17T11:00:00", "2026-08-17T12:00:00")),
        (TIMED, {"new_end_time": "09:30"}, ("2026-08-17T09:00:00", "2026-08-17T09:30:00")),
        (ALL_DAY, {"new_event_date": "2026-08-20"}, ("2026-08-20", "2026-08-21")),
        (ALL_DAY, {"new_start_time": "11:00"}, ("2026-08-18T11:00:00", "2026-08-18T12:00:00")),
    ],
)
def test_moving_an_event_keeps_what_was_not_changed(calendar, event, changes, expected):
    update = {"event_id": event["id"], "expected_title": event["summary"].upper(), **changes}
    tools.update_google_calendar_events.invoke({"updates": [update]})
    assert times(calendar.sent[0]) == expected


def test_renaming_sends_only_the_new_title(calendar):
    update = {"event_id": "a", "expected_title": "Dentist", "new_title": "Doctor"}
    tools.update_google_calendar_events.invoke({"updates": [update]})
    assert calendar.sent == [{"summary": "Doctor"}]


def test_a_stale_reference_changes_nothing(calendar):
    stale = {"event_id": "a", "expected_title": "Lunch"}

    updated = tools.update_google_calendar_events.invoke({"updates": [{**stale, "new_title": "x"}]})
    deleted = tools.delete_google_calendar_events.invoke({"delete_events": [stale], "confirmed_by_user": True})

    assert "did not match" in updated and "did not match" in deleted
    assert calendar.sent == [] and "a" in calendar.events


def test_deletions_and_batches_need_confirmation(calendar):
    reference = {"event_id": "a", "expected_title": "Dentist"}
    draft = {"title": "Call", "event_date": "2026-08-31"}

    for tool, arguments in [
        (tools.delete_google_calendar_events, {"delete_events": [reference]}),
        (tools.create_google_calendar_events, {"events": [draft] * 3}),
        (tools.update_google_calendar_events, {"updates": [{**reference, "new_title": "x"}] * 3}),
    ]:
        with pytest.raises(ValidationError, match="confirmation"):
            tool.invoke(arguments)
    assert calendar.sent == [] and "a" in calendar.events

    tools.delete_google_calendar_events.invoke({"delete_events": [reference], "confirmed_by_user": True})
    assert "a" not in calendar.events


def test_a_search_covers_malaysian_days(calendar):
    listed = tools.list_google_calendar_events.invoke({"time_min": "2026-08-17", "time_max": "2026-08-18"})

    assert calendar.searches[0]["time_min"] == "2026-08-17T00:00:00+08:00"
    assert calendar.searches[0]["time_max"] == "2026-08-18T00:00:00+08:00"
    assert "[1] Trip\nid: b\nwhen: all-day 2026-08-18" in listed


def test_no_connection_is_explained(signed_in_user):
    result = tools.list_google_calendar_events.invoke({})
    assert "not connected" in result
