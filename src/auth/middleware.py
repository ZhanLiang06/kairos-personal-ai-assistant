"""
The gate every request passes before reaching an endpoint.

It finds out who is calling, turns that into a Kairos account, and makes
the account the current user for the rest of the request. Requests that
fail stop here:

- 401 `not_authenticated`: no identity, or a token that did not verify.
- 403 `not_invited`: a real identity with no account and no invite.
- 403 `terms_not_accepted`: an account that has not accepted the current
  terms. Only reading `/api/me` and accepting the terms are allowed.

Written as plain ASGI rather than Starlette's `BaseHTTPMiddleware`. That
helper runs the endpoint in a separate task, which interferes with
streaming responses like `/chat/stream` and with context variables.

It must sit inside `CORSMiddleware`, so its 401 and 403 answers still
carry CORS headers. Without them the browser hides the status from the
frontend, which then cannot tell "not invited" from a network failure.
"""

import json
import logging

from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Receive, Scope, Send

from src.auth.context import acting_as
from src.auth.identity import IdentityError, resolve_identity
from src.auth.terms import TERMS_VERSION
from src.auth.users import resolve_user

logger = logging.getLogger(__name__)

PUBLIC_PATHS = {"/health"}

# Reachable before the terms are accepted: the frontend has to learn who is
# signed in and which terms version to show, and then record the acceptance.
TERMS_EXEMPT_PATHS = {"/api/me", "/api/me/terms"}


class AuthMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or scope["path"] in PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return

        headers = {
            name.decode("latin-1").lower(): value.decode("latin-1")
            for name, value in scope["headers"]
        }

        # Both calls can block: fetching Cloudflare's keys (about once an hour)
        # and reading the accounts database. Off the event loop, so one slow
        # login doesn't stall every other request.
        try:
            identity = await run_in_threadpool(resolve_identity, headers)
        except IdentityError as error:
            # %r, because the message can quote the token, line breaks included.
            logger.warning("Rejected login: %r", str(error))
            await _deny(send, 401, "not_authenticated")
            return

        if identity is None:
            await _deny(send, 401, "not_authenticated")
            return

        user = await run_in_threadpool(resolve_user, identity)
        if user is None:
            await _deny(send, 403, "not_invited")
            return

        if user.terms_version != TERMS_VERSION and scope["path"] not in TERMS_EXEMPT_PATHS:
            await _deny(send, 403, "terms_not_accepted")
            return

        with acting_as(user):
            await self.app(scope, receive, send)


async def _deny(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})
