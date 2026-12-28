import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

BASE_DIR = Path(__file__).resolve().parents[2]

# Where every thread lived before Kairos had accounts. Only the migration
# script reads it now; each user's threads are in their own folder.
LEGACY_DB_PATH = BASE_DIR / "data" / "conversations.sqlite3"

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
    id:int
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

def utc_now() -> str:
    """Returns the current UTC time as an ISO 8601 string."""
    return datetime.now(UTC).isoformat()

@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """
    A transaction on a conversations database: the calling user's, unless
    one is named. Committed on success, rolled back on error, always closed.

    Closing matters on Windows: a file left open, even by a connection only
    waiting for garbage collection, cannot be moved or deleted.
    """
    if db_path is None:
        # Imported here because userspace sets up this module's database.
        from src.userspace import current_scope

        db_path = current_scope().conversations_db

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_conversation_db(db_path: Path) -> None:
    with connect(db_path) as connection:
        connection.executescript(
            """
            -- One transaction: faster, and never left half done.
            BEGIN IMMEDIATE;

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
        )
        _ensure_column(
            connection,
            table_name="conversation_events",
            column_name="tool_call_batch_id",
            column_definition="TEXT",
        )
        _ensure_column(
            connection,
            table_name="conversations",
            column_name="title_source",
            column_definition="TEXT NOT NULL DEFAULT 'pending'",
        )
        _ensure_column(
            connection,
            table_name="conversation_events",
            column_name="runtime_context",
            column_definition="TEXT",
        )
        _ensure_column(
            connection,
            table_name="conversation_events",
            column_name="attachments_json",
            column_definition="TEXT",
        )


def create_conversation(
    title: str = "New conversation",
    title_source: ConversationTitleSource = "pending",
) -> str:
    conversation_id = str(uuid4())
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

    if row is None:
        return None

    return ConversationSummary(
        id=row["id"],
        conversation_id=row["conversation_id"],
        summary=row["summary"],
        covers_through_event_id=row["covers_through_event_id"],
        created_at=row["created_at"],
    )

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

    if row is None:
        return None

    return Conversation(
        id=row["id"],
        title=row["title"],
        title_source=row["title_source"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )

def get_conversation_events(conversation_id: str) -> list[ConversationEvent]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM conversation_events
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conversation_id,),
        ).fetchall()

    return [_row_to_event(row) for row in rows]

def get_events_after(
    conversation_id: str,
    event_id: int,
) -> list[ConversationEvent]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM conversation_events
            WHERE conversation_id = ?
              AND id > ?
            ORDER BY id ASC
            """,
            (conversation_id, event_id),
        ).fetchall()

    return [_row_to_event(row) for row in rows]

#helper
def _row_to_event(row: sqlite3.Row) -> ConversationEvent:
    return ConversationEvent(
        id=row["id"],
        conversation_id=row["conversation_id"],
        event_type=row["event_type"],
        content=row["content"],
        runtime_context=row["runtime_context"],
        tool_name=row["tool_name"],
        tool_call_id=row["tool_call_id"],
        tool_call_batch_id=row["tool_call_batch_id"],
        tool_args_json=row["tool_args_json"],
        tool_result=row["tool_result"],
        tool_result_preview=row["tool_result_preview"],
        status=row["status"],
        run_id=row["run_id"],
        created_at=row["created_at"],
        attachments_json=row["attachments_json"],
    )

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
    attachment_ids: list[str] = []

    with connect() as connection:
        rows = connection.execute(
            """
            SELECT attachments_json
            FROM conversation_events
            WHERE conversation_id = ?
              AND attachments_json IS NOT NULL
            """,
            (conversation_id,),
        ).fetchall()

    for row in rows:
        try:
            attachments = json.loads(row["attachments_json"])
        except json.JSONDecodeError:
            continue

        if isinstance(attachments, list):
            attachment_ids.extend(
                attachment["id"]
                for attachment in attachments
                if isinstance(attachment, dict) and attachment.get("id")
            )

    return attachment_ids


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

    return [
        Conversation(
            id=row["id"],
            title=row["title"],
            title_source=row["title_source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]

def _ensure_column(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_definition: str,
) -> None:
    columns = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    existing_column_names = {column["name"] for column in columns}
    if column_name in existing_column_names:
        return

    connection.execute(
        f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"
    )
