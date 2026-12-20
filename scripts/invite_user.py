"""
Manage who may have a Kairos account.

    uv run python -m scripts.invite_user someone@gmail.com
    uv run python -m scripts.invite_user someone@gmail.com --revoke
    uv run python -m scripts.invite_user --list

An invite lets that email get an account on their first sign-in. It does
not get them past Cloudflare Access: while Access guards the API, add the
email to the Access policy too, and to the Google OAuth test users if they
will connect a calendar.

Revoking removes the invite and switches the account off. Their folder and
history stay on disk.
"""

import argparse

from dotenv import load_dotenv

from src.auth.users import init_app_db, invite, list_invites, list_users, revoke


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Invite or revoke a Kairos user.")
    parser.add_argument("email", nargs="?", help="Email address to invite or revoke.")
    parser.add_argument("--revoke", action="store_true", help="Remove the invite and switch the account off.")
    parser.add_argument("--list", action="store_true", help="Show invites and accounts.")
    args = parser.parse_args()

    init_app_db()

    if args.list:
        print("Invites:")
        for row in list_invites():
            state = f"accepted {row['accepted_at']}" if row["accepted_at"] else "not used yet"
            print(f"  {row['email']}  ({state})")
        print("Accounts:")
        for user in list_users():
            state = f"disabled {user.disabled_at}" if user.disabled_at else "active"
            print(f"  {user.email}  {user.role}  {state}")
        return

    if not args.email:
        parser.error("give an email, or --list")

    if args.revoke:
        changed = revoke(args.email)
        print(f"Revoked {args.email}." if changed else f"{args.email} had no invite or active account.")
    else:
        added = invite(args.email)
        print(f"Invited {args.email}." if added else f"{args.email} was already invited.")


if __name__ == "__main__":
    main()
