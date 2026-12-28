"""
Sending mail over SMTP, configured entirely from `.env`.

The provider is the owner's Gmail account today, but nothing here knows that:
any SMTP server works by changing these settings.

    KAIROS_SMTP_HOST      smtp.gmail.com
    KAIROS_SMTP_PORT      587 (STARTTLS); 465 for implicit TLS
    KAIROS_SMTP_USER      the full Gmail address
    KAIROS_SMTP_PASSWORD  a Google app password, not the account's own password
    KAIROS_MAIL_FROM      Kairos <the same Gmail address>

The connection is always encrypted: implicit TLS on 465, STARTTLS otherwise,
and a server that will not upgrade is an error rather than a plaintext send.
"""

from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from src.core.settings import get_settings

TIMEOUT_SECONDS = 30

_REQUIRED = ("kairos_smtp_host", "kairos_smtp_port", "kairos_smtp_user", "kairos_smtp_password", "kairos_mail_from")


class MailNotConfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    user: str
    password: str
    sender: str


def missing_settings() -> list[str]:
    """Which settings are absent. Names only: values are never read out."""
    settings = get_settings()
    return [name.upper() for name in _REQUIRED if not getattr(settings, name)]


def email_available() -> bool:
    return not missing_settings()


def load_settings() -> SmtpSettings:
    missing = missing_settings()
    if missing:
        raise MailNotConfigured(f"Email is not set up: {', '.join(missing)} missing from .env.")
    settings = get_settings()
    try:
        port = int(settings.kairos_smtp_port)
    except ValueError as error:
        raise MailNotConfigured("KAIROS_SMTP_PORT must be a number.") from error

    host = settings.kairos_smtp_host
    password = settings.kairos_smtp_password
    if host.lower() == "smtp.gmail.com":
        # Google shows an app password in four groups, and copying it can bring
        # non-breaking spaces along, which smtplib cannot encode.
        password = "".join(password.split())

    return SmtpSettings(
        host=host,
        port=port,
        user=settings.kairos_smtp_user,
        password=password,
        sender=_display_sender(settings.kairos_mail_from),
    )


def _display_sender(address: str) -> str:
    """`reports@x` -> `Kairos <reports@x>`, leaving a named address alone."""
    name, email = parseaddr(address)
    return formataddr((name or "Kairos", email))


def send(message: EmailMessage, settings: SmtpSettings | None = None) -> None:
    """Send one message. Raises on any failure; the caller records it."""
    settings = settings or load_settings()
    context = ssl.create_default_context()

    if settings.port == 465:
        with smtplib.SMTP_SSL(settings.host, settings.port, timeout=TIMEOUT_SECONDS, context=context) as server:
            server.login(settings.user, settings.password)
            server.send_message(message)
        return

    with smtplib.SMTP(settings.host, settings.port, timeout=TIMEOUT_SECONDS) as server:
        server.ehlo()
        if not server.has_extn("starttls"):
            raise smtplib.SMTPException(f"{settings.host}:{settings.port} does not offer STARTTLS; refusing to send unencrypted.")
        server.starttls(context=context)
        server.ehlo()
        server.login(settings.user, settings.password)
        server.send_message(message)


def describe_error(error: Exception) -> str:
    """A short, secret-free line for the delivery log and the settings card."""
    if isinstance(error, MailNotConfigured):
        return str(error)
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return "The mail server rejected the SMTP username or password (Gmail needs an app password)."
    if isinstance(error, UnicodeEncodeError):
        return "The SMTP username, password or an address has a character the mail server cannot accept; retype it in .env."
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(error, smtplib.SMTPSenderRefused):
        return "The mail server refused the sender address; check KAIROS_MAIL_FROM is an address this account may send from."
    if isinstance(error, (TimeoutError, OSError)) and not isinstance(error, smtplib.SMTPException):
        return f"Could not reach the mail server ({type(error).__name__})."
    return f"{type(error).__name__}: {str(error)[:200]}"
