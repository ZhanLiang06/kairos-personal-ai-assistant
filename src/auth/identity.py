"""
Who a request says it comes from, before Kairos decides whether to let it in.

An `Identity` is what a login provider vouches for: "provider X says this
is subject Y, with email Z". It is not yet a Kairos account. `users.py`
turns it into one, or refuses.

Two providers exist today:

- Cloudflare Access, for every request that comes through the tunnel.
  Its signed token is the only thing trusted there.
- A development stand-in, `KAIROS_DEV_USER_EMAIL`, for running the app on
  this PC without Cloudflare in front.

The dev stand-in is decided by the `Host` header, not the client address.
`cloudflared` runs on this same PC and forwards to localhost, so tunnel
traffic also arrives from 127.0.0.1. Its `Host` is still the public API
name, which is what keeps it away from the stand-in.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from src.auth.cloudflare_access import (
    CLOUDFLARE_TOKEN_HEADER,
    CloudflareAccessError,
    verify_cloudflare_token,
)
from src.core.settings import get_settings

LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "[::1]", "::1"}


@dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    email: str


class IdentityError(Exception):
    """The request carried credentials, and they were not valid."""


def hostname(host_header: str) -> str:
    """`localhost:8000` -> `localhost`, keeping a bracketed IPv6 address whole."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]


def is_local_host(host_header: str | None) -> bool:
    return bool(host_header) and hostname(host_header) in LOCAL_HOSTNAMES


def resolve_identity(headers: Mapping[str, str]) -> Identity | None:
    """
    The identity a request carries, or None when it carries none.

    `headers` is keyed by lowercase header name. A token that is present but
    invalid raises `IdentityError` rather than falling through to the dev
    stand-in: a forged token must never be quietly replaced by a login.
    """
    token = headers.get(CLOUDFLARE_TOKEN_HEADER)
    if token:
        try:
            claims = verify_cloudflare_token(token)
        except CloudflareAccessError as error:
            raise IdentityError(str(error)) from error

        return Identity(
            provider="cloudflare_access",
            subject=claims["sub"],
            email=claims["email"].strip().lower(),
        )

    dev_email = get_settings().kairos_dev_user_email.lower()
    if dev_email and is_local_host(headers.get("host")):
        return Identity(provider="dev", subject=dev_email, email=dev_email)

    return None
