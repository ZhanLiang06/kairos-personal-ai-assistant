"""Several first requests can set the same new database up at once."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.auth.users import init_app_db
from src.conversations.database import init_conversation_db
from src.finance.database import init_finance_db


def test_simultaneous_setup_does_not_lock(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))

    with ThreadPoolExecutor(max_workers=4) as pool:
        runs = [pool.submit(init_app_db) for _ in range(4)]
        runs += [pool.submit(init_conversation_db, tmp_path / "conversations.sqlite3") for _ in range(4)]
        runs += [pool.submit(init_finance_db, tmp_path / "finance.sqlite3") for _ in range(4)]
        for run in runs:
            run.result()
