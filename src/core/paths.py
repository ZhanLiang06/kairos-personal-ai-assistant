"""
Where Kairos keeps its files.

`KAIROS_DATA_DIR` moves everything at once, which is what the tests use. It
is read on each call, not at import, so a test can set it.
"""

from pathlib import Path

from src.core.settings import get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_root() -> Path:
    """The folder holding the accounts database and every user's folder."""
    configured = get_settings().kairos_data_dir
    return Path(configured) if configured else PROJECT_ROOT / "data"


def vault_path() -> Path | None:
    """The owner's Obsidian vault, or None: Kairos runs without one."""
    configured = get_settings().vault_path
    return Path(configured) if configured else None
