"""The agent's to-do tools. The files themselves are read and written by `src.todos`."""

from dataclasses import replace
from datetime import date, datetime
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator

from src.capabilities import owner_only_refusal
from src.todos import EMPTY, Todo, load_todos, parse_due_time, save_todos


def _checked_time(value: str | None) -> str | None:
    """A due time as the agent sent it: None leaves it alone, '-' means no time."""
    if value is None:
        return None

    cleaned = value.strip()
    parse_due_time(cleaned)
    return cleaned


class ListDailyTodosInput(BaseModel):
    target_date: str | None = Field(
        default=None,
        description=(
            "ISO date string in YYYY-MM-DD format. "
            "Defaults to today when omitted."
        ),
    )


class AddTodoItem(BaseModel):
    item_text: str = Field(
        min_length=1,
        description="Todo text to add.",
    )
    note_text: str = Field(
        default="-",
        description=(
            "Optional note for the todo. "
            "Use '-' when there is no note."
        ),
    )
    due_time: str | None = Field(
        default=None,
        description=(
            "Optional due time in 24-hour HH:MM format. "
            "Use '-' or null for an untimed todo."
        ),
    )

    @field_validator("due_time")
    @classmethod
    def validate_due_time(cls, value: str | None) -> str | None:
        return _checked_time(value)


class AddDailyTodosInput(BaseModel):
    items: list[AddTodoItem] = Field(
        description=(
            "Todos to add. Compare them against the latest "
            "list_daily_todos result before calling this tool."
        ),
    )
    target_date: str | None = Field(
        default=None,
        description=(
            "ISO date string in YYYY-MM-DD format. "
            "Defaults to today when omitted."
        ),
    )


class TodoReference(BaseModel):
    index: int = Field(
        ge=0,
        description=(
            "Zero-based index from the latest "
            "list_daily_todos result."
        ),
    )
    expected_text: str = Field(
        min_length=1,
        description=(
            "Full todo text from the latest "
            "list_daily_todos result."
        ),
    )


class UpdateTodoItem(TodoReference):
    operation: Literal[
        "check",
        "uncheck",
        "edit",
    ] = Field(
        description=(
            "check marks the todo completed, uncheck marks it "
            "incomplete, and edit changes its content."
        ),
    )
    new_item_text: str | None = Field(
        default=None,
        description=(
            "Replacement todo text for operation='edit'. "
            "Null leaves the text unchanged."
        ),
    )
    new_note: str | None = Field(
        default=None,
        description=(
            "Replacement note for operation='edit'. "
            "Null leaves the note unchanged. "
            "Use '-' to remove the note."
        ),
    )
    new_due_time: str | None = Field(
        default=None,
        description=(
            "Replacement time in HH:MM format. "
            "Null leaves the time unchanged. "
            "Use '-' to remove the time."
        ),
    )

    @field_validator("new_due_time")
    @classmethod
    def validate_new_due_time(cls, value: str | None) -> str | None:
        return _checked_time(value)


class UpdateDailyTodosInput(BaseModel):
    updates: list[UpdateTodoItem] = Field(
        description=(
            "Todo mutations using index and expected_text from "
            "the latest list_daily_todos result."
        ),
    )
    target_date: str | None = Field(
        default=None,
        description=(
            "ISO date string in YYYY-MM-DD format. "
            "Defaults to today when omitted."
        ),
    )


class DeleteDailyTodosInput(BaseModel):
    delete_items: list[TodoReference] = Field(
        description=(
            "Todos to delete using index and expected_text from "
            "the latest list_daily_todos result."
        ),
    )
    target_date: str | None = Field(
        default=None,
        description=(
            "ISO date string in YYYY-MM-DD format. "
            "Defaults to today when omitted."
        ),
    )


def _resolve_date(target_date: str | None) -> date:
    if target_date is None:
        return date.today()

    try:
        return date.fromisoformat(target_date)
    except ValueError as exc:
        raise ValueError(f"target_date must use YYYY-MM-DD format, got {target_date!r}.") from exc


def _one_line(value: str) -> str:
    return " ".join(part.strip() for part in value.splitlines()).strip()


def _clean_text(value: str) -> str:
    cleaned = _one_line(value)
    if not cleaned:
        raise ValueError("Todo item text cannot be blank.")
    return cleaned


def _clean_note(value: str) -> str:
    return _one_line(value) or EMPTY


def _details(todo: Todo) -> str:
    return f"{todo.text} (Time: {todo.due_label}; Note: {todo.note})"


def _reference_errors(todos: list[Todo], references: list[TodoReference]) -> list[str]:
    """Why these references do not match the file, so a stale list changes nothing."""
    errors: list[str] = []
    seen: set[int] = set()

    for reference in references:
        index = reference.index
        expected = reference.expected_text.strip()

        if index in seen:
            errors.append(f"Index {index} was provided more than once.")
        seen.add(index)

        if index >= len(todos):
            errors.append(f"Index {index} is out of range; only {len(todos)} todo(s) exist.")
        elif expected.casefold() != todos[index].text.casefold():
            errors.append(
                f"Index {index} expected {expected!r} but currently contains {todos[index].text!r}."
            )

    return errors


