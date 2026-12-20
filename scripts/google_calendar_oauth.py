"""
Connect the owner's Google Calendar from this PC, without the web app.

The usual way, for anyone, is the Connect button on the Kairos home page.
This script is the fallback for the owner: it uses the Desktop OAuth client
(`GOOGLE_OAUTH_CLIENT_SECRETS_PATH`), opens a browser on this machine, and
saves the token in the owner's folder.

    uv run python -m scripts.google_calendar_oauth
"""

import os

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

from src.tools.google_calendar import SCOPES
from src.userspace import owner_scope

load_dotenv()

scope = owner_scope()
if scope is None:
    raise SystemExit("The owner has no account yet. Run scripts/migrate_to_multiuser.py first.")

flow = InstalledAppFlow.from_client_secrets_file(
    os.environ["GOOGLE_OAUTH_CLIENT_SECRETS_PATH"],
    scopes=SCOPES,
)
creds = flow.run_local_server(port=0)

scope.google_token.write_text(creds.to_json(), encoding="utf-8")
print(f"Saved Google Calendar token to {scope.google_token}")
