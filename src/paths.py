"""
Where Kairos keeps data on disk.

Everything lives under one root, `data/` by default. `KAIROS_DATA_DIR`
moves the whole tree, which is how the tests point the app at a
temporary folder instead of real data.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def data_root() -> Path:
    """The folder holding the accounts database and every user's folder."""
    configured = os.environ.get("KAIROS_DATA_DIR")
    return Path(configured) if configured else PROJECT_ROOT / "data"


def vault_path() -> Path | None:
    """The owner's Obsidian vault, or None: Kairos runs without one."""
    configured = os.environ.get("VAULT_PATH", "").strip()
    return Path(configured) if configured else None
