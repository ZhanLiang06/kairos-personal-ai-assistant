"""
The owner's daily to-dos: one Markdown file per day in the Obsidian vault.

A to-do is a checkbox line, with its time and note on the lines below it:

    - [ ] Submit report
    Time: 14:00
    Note: Attach PDF
"""

import re
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

from src.core.paths import vault_path

_CHECKBOX_LINE = re.compile(r"^\s*-\s\[([ xX])\]\s+(\S.*?)\s*$")
_TIME_LINE = re.compile(r"^\s*Time:\s*(.*)$")
_NOTE_LINE = re.compile(r"^\s*Note:\s*(.*)$")
# Older files carry an id comment under each to-do. It is skipped.
_OLD_ID_LINE = re.compile(r"^\s*<!--\s*todo-id:.*?-->\s*$", re.IGNORECASE)
_CLOCK_TIME = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

# What a file shows for a missing time or note.
EMPTY = "-"


class TodoFormatError(ValueError):
    """A to-do file, or a time given for a to-do, that cannot be read."""


@dataclass(frozen=True)
class Todo:
    text: str
    note: str = EMPTY
    due_time: time | None = None
    completed: bool = False

    @property
    def due_label(self) -> str:
        return self.due_time.strftime("%H:%M") if self.due_time else EMPTY


def parse_due_time(value: str) -> time | None:
    """Read `HH:MM`, or `-` for no time."""
    if value == EMPTY:
        return None
    if not _CLOCK_TIME.fullmatch(value):
        raise TodoFormatError(
            f"Invalid todo time {value!r}. Use HH:MM in 24-hour format or '-' for no due time."
        )
    return time.fromisoformat(value)


# --- The Markdown format --------------------------------------------


def parse_todos(content: str) -> list[Todo]:
    lines = content.splitlines()
    todos: list[Todo] = []

    for index, line in enumerate(lines):
        checkbox = _CHECKBOX_LINE.match(line)
        if checkbox is None:
            continue

        due_time, note = _parse_details(lines, index + 1)
        todos.append(
            Todo(
                text=checkbox.group(2),
                note=note,
                due_time=due_time,
                completed=checkbox.group(1) != " ",
            )
        )

    return todos


def _parse_details(lines: list[str], start: int) -> tuple[time | None, str]:
    """The time and note on the lines below a checkbox, up to the first other line."""
    raw_time: str | None = None
    raw_note: str | None = None

    for number, line in enumerate(lines[start:], start=start + 1):
        if match := _TIME_LINE.match(line):
            if raw_time is not None:
                raise TodoFormatError(f"Duplicate Time field on line {number}.")
            raw_time = match.group(1).strip()
        elif match := _NOTE_LINE.match(line):
            if raw_note is not None:
                raise TodoFormatError(f"Duplicate Note field on line {number}.")
            raw_note = match.group(1).strip()
        elif not _OLD_ID_LINE.match(line):
            break

    return parse_due_time(raw_time or EMPTY), raw_note or EMPTY


def format_todos(day: date, todos: list[Todo]) -> str:
    blocks = [f"# {day.isoformat()}", "## To Do"]

    for todo in todos:
        checkbox = "x" if todo.completed else " "
        blocks.append(f"- [{checkbox}] {todo.text}\nTime: {todo.due_label}\nNote: {todo.note}")

    return "\n\n".join(blocks) + "\n"


# --- The files ------------------------------------------------------


def _file_for(day: date) -> Path:
    vault_root = vault_path()
    if vault_root is None:
        raise RuntimeError(
            "VAULT_PATH is not configured. Add it to the "
            "environment or .env file before using todo tools."
        )
    return vault_root / "Journal" / "to-dos" / f"{day.isoformat()}.md"


def load_todos(day: date) -> list[Todo]:
    path = _file_for(day)
    return parse_todos(path.read_text(encoding="utf-8")) if path.exists() else []


def save_todos(day: date, todos: list[Todo]) -> None:
    path = _file_for(day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(format_todos(day, todos), encoding="utf-8")
