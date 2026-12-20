"""
Checks the token Cloudflare Access attaches to every request it lets through.

Cloudflare sends two headers. `Cf-Access-Authenticated-User-Email` is plain
text, and anything that reached port 8000 by another route could set it.
`Cf-Access-Jwt-Assertion` is a JWT signed with a key only Cloudflare holds,
so it is the one trusted here.

The check, done by PyJWT:

- the signature matches one of Cloudflare's public keys, fetched from
  `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs` and cached;
- the token has not expired;
- the audience is this application's AUD tag, so a token issued for a
  different Access application is refused;
- the issuer is this team's domain.

Settings, from the Access application in the Cloudflare dashboard:

- `CF_ACCESS_TEAM_DOMAIN`, for example `myteam.cloudflareaccess.com`
- `CF_ACCESS_AUD`, the application's "Application Audience (AUD) Tag"
"""

import os
from functools import lru_cache
from typing import Any

import jwt

CLOUDFLARE_TOKEN_HEADER = "cf-access-jwt-assertion"


class CloudflareAccessError(Exception):
    """The token is missing a setting, malformed, expired or not Cloudflare's."""


def _settings() -> tuple[str, str]:
    team_domain = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "").strip()
    audience = os.environ.get("CF_ACCESS_AUD", "").strip()
    if not team_domain or not audience:
        raise CloudflareAccessError(
            "CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD must be set to accept Cloudflare logins."
        )

    team_domain = team_domain.removeprefix("https://").rstrip("/")
    return team_domain, audience


@lru_cache(maxsize=4)
def _key_client(certs_url: str) -> jwt.PyJWKClient:
    # One client per URL, so its key cache survives between requests.
    return jwt.PyJWKClient(certs_url, cache_keys=True, lifespan=3600)


def verify_cloudflare_token(token: str) -> dict[str, Any]:
    """Return the token's claims, or raise `CloudflareAccessError`."""
    team_domain, audience = _settings()
    issuer = f"https://{team_domain}"

    try:
        signing_key = _key_client(f"{issuer}/cdn-cgi/access/certs").get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as error:
        raise CloudflareAccessError(f"Cloudflare token rejected: {error}") from error

    # Service tokens (machine logins) have no email. Kairos accounts are people.
    if not claims.get("email") or not claims.get("sub"):
        raise CloudflareAccessError("Cloudflare token has no user email.")

    return claims
