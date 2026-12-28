"""
Who gets which tools: the vault stays the owner's, the calendar follows the token.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.auth.context import acting_as
from src.auth.users import create_user
from src.capabilities import Capabilities, capabilities_for
from src.conversations.agent import tools_for
from src.conversations.prompts import build_system_prompt
from src.core.paths import PROJECT_ROOT
from src.tools.obsidian import list_vault_structure
from src.userspace import scope_for

VAULT_TOOLS = {"list_vault_structure", "search_notes"}
TODO_TOOLS = {"list_daily_todos", "add_daily_todos", "update_daily_todos", "delete_daily_todos"}
CALENDAR_TOOLS = {
    "create_google_calendar_events",
    "list_google_calendar_events",
    "update_google_calendar_events",
    "delete_google_calendar_events",
}


@pytest.fixture
def accounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_PATH", str(tmp_path / "vault"))
    return create_user("owner@example.com", "owner"), create_user("member@example.com", "member")


def tool_names(capabilities: Capabilities) -> set[str]:
    return {tool.name for tool in tools_for(capabilities)}


def test_owner_gets_the_vault_and_members_do_not(accounts):
    owner, member = accounts

    owner_tools = tool_names(capabilities_for(owner))
    member_tools = tool_names(capabilities_for(member))

    assert VAULT_TOOLS | TODO_TOOLS <= owner_tools
    assert not (VAULT_TOOLS | TODO_TOOLS) & member_tools
    assert "record_finance_transaction" in member_tools


def test_no_vault_path_means_no_vault_even_for_the_owner(accounts, monkeypatch):
    monkeypatch.delenv("VAULT_PATH")
    owner, _ = accounts

    assert not (VAULT_TOOLS | TODO_TOOLS) & tool_names(capabilities_for(owner))


def test_calendar_tools_follow_the_users_own_token(accounts):
    owner, member = accounts
    assert not CALENDAR_TOOLS & tool_names(capabilities_for(member))

    scope_for(member).google_token.write_text("{}")

    assert CALENDAR_TOOLS <= tool_names(capabilities_for(member))
    assert not CALENDAR_TOOLS & tool_names(capabilities_for(owner))


def test_member_prompt_never_mentions_tools_they_lack(accounts):
    _, member = accounts
    prompt = build_system_prompt(capabilities_for(member))

    for name in VAULT_TOOLS | TODO_TOOLS | CALENDAR_TOOLS:
        assert name not in prompt
    assert "record_finance_transaction" in prompt or "Finance rules" in prompt


def test_vault_tools_refuse_a_member_even_if_handed_over(accounts):
    from src.tools.obsidian import search_notes
    from src.tools.todos import list_daily_todos

    _, member = accounts
    with acting_as(member):
        assert search_notes.invoke({"query": "anything"}) == "This tool is only available to the account owner."
        assert list_daily_todos.invoke({}) == "This tool is only available to the account owner."


def test_the_vault_modules_load_without_a_vault():
    """In a new process, because an import only runs its module once."""
    env = {**os.environ, "PYTHON_DOTENV_DISABLED": "1"}
    env.pop("VAULT_PATH", None)

    result = subprocess.run(
        [sys.executable, "-c", "import src.tools.obsidian, src.tools.todos"],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, result.stderr


def test_notes_tool_explains_a_missing_vault(accounts, monkeypatch):
    monkeypatch.delenv("VAULT_PATH")
    owner, _ = accounts

    with acting_as(owner):
        assert "not configured" in list_vault_structure.invoke({})
