"""The calling user's Google Calendar: the stored connection, and calls to Google."""

from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from src.core.settings import get_settings
from src.userspace import current_scope

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

# Google stores a colour on an event, not a category, so Kairos gives each
# category its own.
CATEGORY_COLOR_ID: dict[str, str] = {
    "career": "9",     # blue
    "learning": "3",   # purple
    "personal": "7",   # cyan
    "finance": "5",    # yellow
    "health": "10",    # green
    "travel": "11",    # red
    "important": "6",  # orange
}
COLOR_ID_CATEGORY = {color_id: category for category, color_id in CATEGORY_COLOR_ID.items()}


class CalendarNotConnected(RuntimeError):
    """The calling user has no working Google Calendar connection."""


RECONNECT_MESSAGE = (
    "Google Calendar is not connected. "
    "Connect it from the calendar tile on the Kairos home page."
)


def _load_credentials() -> Credentials:
    """The calling user's Google credentials, refreshed if they have expired."""
    token_path = current_scope().google_token
    if not token_path.exists():
        raise CalendarNotConnected(RECONNECT_MESSAGE)

    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as error:
            # Google refused the refresh token: the user revoked access, or it
            # expired (after 7 days while the Google app is in Testing). The
            # token is useless now, so drop it and let the user reconnect.
            token_path.unlink(missing_ok=True)
            raise CalendarNotConnected(
                "The Google Calendar connection has expired or was revoked. "
                "Reconnect it from the calendar tile on the Kairos home page."
            ) from error

        token_path.write_text(creds.to_json(), encoding="utf-8")

    if not creds.valid:
        raise CalendarNotConnected(RECONNECT_MESSAGE)

    return creds


class GoogleCalendar:
    """
    The calling user's calendar. Events go in and out as Google's own JSON.

    Creating one raises `CalendarNotConnected` when there is no connection.
    """

    def __init__(self) -> None:
        self._events = build("calendar", "v3", credentials=_load_credentials()).events()
        self._calendar_id = get_settings().google_calendar_id

    def list_events(
        self,
        time_min: str,
        time_max: str | None = None,
        query: str | None = None,
        max_results: int = 20,
    ) -> list[dict[str, Any]]:
        """Events between two RFC 3339 times, earliest first."""
        # The Google client leaves out an argument that is None.
        request = self._events.list(
            calendarId=self._calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            q=query,
            maxResults=max_results,
            singleEvents=True,
            orderBy="startTime",
        )
        return request.execute().get("items", [])

    def get_event(self, event_id: str) -> dict[str, Any]:
        return self._events.get(calendarId=self._calendar_id, eventId=event_id).execute()

    def create_event(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._events.insert(calendarId=self._calendar_id, body=body).execute()

    def update_event(self, event_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._events.patch(calendarId=self._calendar_id, eventId=event_id, body=body).execute()

    def delete_event(self, event_id: str) -> None:
        self._events.delete(calendarId=self._calendar_id, eventId=event_id).execute()
