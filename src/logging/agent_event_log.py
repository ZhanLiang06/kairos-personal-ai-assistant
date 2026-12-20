import json
from datetime import datetime
from typing import Any

from src.userspace import current_scope


def append_agent_event(event: dict[str, Any]) -> None:
    """Append one agent event to the calling user's log.

    The log holds tool arguments and results, so it is as private as the
    chats themselves and lives in the user's folder with them.
    """
    path = current_scope().event_log
    path.parent.mkdir(parents=True, exist_ok=True)

    record = {
        "created_at": datetime.now().isoformat(),
        **event,
    }

    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
