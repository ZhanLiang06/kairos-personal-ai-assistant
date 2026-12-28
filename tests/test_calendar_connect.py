"""
Connecting a user's own Google Calendar, without ever talking to Google.

Google's side is replaced: the token exchange is a stand-in that returns
fixed credentials, and revocation is captured instead of sent. What is
tested is Kairos's side: the state check, where the token lands, and that
a lapsed or missing connection reads as "not connected".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from src.api import integrations
from src.auth.database import app_db
from src.auth.terms import TERMS_VERSION
from src.auth.users import get_user_by_email, invite
from src.userspace import UserScope

OWNER = "owner@example.com"
FRIEND = "friend@example.com"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KAIROS_OWNER_EMAIL", OWNER)
    monkeypatch.setenv("KAIROS_FRONTEND_URL", "http://localhost:5173")

    secrets_file = tmp_path / "web_client.json"
    secrets_file.write_text(json.dumps({"web": {
        "client_id": "test-client.apps.googleusercontent.com",
        "client_secret": "test-secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost:8000/api/integrations/google/callback"],
    }}))
    monkeypatch.setenv("GOOGLE_OAUTH_WEB_CLIENT_SECRETS_PATH", str(secrets_file))

    invite(FRIEND)

    from src.api import main

    test_client = TestClient(main.app, base_url="http://localhost:8000", follow_redirects=False)
    for email in (OWNER, FRIEND):
        as_user(monkeypatch, email)
        assert test_client.post("/api/me/terms", json={"version": TERMS_VERSION}).status_code == 200
    as_user(monkeypatch, OWNER)
    return test_client


def as_user(monkeypatch: pytest.MonkeyPatch, email: str) -> None:
    monkeypatch.setenv("KAIROS_DEV_USER_EMAIL", email)


def scope_of(email: str) -> UserScope:
    user = get_user_by_email(email)
    assert user is not None
    return UserScope(user.id)


class FakeCredentials:
    refresh_token = "refresh-123"

    def to_json(self) -> str:
        return json.dumps({"token": "access-123", "refresh_token": self.refresh_token})


class FakeFlow:
    """Stands in for google_auth_oauthlib's Flow during the token exchange."""

    exchanged: list[str] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.credentials = FakeCredentials()

    def fetch_token(self, code: str) -> None:
        FakeFlow.exchanged.append(code)


def start(client: TestClient) -> str:
    """Begin a connection and return the state Google would echo back."""
    response = client.get("/api/integrations/google/start")
    assert response.status_code == 200
    query = parse_qs(urlparse(response.json()["url"]).query)
    return query["state"][0]


def test_start_builds_a_pkce_consent_url(client):
    url = client.get("/api/integrations/google/start").json()["url"]
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.netloc == "accounts.google.com"
    assert query["redirect_uri"] == ["http://localhost:8000/api/integrations/google/callback"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["code_challenge_method"] == ["S256"]
    assert "code_challenge" in query
    assert query["scope"] == ["https://www.googleapis.com/auth/calendar.events"]


def test_callback_saves_the_token_in_the_users_own_folder(client, monkeypatch):
    state = start(client)
    monkeypatch.setattr(integrations, "_flow", lambda request, **kwargs: FakeFlow(**kwargs))

    response = client.get(f"/api/integrations/google/callback?state={state}&code=abc")

    assert response.status_code == 303
    assert response.headers["location"] == "http://localhost:5173/?calendar=connected"
    token = json.loads(scope_of(OWNER).google_token.read_text())
    assert token["refresh_token"] == "refresh-123"
    assert client.get("/api/me").json()["capabilities"]["calendar"] is True
    assert FakeFlow.exchanged[-1] == "abc"


def test_a_state_cannot_be_used_twice(client, monkeypatch):
    state = start(client)
    monkeypatch.setattr(integrations, "_flow", lambda request, **kwargs: FakeFlow(**kwargs))

    client.get(f"/api/integrations/google/callback?state={state}&code=abc")
    scope_of(OWNER).google_token.unlink()
    again = client.get(f"/api/integrations/google/callback?state={state}&code=abc")

    assert again.headers["location"].endswith("calendar=error")
    assert not scope_of(OWNER).google_token.exists()


def test_another_users_state_is_refused(client, monkeypatch):
    # The owner starts a connection; the link is finished in the friend's session.
    state = start(client)
    monkeypatch.setattr(integrations, "_flow", lambda request, **kwargs: FakeFlow(**kwargs))
    as_user(monkeypatch, FRIEND)

    response = client.get(f"/api/integrations/google/callback?state={state}&code=abc")

    assert response.headers["location"].endswith("calendar=error")
    assert not scope_of(FRIEND).google_token.exists()
    assert not scope_of(OWNER).google_token.exists()


def test_expired_state_is_refused(client, monkeypatch):
    state = start(client)
    with app_db() as connection:
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        connection.execute("UPDATE oauth_states SET expires_at = ? WHERE state = ?", (past, state))
    monkeypatch.setattr(integrations, "_flow", lambda request, **kwargs: FakeFlow(**kwargs))

    response = client.get(f"/api/integrations/google/callback?state={state}&code=abc")
    assert response.headers["location"].endswith("calendar=error")


def test_cancel_on_googles_screen_is_reported(client):
    state = start(client)
    response = client.get(f"/api/integrations/google/callback?state={state}&error=access_denied")
    assert response.headers["location"].endswith("calendar=denied")


def test_disconnect_revokes_and_forgets(client, monkeypatch):
    token_path = scope_of(OWNER).google_token
    token_path.write_text(json.dumps({"token": "a", "refresh_token": "r"}))
    revoked: list[dict] = []
    monkeypatch.setattr(integrations.requests, "post", lambda url, params, timeout: revoked.append(params))

    assert client.delete("/api/integrations/google").status_code == 204
    assert revoked == [{"token": "r"}]
    assert not token_path.exists()


def test_today_says_not_connected_instead_of_failing(client):
    response = client.get("/api/calendar/today")
    assert response.status_code == 200
    assert response.json()["connected"] is False
    assert response.json()["events"] == []


def test_a_refused_refresh_drops_the_token(client, monkeypatch):
    from google.auth.exceptions import RefreshError

    from src import google_calendar

    token_path = scope_of(OWNER).google_token
    token_path.write_text("{}")

    class ExpiredCredentials:
        expired = True
        refresh_token = "r"
        valid = False

        def refresh(self, request) -> None:
            raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(
        google_calendar.Credentials, "from_authorized_user_file", lambda path, scopes: ExpiredCredentials()
    )

    response = client.get("/api/calendar/today")
    assert response.json()["connected"] is False
    assert not token_path.exists()


def test_start_with_missing_client_file_is_a_clear_503(client, tmp_path, monkeypatch):
    # A bare 500 skips CORS, so the browser would only report "Load failed".
    monkeypatch.setenv("GOOGLE_OAUTH_WEB_CLIENT_SECRETS_PATH", str(tmp_path / "missing.json"))
    response = client.get("/api/integrations/google/start")
    assert response.status_code == 503
    assert "missing" in response.json()["detail"]
