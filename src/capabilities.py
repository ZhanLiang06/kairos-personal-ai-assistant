"""
Which features a user gets, decided in one place.

The same answer picks the agent's tools, the sections of its system prompt,
and what the frontend shows, so the three cannot disagree.

- finance: everyone. Each user has their own ledger.
- notes and todos: the owner only, and only when `VAULT_PATH` is set. The
  vault is the owner's Obsidian folder on this PC; to-dos are files in it.
- calendar: anyone who has connected their own Google Calendar.
"""

from dataclasses import asdict, dataclass

from src.auth.context import current_user
from src.auth.users import User
from src.core.paths import vault_path
from src.userspace import scope_for


@dataclass(frozen=True)
class Capabilities:
    finance: bool
    notes: bool
    todos: bool
    calendar: bool

    def as_dict(self) -> dict[str, bool]:
        return asdict(self)


def capabilities_for(user: User) -> Capabilities:
    has_vault = user.is_owner and vault_path() is not None
    return Capabilities(
        finance=True,
        notes=has_vault,
        todos=has_vault,
        calendar=scope_for(user).google_token.exists(),
    )


def current_capabilities() -> Capabilities:
    return capabilities_for(current_user())


def owner_only_refusal() -> str | None:
    """
    A refusal for a tool that reads the owner's vault, or None if allowed.

    The agent is never given these tools unless the caller is the owner, so
    this is a second lock: if a later change hands them out by mistake, the
    vault still stays closed. A returned string reaches the model as the
    tool's result, which it can explain, where an exception would end the run.
    """
    if current_user().is_owner:
        return None
    return "This tool is only available to the account owner."
