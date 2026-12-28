"""Creating or upgrading a user's database the first time it is needed."""

import threading
from collections.abc import Callable
from pathlib import Path

_ready: set[Path] = set()
_lock = threading.Lock()


def set_up_once(path: Path, set_up: Callable[[Path], None]) -> None:
    """Run `set_up(path)` unless this process already has."""
    with _lock:
        if path not in _ready:
            set_up(path)
            _ready.add(path)
