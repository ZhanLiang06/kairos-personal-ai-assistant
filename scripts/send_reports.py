"""
Send the scheduled finance reports, or preview them.

    uv run python -m scripts.send_reports                 # send whatever is due (the daily task)
    uv run python -m scripts.send_reports --dry-run       # say what would be sent, send nothing
    uv run python -m scripts.send_reports --user me@x.com --kind weekly --force
                                                          # send the latest weekly report now
    uv run python -m scripts.send_reports --preview       # write the design previews

`--preview` renders the latest weekly and monthly report in every skin to
`data/report-previews/` as HTML (with its chart images) and PDF. It works on a
temporary copy of the owner's ledger, so it never writes to real data, and it
sends nothing.
"""

from __future__ import annotations

import argparse
import base64
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from src.finance.report_runner import run_due_reports, stamp  # noqa: E402
from src.finance.reports import KINDS, build_report, latest_period  # noqa: E402
from src.notify.pdf import render_pdf  # noqa: E402
from src.notify.render import render  # noqa: E402
from src.notify.skins import MODES, SKINS, get_skin  # noqa: E402
from src.paths import data_root  # noqa: E402


def _owner_ledger() -> Path:
    import sqlite3

    app_db = data_root() / "app.sqlite3"
    connection = sqlite3.connect(f"{app_db.as_uri()}?mode=ro", uri=True)
    try:
        row = connection.execute(
            "SELECT id FROM users WHERE role = 'owner' ORDER BY created_at LIMIT 1"
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise SystemExit("No owner account found.")
    return data_root() / "users" / row[0] / "finance.sqlite3"


def _add_demo_budgets(copy: Path, today: date) -> None:
    """Budgets and a goal on the preview copy only, so their layout can be reviewed."""
    from decimal import Decimal

    from src.finance import service, summary
    from src.finance.money import from_minor_units

    start, end = latest_period("monthly", today)
    period = summary.summarize(start, end, fill_empty_days=False, db_path=copy)
    spending = [entry for entry in period.by_category if entry.expense_minor > 0][:3]
    for entry, ratio in zip(spending, (Decimal("0.8"), Decimal("1.05"), Decimal("1.6"))):
        limit = (from_minor_units(entry.expense_minor) / ratio).quantize(Decimal("1"))
        service.set_budget(start, entry.category, max(limit, Decimal("1")), db_path=copy)
    service.set_goal(start, target_income="5000", target_savings="1000", db_path=copy)


def preview(
    ledger: Path | None,
    out_dir: Path,
    today: date,
    modes: list[str],
    narrate: bool,
    demo_budgets: bool = False,
) -> None:
    from src.db.finance_sqlite import init_finance_db

    source = ledger or _owner_ledger()
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "finance.sqlite3"
        shutil.copyfile(source, copy)
        init_finance_db(copy)  # brings the copy to the current schema
        if demo_budgets:
            _add_demo_budgets(copy, today)

        for kind in KINDS:
            start, end = latest_period(kind, today)
            report = build_report(kind, start, end, db_path=copy, narrate=narrate)
            for skin_name in SKINS:
                for mode in modes:
                    skin = get_skin(skin_name, mode)
                    stem = f"{skin_name}-{mode}-{kind}"
                    rendered = render(report, skin)
                    # Charts are inlined as data URIs so the preview is one
                    # self-contained file, like the email it stands in for.
                    html = rendered.html
                    for name, png in rendered.images.items():
                        encoded = base64.b64encode(png).decode("ascii")
                        html = html.replace(f"cid:{{{name}}}", f"data:image/png;base64,{encoded}")
                    (out_dir / f"{stem}.html").write_text(html, encoding="utf-8")
                    (out_dir / f"{stem}.pdf").write_bytes(render_pdf(report, skin))
                    print(f"{stem}: {rendered.subject}")

    print(f"Previews written to {out_dir}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="report what would be sent; send nothing")
    parser.add_argument("--user", help="only this account's email")
    parser.add_argument("--kind", choices=KINDS, help="only weekly or monthly")
    parser.add_argument("--force", action="store_true", help="send the latest period even if off, early, late or sent")
    parser.add_argument("--today", type=date.fromisoformat, help="pretend today is this date (YYYY-MM-DD)")
    parser.add_argument("--preview", action="store_true", help="write HTML and PDF previews in every skin")
    parser.add_argument("--ledger", type=Path, help="with --preview: the finance.sqlite3 to read (copied first)")
    parser.add_argument("--modes", default="dark,light", help="with --preview: comma-separated modes")
    parser.add_argument("--no-narrate", action="store_true", help="with --preview: skip the AI commentary")
    parser.add_argument("--demo-budgets", action="store_true", help="with --preview: add sample budgets and a goal to the copy")
    args = parser.parse_args(argv)

    today = args.today or date.today()

    if args.preview:
        modes = [mode for mode in args.modes.split(",") if mode in MODES]
        preview(
            args.ledger,
            data_root() / "report-previews",
            today,
            modes,
            narrate=not args.no_narrate,
            demo_budgets=args.demo_budgets,
        )
        return 0

    print(f"[{stamp()}] Finance reports for {today.isoformat()}{' (dry run)' if args.dry_run else ''}")
    outcomes = run_due_reports(
        today=today,
        dry_run=args.dry_run,
        only_user=args.user,
        only_kind=args.kind,
        force=args.force,
    )
    for outcome in outcomes:
        print(f"[{stamp()}] {outcome.line()}")
    if not outcomes:
        print(f"[{stamp()}] Nothing due.")

    return 1 if any(outcome.status == "failed" for outcome in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
