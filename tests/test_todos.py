"""The owner's daily to-do files, and the agent's tools over them."""

from datetime import date, time
from pathlib import Path

import pytest

from src.auth.context import acting_as
from src.auth.users import create_user
from src.todos import Todo, TodoFormatError, format_todos, load_todos, parse_todos, save_todos
from src.tools.todos import add_daily_todos, delete_daily_todos, list_daily_todos, update_daily_todos

DAY = date(2026, 8, 17)


@pytest.fixture
def vault(signed_in_user, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VAULT_PATH", str(tmp_path / "vault"))
    with acting_as(create_user("owner@example.com", "owner")):
        yield tmp_path / "vault"


@pytest.fixture
def three_todos(vault):
    save_todos(DAY, [Todo("Milk", note="Oat"), Todo("Report", due_time=time(14)), Todo("Gym", completed=True)])


def call(tool, **kwargs) -> str:
    return tool.invoke({"target_date": DAY.isoformat(), **kwargs})


def test_a_file_is_read_back_as_it_was_written():
    todos = [Todo("Milk", note="Oat"), Todo("Report", due_time=time(14), completed=True)]
    assert parse_todos(format_todos(DAY, todos)) == todos


def test_the_file_format():
    assert format_todos(DAY, []) == "# 2026-08-17\n\n## To Do\n"
    assert format_todos(DAY, [Todo("Report", due_time=time(9, 5), completed=True)]) == (
        "# 2026-08-17\n\n## To Do\n\n- [x] Report\nTime: 09:05\nNote: -\n"
    )


def test_older_and_hand_written_files_can_be_read():
    content = (
        "# Monday\nSome text\n- [ ] Milk\nNote: Oat\n<!-- todo-id: 12 -->\nTime:\n"
        "- [X]   Run  \n- [ ] \n- [ ]   \n\nNote: about nothing\n* [ ] not a to-do\n"
    )
    assert parse_todos(content) == [Todo("Milk", note="Oat"), Todo("Run", completed=True)]


@pytest.mark.parametrize("details", ["Time: 25:00", "Time: 9:00", "Time: -\nTime: -", "Note: a\nNote: b"])
def test_an_unreadable_file_is_refused(details):
    with pytest.raises(TodoFormatError):
        parse_todos(f"- [ ] Milk\n{details}\n")


def test_listing_creates_no_file(vault):
    assert call(list_daily_todos) == "No todos found for 2026-08-17."
    assert not vault.exists()


def test_added_todos_are_listed(vault):
    call(add_daily_todos, items=[{"item_text": " Buy\nmilk ", "due_time": "14:00"}, {"item_text": "Gym", "note_text": ""}])

    listed = call(list_daily_todos)
    assert "[0] [ ] Buy milk (Time: 14:00; Note: -)" in listed
    assert "[1] [ ] Gym (Time: -; Note: -)" in listed


def test_checking_editing_and_clearing(three_todos):
    call(
        update_daily_todos,
        updates=[
            {"index": 0, "expected_text": "milk", "operation": "edit", "new_item_text": "Tea", "new_note": "-"},
            {"index": 1, "expected_text": "Report", "operation": "edit", "new_due_time": "-"},
            {"index": 2, "expected_text": "Gym", "operation": "uncheck"},
        ],
    )
    assert load_todos(DAY) == [Todo("Tea"), Todo("Report"), Todo("Gym")]


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ([{"index": 0, "expected_text": "Bread", "operation": "check"}], "currently contains 'Milk'"),
        ([{"index": 9, "expected_text": "Milk", "operation": "check"}], "out of range"),
        ([{"index": 0, "expected_text": "Milk", "operation": "check"}] * 2, "more than once"),
        ([{"index": 0, "expected_text": "Milk", "operation": "edit"}], "no new text"),
        ([{"index": 0, "expected_text": "Milk", "operation": "edit", "new_item_text": " "}], "cannot be blank"),
    ],
)
def test_one_bad_update_changes_nothing(three_todos, updates, reason):
    before = load_todos(DAY)
    good = {"index": 1, "expected_text": "Report", "operation": "check"}

    assert reason in call(update_daily_todos, updates=[good, *updates])
    assert load_todos(DAY) == before


def test_deleting_keeps_the_rest(three_todos):
    references = [{"index": 2, "expected_text": "Gym"}, {"index": 0, "expected_text": "Milk"}]

    assert call(delete_daily_todos, delete_items=references) == "Deleted from 2026-08-17: Milk, Gym"
    assert [todo.text for todo in load_todos(DAY)] == ["Report"]


def test_a_member_never_reaches_the_owners_todos(three_todos):
    with acting_as(create_user("friend@example.com", "member")):
        assert "only available to the account owner" in call(list_daily_todos)
        assert "only available to the account owner" in call(add_daily_todos, items=[{"item_text": "x"}])
