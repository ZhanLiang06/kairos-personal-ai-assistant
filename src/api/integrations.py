"""
Connecting each user's own Google Calendar, through Google's consent screen.

The flow, OAuth 2.0 with PKCE:

1. `GET /api/integrations/google/start`: Kairos makes a one-time `state`
   and a PKCE secret, stores both against the user, and returns Google's
   consent URL. The frontend sends the browser there.
2. The user clicks Allow. Google sends the browser back to `/callback` with
   a short-lived `code` and the same `state`.
3. `/callback` checks the state belongs to this user and has not expired,
   exchanges the code (plus the PKCE secret) for tokens, saves them in the
   user's folder, and sends the browser back to the frontend.

`state` stops someone from finishing *their* Google connection inside
another person's Kairos account. PKCE makes a leaked `code` useless
without the secret, which never leaves this server.

`DELETE /api/integrations/google` revokes the token at Google and deletes
it, so Kairos also disappears from the user's Google third-party access list.

Settings:

- `GOOGLE_OAUTH_WEB_CLIENT_SECRETS_PATH`: the JSON of a *Web application*
  OAuth client. The redirect URIs registered on it must include this
  server's `/api/integrations/google/callback`.
- `KAIROS_FRONTEND_URL`, optional: where to send the browser afterwards.
- `GOOGLE_OAUTH_REDIRECT_URI`, optional: overrides the callback URL worked
  out from the request.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from pydantic import BaseModel

from src.auth.context import current_user
from src.auth.identity import is_local_host
from src.auth.users import app_db
from src.core.settings import DEFAULT_FRONTEND_URL, get_settings
from src.tools.google_calendar import SCOPES
from src.userspace import current_scope

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrations/google", tags=["integrations"])

PROVIDER = "google_calendar"
STATE_LIFETIME = timedelta(minutes=10)
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CALLBACK_PATH = "/api/integrations/google/callback"


class StartResponse(BaseModel):
    url: str


def _client_secrets_path() -> str:
    path = get_settings().google_oauth_web_client_secrets_path
    if not path:
        raise HTTPException(status_code=503, detail="Google Calendar connection is not configured.")
    if not Path(path).is_file():
        # Without this check a wrong path is a bare 500, which skips the CORS
        # middleware, so the browser only ever sees "Load failed".
        logger.warning("Google OAuth client file not found: %s", path)
        raise HTTPException(
            status_code=503,
            detail="Google Calendar connection is misconfigured: the OAuth client file is missing.",
        )
    return path


def _redirect_uri(request: Request) -> str:
    configured = get_settings().google_oauth_redirect_uri
    if configured:
        return configured

    # Behind the tunnel uvicorn sees plain http, so the scheme can't be read
    # from the request: anything that isn't this PC is served over https.
    host = request.headers.get("host", "")
    scheme = "http" if is_local_host(host) else "https"
    return f"{scheme}://{host}{CALLBACK_PATH}"


def _frontend_url(request: Request) -> str:
    configured = get_settings().kairos_frontend_url
    if configured:
        return configured.rstrip("/")
    if is_local_host(request.headers.get("host")):
        return "http://localhost:5173"
    return DEFAULT_FRONTEND_URL


def _flow(request: Request, **kwargs) -> Flow:
    return Flow.from_client_secrets_file(
        _client_secrets_path(),
        scopes=SCOPES,
        redirect_uri=_redirect_uri(request),
        **kwargs,
    )


@router.get("/start", response_model=StartResponse)
def start(request: Request) -> StartResponse:
    flow = _flow(request, autogenerate_code_verifier=True)
    state = secrets.token_urlsafe(32)

    url, _ = flow.authorization_url(
        state=state,
        # A refresh token, so the connection outlives the one-hour access token.
        access_type="offline",
        # Google only issues a refresh token on first consent unless asked
        # again; a reconnect needs a fresh one.
        prompt="consent",
        include_granted_scopes="true",
    )

    now = datetime.now(UTC)
    with app_db() as connection:
        # Old unfinished attempts are useless; clear them on the way.
        connection.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now.isoformat(),))
        connection.execute(
            """
            INSERT INTO oauth_states (state, user_id, provider, code_verifier, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (state, current_user().id, PROVIDER, flow.code_verifier, (now + STATE_LIFETIME).isoformat()),
        )

    return StartResponse(url=url)


def _take_state(state: str) -> str | None:
    """The PKCE secret for a state this user started, used up on read."""
    with app_db() as connection:
        row = connection.execute(
            "SELECT * FROM oauth_states WHERE state = ? AND provider = ?",
            (state, PROVIDER),
        ).fetchone()
        connection.execute("DELETE FROM oauth_states WHERE state = ?", (state,))

    if row is None or row["user_id"] != current_user().id:
        return None
    if datetime.fromisoformat(row["expires_at"]) < datetime.now(UTC):
        return None
    return row["code_verifier"]


@router.get("/callback")
def callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    frontend = _frontend_url(request)

    def back(outcome: str) -> RedirectResponse:
        return RedirectResponse(f"{frontend}/?calendar={outcome}", status_code=303)

    code_verifier = _take_state(state) if state else None
    if code_verifier is None:
        return back("error")
    if error or not code:
        # The user clicked Cancel, or Google refused.
        return back("denied")

    try:
        flow = _flow(request, state=state, code_verifier=code_verifier)
        flow.fetch_token(code=code)
    except Exception as exc:
        logger.warning("Google token exchange failed: %s: %s", type(exc).__name__, exc)
        return back("error")

    credentials = flow.credentials
    if not credentials.refresh_token:
        return back("error")

    token_path = current_scope().google_token
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    return back("connected")


@router.delete("", status_code=204)
def disconnect() -> None:
    token_path = current_scope().google_token
    if not token_path.exists():
        return

    try:
        stored = json.loads(token_path.read_text(encoding="utf-8"))
        token = stored.get("refresh_token") or stored.get("token")
        if token:
            # Revoking the refresh token also ends its access tokens.
            requests.post(REVOKE_URL, params={"token": token}, timeout=10)
    except (OSError, ValueError, requests.RequestException) as exc:
        # Still delete locally: the user asked Kairos to forget the calendar,
        # and they can remove it on Google's side themselves.
        logger.warning("Google token revoke failed: %s", type(exc).__name__)

    token_path.unlink(missing_ok=True)
