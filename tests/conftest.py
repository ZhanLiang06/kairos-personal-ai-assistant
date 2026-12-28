"""
Shared pytest fixtures.

The finance fixtures never touch `data/finance.sqlite3` directly. Read-only
tests get a throwaway copy, and write tests get an empty database built from
the schema, so a failing test can never corrupt real financial history.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from src.db.finance_sqlite import LEGACY_FINANCE_DB_PATH, init_finance_db, use_finance_db


def _real_owner_ledger() -> Path:
    """
    Where the owner's real ledger is: in their user folder once the data has
    been migrated, at the old shared path before that.

    Reads the accounts database read-only, so finding the file never creates
    or changes anything under `data/`.
    """
    app_db = LEGACY_FINANCE_DB_PATH.parent / "app.sqlite3"
    if app_db.exists():
        connection = sqlite3.connect(f"{app_db.as_uri()}?mode=ro", uri=True)
        try:
            row = connection.execute(
                "SELECT id FROM users WHERE role = 'owner' ORDER BY created_at LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
        finally:
            connection.close()

        if row is not None:
            return LEGACY_FINANCE_DB_PATH.parent / "users" / row[0] / "finance.sqlite3"

    return LEGACY_FINANCE_DB_PATH


@pytest.fixture(scope="session")
def live_finance_db_path() -> Path:
    """
    Path to the real finance database, skipping the test if it is absent.

    Only for reading. A fresh clone of the repository has no `data/`
    directory, and those tests should skip rather than fail.
    """
    path = _real_owner_ledger()
    if not path.exists():
        pytest.skip(f"No finance database at {path}")

    return path


@pytest.fixture
def imported_db(live_finance_db_path: Path, tmp_path: Path) -> Path:
    """A disposable copy of the real database, with its imported history."""
    destination = tmp_path / "finance.sqlite3"
    shutil.copyfile(live_finance_db_path, destination)
    # The app upgrades a ledger on first use; the copy needs the same.
    init_finance_db(destination)

    return destination


@pytest.fixture
def signed_in_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    A throwaway account, set as the current user, with all data under `tmp_path`.

    For tests of code that reads `current_scope()` directly, without going
    through the HTTP layer.
    """
    from src.auth.context import acting_as
    from src.auth.users import create_user, init_app_db

    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    init_app_db()

    with acting_as(create_user("tester@example.com", "member")) as user:
        yield user


@pytest.fixture(scope="session")
def schema_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One empty ledger, built once: creating the schema takes about a second."""
    path = tmp_path_factory.mktemp("schema") / "finance.sqlite3"
    init_finance_db(path)
    return path


@pytest.fixture
def empty_db(schema_template: Path, tmp_path: Path) -> Path:
    """An empty finance database at the current schema version."""
    destination = tmp_path / "finance.sqlite3"
    shutil.copyfile(schema_template, destination)

    return destination


@pytest.fixture
def api_client(empty_db: Path):
    """
    A TestClient serving only the finance router, against `empty_db`.

    Deliberately does not import `src.api.main`: that module boots the
    conversation database and the agent at import time, and points the
    finance service at the real database. Mounting the router alone keeps
    these tests fast and incapable of touching live data.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.finance import router

    app = FastAPI()
    app.include_router(router)

    with use_finance_db(empty_db):
        with TestClient(app) as client:
            yield client
