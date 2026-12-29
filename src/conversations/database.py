import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from src.core.clock import utc_now
from src.core.database import has_column, migrate_once, transaction
from src.userspace import current_scope

ConversationEventType = Literal[
    "user_message",
    "assistant_message",
    "tool_call",
    "tool_result",
    "confirmation_requested",
    "confirmation_resolved",
    "run_error",
]

ConversationTitleSource = Literal["pending", "generated", "user"]


@dataclass
class ConversationEvent:
    id: int
    conversation_id: str
    event_type: ConversationEventType
    content: str | None
    runtime_context: str | None
    tool_name: str | None
    tool_call_id: str | None
    tool_call_batch_id: str | None
    tool_args_json: str | None
    tool_result: str | None
    tool_result_preview: str | None
    status: str | None
    run_id: str | None
    created_at: str
    # JSON list of stored image records, on user messages that carried images.
    attachments_json: str | None = None

    @property
    def attachments(self) -> list[dict[str, Any]]:
        if not self.attachments_json:
            return []

        try:
            parsed = json.loads(self.attachments_json)
        except json.JSONDecodeError:
            return []

        return parsed if isinstance(parsed, list) else []


@dataclass
class ConversationSummary:
    id: int
    conversation_id: str
    summary: str
    covers_through_event_id: int
    created_at: str


@dataclass
class Conversation:
    id: str
    title: str
    title_source: ConversationTitleSource
    created_at: str
    updated_at: str


# --- The database ---------------------------------------------------

_TABLES = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    title_source TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    content TEXT,
    runtime_context TEXT,
    tool_name TEXT,
    tool_call_id TEXT,
    tool_call_batch_id TEXT,
    tool_args_json TEXT,
    tool_result TEXT,
    tool_result_preview TEXT,
    status TEXT,
    run_id TEXT,
    attachments_json TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id)
);

CREATE TABLE IF NOT EXISTS conversation_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    covers_through_event_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id)
);

CREATE INDEX IF NOT EXISTS idx_conversation_events_conversation_id_id
ON conversation_events (conversation_id, id);

CREATE INDEX IF NOT EXISTS idx_conversation_summaries_conversation_id_id
ON conversation_summaries (conversation_id, id);
"""


def _add_later_columns(connection: sqlite3.Connection) -> None:
    """The oldest conversation databases were made without these columns."""
    for table, column, definition in [
        ("conversation_events", "tool_call_batch_id", "TEXT"),
        ("conversations", "title_source", "TEXT NOT NULL DEFAULT 'pending'"),
        ("conversation_events", "runtime_context", "TEXT"),
        ("conversation_events", "attachments_json", "TEXT"),
    ]:
        if not has_column(connection, table, column):
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


MIGRATIONS = [_TABLES, _add_later_columns]


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """A transaction on the calling user's conversations, created on first use."""
    path = current_scope().conversations_db
    migrate_once(path, MIGRATIONS)
    # No foreign keys: a thread can be deleted in one tab while a reply to it is
    # still being saved from another, and that must not end the reply.
    with transaction(path, foreign_keys=False) as connection:
        yield connection


# --- Conversations and their events ---------------------------------


def create_conversation(
    conversation_id: str | None = None,
    title: str = "New conversation",
    title_source: ConversationTitleSource = "pending",
) -> str:
    conversation_id = conversation_id or str(uuid4())
    now = utc_now()

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO conversations (id, title, title_source, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (conversation_id, title, title_source, now, now),
        )

    return conversation_id


def update_generated_conversation_title(
    conversation_id: str,
    title: str,
) -> bool:
    """Set an automatic title only while title generation still owns the field."""
    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE conversations
            SET title = ?, title_source = 'generated'
            WHERE id = ? AND title_source = 'pending'
            """,
            (title, conversation_id),
        )

    return cursor.rowcount == 1


def set_user_conversation_title(
    conversation_id: str,
    title: str,
) -> bool:
    """Save a user title and permanently give manual editing precedence."""
    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE conversations
            SET title = ?, title_source = 'user'
            WHERE id = ?
            """,
            (title, conversation_id),
        )

    return cursor.rowcount == 1