def _edit_errors(update: UpdateTodoItem) -> list[str]:
    if update.operation != "edit":
        return []

    if update.new_item_text is None and update.new_note is None and update.new_due_time is None:
        return [f"Index {update.index} has no new text, note, or due time."]

    if update.new_item_text is not None and not _one_line(update.new_item_text):
        return [f"Index {update.index}: Todo item text cannot be blank."]

    return []


def _edited(todo: Todo, update: UpdateTodoItem) -> Todo:
    if update.new_item_text is not None:
        todo = replace(todo, text=_clean_text(update.new_item_text))
    if update.new_note is not None:
        todo = replace(todo, note=_clean_note(update.new_note))
    if update.new_due_time is not None:
        todo = replace(todo, due_time=parse_due_time(update.new_due_time))
    return todo


@tool("list_daily_todos", args_schema=ListDailyTodosInput)
def list_daily_todos(target_date: str | None = None) -> str:
    """
    List daily todos from the Obsidian vault.

    This operation is read-only and does not create files.
    """
    if refusal := owner_only_refusal():
        return refusal

    day = _resolve_date(target_date)
    todos = load_todos(day)
    if not todos:
        return f"No todos found for {day.isoformat()}."

    lines = [
        f"[{index}] {'[x]' if todo.completed else '[ ]'} {_details(todo)}"
        for index, todo in enumerate(todos)
    ]
    listed_at = datetime.now().astimezone().isoformat(timespec="seconds")

    return f"Todos for {day.isoformat()} (listed_at: {listed_at}):\n" + "\n".join(lines)


@tool("add_daily_todos", args_schema=AddDailyTodosInput)
def add_daily_todos(items: list[AddTodoItem], target_date: str | None = None) -> str:
    """
    Add unchecked todos to a daily Obsidian todo file.

    The agent must compare against a fresh list result before
    calling this tool.
    """
    if refusal := owner_only_refusal():
        return refusal

    if not items:
        raise ValueError("add_daily_todos requires at least one item.")

    day = _resolve_date(target_date)
    added = [
        Todo(
            text=_clean_text(item.item_text),
            note=_clean_note(item.note_text),
            due_time=parse_due_time(item.due_time or EMPTY),
        )
        for item in items
    ]
    save_todos(day, load_todos(day) + added)

    return f"Added {len(added)} item(s) to {day.isoformat()}: " + ", ".join(todo.text for todo in added)


@tool("update_daily_todos", args_schema=UpdateDailyTodosInput)
def update_daily_todos(updates: list[UpdateTodoItem], target_date: str | None = None) -> str:
    """
    Check, uncheck, or edit existing daily todos.

    Each update must use index and expected_text from the latest
    list_daily_todos result.
    """
    if refusal := owner_only_refusal():
        return refusal

    if not updates:
        raise ValueError("update_daily_todos requires at least one update.")

    day = _resolve_date(target_date)
    todos = load_todos(day)

    errors = _reference_errors(todos, updates)
    for update in updates:
        errors += _edit_errors(update)

    if errors:
        return (
            f"Could not update todos for {day.isoformat()}: "
            + " ".join(errors)
            + " Call list_daily_todos again before retrying."
        )

    summaries: list[str] = []
    for update in updates:
        todo = todos[update.index]

        if update.operation == "check":
            todos[update.index] = replace(todo, completed=True)
            summaries.append(f"marked done: {todo.text}")
        elif update.operation == "uncheck":
            todos[update.index] = replace(todo, completed=False)
            summaries.append(f"marked not done: {todo.text}")
        else:
            todos[update.index] = _edited(todo, update)
            summaries.append(f"edited: {_details(todos[update.index])}")

    save_todos(day, todos)

    return f"Updated on {day.isoformat()}: " + "; ".join(summaries)


@tool("delete_daily_todos", args_schema=DeleteDailyTodosInput)
def delete_daily_todos(delete_items: list[TodoReference], target_date: str | None = None) -> str:
    """
    Delete existing daily todos.

    Each deletion must use index and expected_text from the latest
    list_daily_todos result.
    """
    if refusal := owner_only_refusal():
        return refusal

    if not delete_items:
        raise ValueError("delete_daily_todos requires at least one todo reference.")

    day = _resolve_date(target_date)
    todos = load_todos(day)

    errors = _reference_errors(todos, delete_items)
    if errors:
        return (
            f"Could not delete todos for {day.isoformat()}: "
            + " ".join(errors)
            + " Call list_daily_todos again before retrying."
        )

    indexes = {item.index for item in delete_items}
    deleted = [todo.text for index, todo in enumerate(todos) if index in indexes]
    save_todos(day, [todo for index, todo in enumerate(todos) if index not in indexes])

    return f"Deleted from {day.isoformat()}: " + ", ".join(deleted)
