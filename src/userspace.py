"""
Each user's own folder, and the one place that knows its layout.

    data/
      app.sqlite3              accounts, shared (src/auth/users.py)
      users/<user id>/
        finance.sqlite3
        conversations.sqlite3
        attachments/
        google_calendar_token.json
        agent_events.jsonl

Code that reads or writes user data asks `current_scope()` for its path.
There is deliberately no fallback to the old shared `data/finance.sqlite3`:
with no user set, `current_scope()` raises, so a bug shows up as an error
rather than as one user reading another's files.
"""

import threading
from dataclasses import dataclass
from pathlib import Path

from src.auth.context import current_user
from src.auth.users import User, get_user_by_email, init_app_db, owner_email
from src.paths import data_root


@dataclass(frozen=True)
class UserScope:
    user_id: str

    @property
    def root(self) -> Path:
        return data_root() / "users" / self.user_id

    @property
    def finance_db(self) -> Path:
        return self.root / "finance.sqlite3"

    @property
    def conversations_db(self) -> Path:
        return self.root / "conversations.sqlite3"

    @property
    def attachments_dir(self) -> Path:
        return self.root / "attachments"

    @property
    def google_token(self) -> Path:
        return self.root / "google_calendar_token.json"

    @property
    def event_log(self) -> Path:
        return self.root / "agent_events.jsonl"


_prepared: set[Path] = set()
_prepare_lock = threading.Lock()


def ensure_user_space(scope: UserScope) -> UserScope:
    """
    Create a user's folder and empty databases the first time they are needed.

    Runs the same schema setup the app always ran at start-up, once per user
    per process. On an existing folder it only applies pending migrations.
    """
    root = scope.root
    if root in _prepared:
        return scope

    # Imported here: both modules ask this one for paths at call time.
    from src.db.conver_sqlite import init_conversation_db
    from src.db.finance_sqlite import init_finance_db

    with _prepare_lock:
        if root not in _prepared:
            root.mkdir(parents=True, exist_ok=True)
            init_finance_db(scope.finance_db)
            init_conversation_db(scope.conversations_db)
            _prepared.add(root)

    return scope


def scope_for(user: User) -> UserScope:
    return ensure_user_space(UserScope(user.id))


def current_scope() -> UserScope:
    """The calling user's folder. Raises `NoCurrentUser` outside a signed-in request."""
    return scope_for(current_user())


def owner_scope() -> UserScope | None:
    """
    The owner's folder, for scripts that run outside any request.

    None until the owner has an account, which the migration script or the
    owner's first sign-in creates.
    """
    init_app_db()
    email = owner_email()
    user = get_user_by_email(email) if email else None
    return scope_for(user) if user is not None else None