def add_conversation_event(
    conversation_id: str,
    event_type: ConversationEventType,
    content: str | None = None,
    runtime_context: str | None = None,
    tool_name: str | None = None,
    tool_call_id: str | None = None,
    tool_call_batch_id: str | None = None,
    tool_args: dict[str, Any] | None = None,
    tool_result: str | None = None,
    tool_result_preview: str | None = None,
    status: str | None = None,
    run_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> int:
    now = utc_now()
    tool_args_json = json.dumps(tool_args, ensure_ascii=False) if tool_args is not None else None
    attachments_json = json.dumps(attachments, ensure_ascii=False) if attachments else None

    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO conversation_events (
                conversation_id,
                event_type,
                content,
                runtime_context,
                tool_name,
                tool_call_id,
                tool_call_batch_id,
                tool_args_json,
                tool_result,
                tool_result_preview,
                status,
                run_id,
                attachments_json,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                conversation_id,
                event_type,
                content,
                runtime_context,
                tool_name,
                tool_call_id,
                tool_call_batch_id,
                tool_args_json,
                tool_result,
                tool_result_preview,
                status,
                run_id,
                attachments_json,
                now,
            ),
        )

        connection.execute(
            """
            UPDATE conversations
            SET updated_at = ?
            WHERE id = ?
            """,
            (now, conversation_id),
        )

    return int(cursor.lastrowid)


def add_user_message(
    conversation_id: str,
    content: str,
    runtime_context: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> int:
    return add_conversation_event(
        conversation_id=conversation_id,
        event_type="user_message",
        content=content,
        runtime_context=runtime_context,
        attachments=attachments,
    )


def add_assistant_message(conversation_id: str, content: str, run_id: str | None = None) -> int:
    return add_conversation_event(
        conversation_id=conversation_id,
        event_type="assistant_message",
        content=content,
        run_id=run_id,
    )


def add_tool_call(
    conversation_id: str,
    tool_name: str,
    tool_call_id: str | None,
    tool_call_batch_id: str | None,
    tool_args: dict[str, Any],
    run_id: str | None,
) -> int:
    return add_conversation_event(
        conversation_id=conversation_id,
        event_type="tool_call",
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        tool_call_batch_id=tool_call_batch_id,
        tool_args=tool_args,
        status="requested",
        run_id=run_id,
    )


def add_tool_result(
    conversation_id: str,
    tool_name: str,
    tool_call_id: str | None,
    tool_call_batch_id: str | None,
    tool_result: str | None,
    result_preview: str,
    run_id: str | None,
    status: str = "success",
) -> int:
    return add_conversation_event(
        conversation_id=conversation_id,
        event_type="tool_result",
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        tool_call_batch_id=tool_call_batch_id,
        tool_result=tool_result,
        tool_result_preview=result_preview,
        status=status,
        run_id=run_id,
    )


def save_summary(
    conversation_id: str,
    summary: str,
    covers_through_event_id: int,
) -> int:
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO conversation_summaries (
                conversation_id,
                summary,
                covers_through_event_id,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (conversation_id, summary, covers_through_event_id, utc_now()),
        )

    return int(cursor.lastrowid)


def get_latest_summary(conversation_id: str) -> ConversationSummary | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, conversation_id, summary, covers_through_event_id, created_at
            FROM conversation_summaries
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (conversation_id,),
        ).fetchone()

    return ConversationSummary(**dict(row)) if row is not None else None


def get_conversation(conversation_id: str) -> Conversation | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, title, title_source, created_at, updated_at
            FROM conversations
            WHERE id = ?
            """,
            (conversation_id,),
        ).fetchone()

    return Conversation(**dict(row)) if row is not None else None


def get_conversation_events(
    conversation_id: str,
    after_event_id: int = 0,
) -> list[ConversationEvent]:
    """A conversation's events, oldest first."""
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, conversation_id, event_type, content, runtime_context,
                   tool_name, tool_call_id, tool_call_batch_id, tool_args_json,
                   tool_result, tool_result_preview, status, run_id, created_at,
                   attachments_json
            FROM conversation_events
            WHERE conversation_id = ?
              AND id > ?
            ORDER BY id ASC
            """,
            (conversation_id, after_event_id),
        ).fetchall()

    return [ConversationEvent(**dict(row)) for row in rows]


def add_run_error(
    conversation_id: str,
    error_message: str,
    run_id: str | None = None,
) -> int:
    return add_conversation_event(
        conversation_id=conversation_id,
        event_type="run_error",
        content=error_message,
        status="failed",
        run_id=run_id,
    )


def get_conversation_attachment_ids(conversation_id: str) -> list[str]:
    """Every stored image id in a thread, so deleting it can drop the files too."""
    return [
        attachment["id"]
        for event in get_conversation_events(conversation_id)
        for attachment in event.attachments
        if isinstance(attachment, dict) and attachment.get("id")
    ]


def delete_conversation(conversation_id: str) -> None:
    with connect() as connection:
        connection.execute(
            "DELETE FROM conversation_events WHERE conversation_id = ?",
            (conversation_id,),
        )
        connection.execute(
            "DELETE FROM conversation_summaries WHERE conversation_id = ?",
            (conversation_id,),
        )
        connection.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )


def list_conversations() -> list[Conversation]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, title, title_source, created_at, updated_at
            FROM conversations
            ORDER BY updated_at DESC
            """
        ).fetchall()

    return [Conversation(**dict(row)) for row in rows]
