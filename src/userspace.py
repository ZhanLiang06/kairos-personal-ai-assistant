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

from dataclasses import dataclass
from pathlib import Path

from src.auth.context import current_user
from src.auth.users import User
from src.core.paths import data_root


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


def scope_for(user: User) -> UserScope:
    """`user`'s folder, created if it is missing."""
    scope = UserScope(user.id)
    scope.root.mkdir(parents=True, exist_ok=True)
    return scope


def current_scope() -> UserScope:
    """The calling user's folder. Raises `NoCurrentUser` outside a signed-in request."""
    return scope_for(current_user())
