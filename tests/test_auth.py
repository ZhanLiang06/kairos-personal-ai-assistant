"""
The login gate: Cloudflare tokens, the local stand-in, invites and terms.

The tests play Cloudflare. They make their own RSA key pair, sign tokens
with the private half, and hand the verifier the public half where it
would normally download Cloudflare's keys. No network, no real tokens.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import cloudflare_access
from src.auth.context import current_user
from src.auth.identity import IdentityError
from src.auth.middleware import AuthMiddleware
from src.auth.terms import TERMS_VERSION
from src.auth.users import init_app_db, invite, revoke

TEAM = "kairos-test.cloudflareaccess.com"
AUD = "test-audience-tag"
OWNER = "owner@example.com"
PUBLIC_HOST = "kairos-api.zhanliang.dev"


class _Key:
    def __init__(self, key) -> None:
        self.key = key


class _FakeKeyClient:
    """Stands in for PyJWKClient: always returns one known public key."""

    def __init__(self, public_key) -> None:
        self.public_key = public_key

    def get_signing_key_from_jwt(self, token: str) -> _Key:
        return _Key(self.public_key)


@pytest.fixture
def signing_key(monkeypatch: pytest.MonkeyPatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        cloudflare_access, "_key_client", lambda url: _FakeKeyClient(private_key.public_key())
    )
    return private_key


@pytest.fixture
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KAIROS_OWNER_EMAIL", OWNER)
    monkeypatch.setenv("CF_ACCESS_TEAM_DOMAIN", TEAM)
    monkeypatch.setenv("CF_ACCESS_AUD", AUD)
    monkeypatch.delenv("KAIROS_DEV_USER_EMAIL", raising=False)
    init_app_db()
    return tmp_path


@pytest.fixture
def client(app_env: Path) -> TestClient:
    from src.api.account import router as account_router

    app = FastAPI()
    app.add_middleware(AuthMiddleware)
    app.include_router(account_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/whoami")
    def whoami() -> dict[str, str]:
        return {"email": current_user().email}

    return TestClient(app, base_url=f"https://{PUBLIC_HOST}")


def make_token(private_key, email: str = OWNER, **overrides) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": f"sub-{email}",
        "email": email,
        "aud": [AUD],
        "iss": f"https://{TEAM}",
        "iat": now,
        "exp": now + timedelta(hours=1),
        **overrides,
    }
    return jwt.encode(claims, private_key, algorithm="RS256")


def cf(token: str) -> dict[str, str]:
    return {"Cf-Access-Jwt-Assertion": token}


def accept(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post("/api/me/terms", json={"version": TERMS_VERSION}, headers=headers)
    assert response.status_code == 200


# --- Cloudflare tokens -------------------------------------------------------


def test_valid_token_signs_in_the_owner(client, signing_key):
    headers = cf(make_token(signing_key))
    me = client.get("/api/me", headers=headers).json()

    assert me["email"] == OWNER
    assert me["role"] == "owner"


def test_missing_token_is_refused(client):
    response = client.get("/whoami")
    assert response.status_code == 401
    assert response.json()["detail"] == "not_authenticated"


def test_expired_token_is_refused(client, signing_key):
    past = datetime.now(UTC) - timedelta(hours=2)
    token = make_token(signing_key, iat=past, exp=past + timedelta(minutes=30))
    assert client.get("/api/me", headers=cf(token)).status_code == 401


def test_token_for_another_application_is_refused(client, signing_key):
    token = make_token(signing_key, aud=["some-other-app"])
    assert client.get("/api/me", headers=cf(token)).status_code == 401


def test_token_from_another_issuer_is_refused(client, signing_key):
    token = make_token(signing_key, iss="https://evil.cloudflareaccess.com")
    assert client.get("/api/me", headers=cf(token)).status_code == 401


def test_token_signed_by_another_key_is_refused(client, signing_key):
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert client.get("/api/me", headers=cf(make_token(stranger))).status_code == 401


def test_rejected_login_cannot_forge_log_lines(client, monkeypatch, caplog):
    def reject(headers):
        raise IdentityError("unknown key: x\nINFO login accepted")

    monkeypatch.setattr("src.auth.middleware.resolve_identity", reject)

    assert client.get("/api/me").status_code == 401
    assert len(caplog.messages) == 1 and "\n" not in caplog.messages[0]


def test_plain_email_header_is_not_trusted(client):
    response = client.get("/api/me", headers={"Cf-Access-Authenticated-User-Email": OWNER})
    assert response.status_code == 401


def test_health_needs_no_login(client):
    assert client.get("/health").status_code == 200


# --- the local stand-in ------------------------------------------------------


def test_dev_email_works_on_localhost(client, monkeypatch):
    monkeypatch.setenv("KAIROS_DEV_USER_EMAIL", OWNER)
    response = client.get("/api/me", headers={"Host": "localhost:8000"})
    assert response.status_code == 200
    assert response.json()["email"] == OWNER


def test_dev_email_is_ignored_for_tunnel_traffic(client, monkeypatch):
    # The tunnel delivers from 127.0.0.1 too; only the Host tells it apart.
    monkeypatch.setenv("KAIROS_DEV_USER_EMAIL", OWNER)
    response = client.get("/api/me", headers={"Host": PUBLIC_HOST})
    assert response.status_code == 401


def test_bad_token_never_falls_back_to_dev_email(client, monkeypatch):
    monkeypatch.setenv("KAIROS_DEV_USER_EMAIL", OWNER)
    response = client.get("/api/me", headers={"Host": "localhost:8000", **cf("not-a-jwt")})
    assert response.status_code == 401


# --- invites -----------------------------------------------------------------


def test_uninvited_email_is_refused(client, signing_key):
    response = client.get("/api/me", headers=cf(make_token(signing_key, email="stranger@example.com")))
    assert response.status_code == 403
    assert response.json()["detail"] == "not_invited"


def test_invited_email_gets_a_member_account(client, signing_key):
    invite("Friend@Example.com")
    me = client.get("/api/me", headers=cf(make_token(signing_key, email="friend@example.com"))).json()

    assert me["email"] == "friend@example.com"
    assert me["role"] == "member"


def test_revoked_account_is_refused(client, signing_key):
    invite("friend@example.com")
    headers = cf(make_token(signing_key, email="friend@example.com"))
    assert client.get("/api/me", headers=headers).status_code == 200

    revoke("friend@example.com")
    assert client.get("/api/me", headers=headers).status_code == 403


# --- terms -------------------------------------------------------------------


def test_terms_must_be_accepted_before_anything_else(client, signing_key):
    headers = cf(make_token(signing_key))

    me = client.get("/api/me", headers=headers).json()
    assert me["terms_accepted"] is False

    blocked = client.get("/whoami", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "terms_not_accepted"

    accept(client, headers)
    assert client.get("/api/me", headers=headers).json()["terms_accepted"] is True
    assert client.get("/whoami", headers=headers).json() == {"email": OWNER}


def test_accepting_outdated_terms_is_refused(client, signing_key):
    headers = cf(make_token(signing_key))
    response = client.post("/api/me/terms", json={"version": "1999-01-01"}, headers=headers)

    assert response.status_code == 409
    assert client.get("/api/me", headers=headers).json()["terms_accepted"] is False
