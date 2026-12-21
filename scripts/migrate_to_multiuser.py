"""
Move the data from before Kairos had accounts into the owner's own folder.

    uv run python -m scripts.migrate_to_multiuser --dry-run
    uv run python -m scripts.migrate_to_multiuser --display-name zhan

What it does, in order:

1. Backs up everything it is about to move to `data/backup-<timestamp>/`.
   SQLite files are copied with SQLite's backup API, which takes a consistent
   snapshot even if something has the file open.
2. Creates the owner account from `KAIROS_OWNER_EMAIL`, if it doesn't exist.
   The owner's Cloudflare login is linked on their first sign-in, by email.
3. Moves into `data/users/<owner id>/`:
   finance.sqlite3, conversations.sqlite3, attachments/,
   the Google Calendar token, and the agent event log.

The vault index (`chroma_db/`) and its manifests stay where they are: they
belong to the notes feature, which only the owner has, and the vault
scripts keep using them at their current paths.

Running it twice is safe: anything already moved is skipped. Stop the
backend first. On Windows a file another program has open cannot be moved;
the script then stops with the file's name, and can be run again once that
program is closed.

To undo: stop the backend, copy the backup folder's contents back into
`data/`, delete `data/users/` and `data/app.sqlite3`, and check out the
commit before this change.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from src.auth.users import create_user, get_user_by_email, normalise_email
from src.paths import PROJECT_ROOT, data_root
from src.userspace import UserScope


@dataclass
class Step:
    label: str
    source: Path
    destination: Path


@dataclass
class Report:
    owner_id: str | None = None
    created_owner: bool = False
    backup_dir: Path | None = None
    moved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


class MigrationError(Exception):
    pass


def legacy_token_path() -> Path:
    configured = os.environ.get("GOOGLE_CALENDAR_TOKEN_PATH", "").strip()
    if not configured:
        return data_root() / "google_calendar_token.json"
    path = Path(configured)
    return path if path.is_absolute() else PROJECT_ROOT / path


def plan_steps(scope: UserScope) -> list[Step]:
    root = data_root()
    return [
        Step("finance ledger", root / "finance.sqlite3", scope.finance_db),
        Step("conversations", root / "conversations.sqlite3", scope.conversations_db),
        Step("image attachments", root / "attachments", scope.attachments_dir),
        Step("Google Calendar token", legacy_token_path(), scope.google_token),
        Step("agent event log", root / "event_logs" / "agent_events.jsonl", scope.event_log),
    ]


SEEDED_TABLES = {"code_sequences", "report_settings"}


def _is_empty_database(path: Path) -> bool:
    """True for a database with tables but no rows: what a first sign-in creates."""
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        # code_sequences only holds counters, and report_settings its one
        # default row; a fresh schema seeds both.
        return all(
            connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] == 0
            for table in tables
            if table not in SEEDED_TABLES
        )
    finally:
        connection.close()


def _backup(steps: list[Step], backup_dir: Path) -> None:
    for step in steps:
        if not step.source.exists():
            continue

        target = backup_dir / step.source.name
        target.parent.mkdir(parents=True, exist_ok=True)

        if step.source.suffix == ".sqlite3":
            source = sqlite3.connect(f"{step.source.as_uri()}?mode=ro", uri=True)
            copy = sqlite3.connect(target)
            try:
                source.backup(copy)
            finally:
                copy.close()
                source.close()
        elif step.source.is_dir():
            shutil.copytree(step.source, target)
        else:
            shutil.copy2(step.source, target)


def _move(step: Step, report: Report) -> None:
    source, destination = step.source, step.destination
    destination.parent.mkdir(parents=True, exist_ok=True)

    if not source.exists():
        report.skipped.append(
            f"{step.label}: already moved" if destination.exists() else f"{step.label}: nothing to move"
        )
        return

    if destination.exists():
        if source.suffix == ".sqlite3":
            # A sign-in on the new code before migrating creates an empty one.
            if not _is_empty_database(destination):
                raise MigrationError(
                    f"{step.label}: both {source} and {destination} hold data. "
                    "Merge them by hand; nothing has been moved for this item."
                )
            destination.unlink()
        elif source.is_dir():
            for item in source.iterdir():
                if (destination / item.name).exists():
                    raise MigrationError(f"{step.label}: {destination / item.name} already exists.")
            for item in source.iterdir():
                os.replace(item, destination / item.name)
            source.rmdir()
            report.moved.append(f"{step.label}: merged into {destination}")
            return
        elif source.name.endswith(".jsonl"):
            # The old log first, then anything written since, in time order.
            combined = source.read_bytes() + destination.read_bytes()
            destination.write_bytes(combined)
            source.unlink()
            report.moved.append(f"{step.label}: merged into {destination}")
            return
        else:
            report.skipped.append(f"{step.label}: kept the newer one already at {destination}")
            return

    try:
        os.replace(source, destination)
    except PermissionError as error:
        raise MigrationError(
            f"{step.label}: {source} is open in another program. Close it and run this again."
        ) from error
    report.moved.append(f"{step.label}: {source} -> {destination}")


def migrate(owner_email: str, display_name: str | None = None, dry_run: bool = False) -> Report:
    report = Report()
    owner_email = normalise_email(owner_email)
    if not owner_email:
        raise MigrationError("Set KAIROS_OWNER_EMAIL in .env first.")

    owner = get_user_by_email(owner_email)
    if owner is not None and owner.role != "owner":
        raise MigrationError(f"{owner_email} already has an account, but not as the owner.")

    if dry_run:
        scope = UserScope(owner.id if owner else "<new owner id>")
        report.owner_id = owner.id if owner else None
        report.created_owner = owner is None
        for step in plan_steps(scope):
            if step.source.exists():
                report.moved.append(f"{step.label}: {step.source} -> {step.destination}")
            else:
                report.skipped.append(f"{step.label}: nothing at {step.source}")
        return report

    steps_to_back_up = plan_steps(UserScope(owner.id if owner else "pending"))
    if any(step.source.exists() for step in steps_to_back_up):
        report.backup_dir = data_root() / f"backup-{datetime.now():%Y%m%d-%H%M%S}"
        _backup(steps_to_back_up, report.backup_dir)

    if owner is None:
        owner = create_user(owner_email, "owner", display_name)
        report.created_owner = True
    report.owner_id = owner.id

    # Deliberately not ensure_user_space(): it would create empty databases
    # where the real ones are about to go.
    scope = UserScope(owner.id)
    scope.root.mkdir(parents=True, exist_ok=True)
    for step in plan_steps(scope):
        _move(step, report)

    return report


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Move pre-accounts data into the owner's folder.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen; change nothing.")
    parser.add_argument("--display-name", help="The owner's name, as the greeting shows it.")
    args = parser.parse_args()

    try:
        report = migrate(os.environ.get("KAIROS_OWNER_EMAIL", ""), args.display_name, args.dry_run)
    except MigrationError as error:
        print(f"Stopped: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    heading = "Dry run, nothing changed." if args.dry_run else "Done."
    print(heading)
    if report.created_owner:
        print(f"Owner account: {'would be created' if args.dry_run else 'created'}")
    if report.owner_id:
        print(f"Owner id: {report.owner_id}")
    if report.backup_dir:
        print(f"Backup: {report.backup_dir}")
    for line in report.moved:
        print(f"  {'would move' if args.dry_run else 'moved'}  {line}")
    for line in report.skipped:
        print(f"  skipped     {line}")


if __name__ == "__main__":
    main()
