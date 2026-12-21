"""
Sending mail over SMTP, configured entirely from `.env`.

The provider is Sender.net's transactional SMTP today, but nothing here knows
that: any SMTP relay works by changing these settings.

    KAIROS_SMTP_HOST      smtp.sender.net
    KAIROS_SMTP_PORT      587 (STARTTLS); 2525 if 587 is blocked; 465 for implicit TLS
    KAIROS_SMTP_USER      the SMTP user's name
    KAIROS_SMTP_PASSWORD  its password (not the REST API token)
    KAIROS_MAIL_FROM      Kairos <reports@zhanliang.dev>, on the domain verified with the provider

The connection is always encrypted: implicit TLS on 465, STARTTLS otherwise,
and a server that will not upgrade is an error rather than a plaintext send.
"""

from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

TIMEOUT_SECONDS = 30

_KEYS = ("KAIROS_SMTP_HOST", "KAIROS_SMTP_PORT", "KAIROS_SMTP_USER", "KAIROS_SMTP_PASSWORD", "KAIROS_MAIL_FROM")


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
    return [key for key in _KEYS if not os.environ.get(key, "").strip()]


def email_available() -> bool:
    return not missing_settings()


def load_settings() -> SmtpSettings:
    missing = missing_settings()
    if missing:
        raise MailNotConfigured(f"Email is not set up: {', '.join(missing)} missing from .env.")
    try:
        port = int(os.environ["KAIROS_SMTP_PORT"].strip())
    except ValueError as error:
        raise MailNotConfigured("KAIROS_SMTP_PORT must be a number.") from error

    from src.notify.render import display_sender

    return SmtpSettings(
        host=os.environ["KAIROS_SMTP_HOST"].strip(),
        port=port,
        user=os.environ["KAIROS_SMTP_USER"].strip(),
        password=os.environ["KAIROS_SMTP_PASSWORD"].strip(),
        sender=display_sender(os.environ["KAIROS_MAIL_FROM"].strip()),
    )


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
        return "The mail server rejected the SMTP username or password."
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(error, smtplib.SMTPSenderRefused):
        return "The mail server refused the sender address; check KAIROS_MAIL_FROM is on the verified domain."
    if isinstance(error, (TimeoutError, OSError)) and not isinstance(error, smtplib.SMTPException):
        return f"Could not reach the mail server ({type(error).__name__})."
    return f"{type(error).__name__}: {str(error)[:200]}"
