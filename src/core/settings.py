"""
Every setting Kairos reads from the environment or `.env`.

A setting left empty counts as not set. API keys that a library reads for
itself, such as GOOGLE_API_KEY, are not listed here.
"""

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FRONTEND_URL = "https://kairos.zhanliang.dev"


class Settings(BaseSettings):
    """Each field is read from the environment variable of the same name, in capitals."""

    model_config = SettingsConfigDict(env_ignore_empty=True, str_strip_whitespace=True)

    # Where things are
    kairos_data_dir: str = ""
    kairos_frontend_url: str = ""
    vault_path: str = ""

    # Accounts and sign-in
    kairos_owner_email: str = ""
    kairos_dev_user_email: str = ""
    cf_access_team_domain: str = ""
    cf_access_aud: str = ""

    # Google Calendar
    google_calendar_id: str = "primary"
    google_oauth_web_client_secrets_path: str = ""
    google_oauth_redirect_uri: str = ""

    # Email. The port stays text, so that a typing mistake there breaks only
    # email and not every other setting.
    kairos_smtp_host: str = ""
    kairos_smtp_port: str = ""
    kairos_smtp_user: str = ""
    kairos_smtp_password: str = ""
    kairos_mail_from: str = ""

    # Models
    conversation_title_model: str = DEFAULT_MODEL
    image_digest_model: str = DEFAULT_MODEL
    finance_report_model: str = DEFAULT_MODEL


def get_settings() -> Settings:
    """The settings as they are now. Read on each call, so a test can change one."""
    return Settings()
