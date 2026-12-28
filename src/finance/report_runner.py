"""
Sending whatever finance reports are due, for every user.

Run daily by the `kairos-reports` scheduled task. Each run is idempotent:
the delivery log's unique key means a period is sent at most once per
channel, so running twice, or catching up after the PC was off, never
doubles an email. A failed send is retried by the next run, as long as the
period is still inside its catch-up window.

Nobody is emailed before accepting the current terms, which are where the
reports are explained. One user's failure is logged and never stops the
others.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from src.auth.context import acting_as
from src.auth.terms import TERMS_VERSION
from src.auth.users import User, list_users
from src.finance.auto_debit import post_due
from src.finance.report_store import get_delivery, get_settings, record_delivery
from src.finance.reports import KINDS, FinanceReport, ReportKind, build_report, is_due, latest_period
from src.notify import mailer
from src.notify.pdf import pdf_filename, render_pdf
from src.notify.render import build_message, render
from src.notify.skins import get_skin
from src.userspace import scope_for

Sender = Callable[..., None]


@dataclass(frozen=True)
class Outcome:
    email: str
    kind: str
    period_start: date | None
    status: str  # sent | failed | skipped | dry-run
    detail: str = ""

    def line(self) -> str:
        period = self.period_start.isoformat() if self.period_start else "-"
        return f"{self.status:8} {self.kind:8} {period}  {self.email}  {self.detail}".rstrip()


def compose(report: FinanceReport, skin_name: str, mode: str, recipient: str, sender: str, test: bool = False):
    """The finished message for one report: HTML, charts and PDF."""
    skin = get_skin(skin_name, mode)
    rendered = render(report, skin, test=test)
    pdf = render_pdf(report, skin, test=test)
    return build_message(rendered, sender=sender, recipient=recipient, pdf=pdf, pdf_name=pdf_filename(report))


def send_report(
    user: User,
    kind: ReportKind,
    period: tuple[date, date],
    db_path: Path,
    test: bool = False,
    send: Sender | None = None,
) -> FinanceReport:
    """Build, render and send one report to the user's own address. Raises on failure."""
    settings = get_settings(db_path)
    smtp = mailer.load_settings()
    report = build_report(kind, period[0], period[1], db_path=db_path)
    message = compose(report, settings.skin, settings.mode, recipient=user.email, sender=smtp.sender, test=test)
    (send or mailer.send)(message, smtp)
    return report


def run_due_reports(
    today: date | None = None,
    dry_run: bool = False,
    only_user: str | None = None,
    only_kind: ReportKind | None = None,
    force: bool = False,
    send: Sender | None = None,
    users: list[User] | None = None,
) -> list[Outcome]:
    """
    Send every due report. `force` ignores the on/off settings, the catch-up
    window and the sent log, for a manual send of the latest period. It does
    not override the terms: that consent is the user's to give.
    """
    today = today or date.today()
    send = send or mailer.send
    outcomes: list[Outcome] = []

    if not dry_run and not mailer.email_available():
        return [Outcome("-", "-", None, "failed", f"Email is not set up: {', '.join(mailer.missing_settings())} missing.")]

    for user in users if users is not None else list_users():
        if user.disabled_at is not None:
            continue
        if only_user and user.email.lower() != only_user.lower():
            continue
        if user.terms_version != TERMS_VERSION:
            outcomes.append(Outcome(user.email, "-", None, "skipped", "has not accepted the current terms"))
            continue
        try:
            # No request here to say whose tokens the report's AI text uses.
            with acting_as(user):
                outcomes += _run_for_user(user, today, dry_run, only_kind, force, send)
        except Exception as error:  # one user's problem must not stop the rest
            outcomes.append(Outcome(user.email, "-", None, "failed", mailer.describe_error(error)))

    return outcomes


def _run_for_user(
    user: User,
    today: date,
    dry_run: bool,
    only_kind: ReportKind | None,
    force: bool,
    send: Sender,
) -> list[Outcome]:
    db_path = scope_for(user).finance_db
    settings = get_settings(db_path)
    outcomes: list[Outcome] = []

    # So a report is complete even if its reader has not opened the app since
    # an auto debit came due.
    if not dry_run:
        post_due(ignore_backoff=True, db_path=db_path)

    for kind in KINDS:
        if only_kind and kind != only_kind:
            continue
        start, end = latest_period(kind, today)

        if not force:
            if not settings.email_enabled or not settings.kind_enabled(kind):
                continue
            if not is_due(kind, end, today):
                continue
            existing = get_delivery(kind, start, "email", db_path=db_path)
            if existing is not None and existing.status == "sent":
                continue

        try:
            report = build_report(kind, start, end, db_path=db_path, narrate=not dry_run)
            if report.is_empty and not force:
                # Someone who does not use the ledger gets no empty reports.
                outcomes.append(Outcome(user.email, kind, start, "skipped", "no transactions in the period"))
                continue
            if dry_run:
                outcomes.append(
                    Outcome(user.email, kind, start, "dry-run", f"{report.transaction_count} txns, would email {user.email}")
                )
                continue
            smtp = mailer.load_settings()
            message = compose(report, settings.skin, settings.mode, recipient=user.email, sender=smtp.sender)
            send(message, smtp)
        except Exception as error:
            detail = mailer.describe_error(error)
            if not dry_run:
                record_delivery(kind, start, end, "email", detail, db_path=db_path)
            outcomes.append(Outcome(user.email, kind, start, "failed", detail))
            continue

        record_delivery(kind, start, end, "email", None, db_path=db_path)
        outcomes.append(Outcome(user.email, kind, start, "sent", f"{report.transaction_count} txns"))

    return outcomes


def stamp() -> str:
    return datetime.now().isoformat(timespec="seconds")
