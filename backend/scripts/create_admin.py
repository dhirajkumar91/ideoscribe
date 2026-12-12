"""Create an administrator account, or promote an existing account to admin.

Sign-up on the website only creates normal users, so the first admin is made
here, on the server:

    python scripts/create_admin.py --email admin@example.com --name "Ideoscribe Team"

The password is read from the ADMIN_PASSWORD environment variable, or asked
for interactively; it is never taken from the command line, so it does not
end up in shell history. If the account already exists it is made an active
admin; add --reset-password to also replace its password.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from auth.repository import (  # noqa: E402
    EmailTakenError,
    create_user,
    get_user_for_login,
    set_password,
    update_user,
)
from auth.security import email_error, normalize_email, password_error  # noqa: E402
from database.models.user import ROLE_ADMIN  # noqa: E402


def _read_password():
    password = os.getenv("ADMIN_PASSWORD")
    if password:
        return password
    password = getpass.getpass("Admin password: ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return password


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", default=os.getenv("ADMIN_EMAIL"), help="defaults to ADMIN_EMAIL")
    parser.add_argument("--name", default=os.getenv("ADMIN_NAME", "Administrator"))
    parser.add_argument("--reset-password", action="store_true", help="replace the password of an existing account")
    args = parser.parse_args()

    email = normalize_email(args.email)
    problem = email_error(email)
    if problem:
        sys.exit(f"{problem} Pass --email or set ADMIN_EMAIL.")

    existing = get_user_for_login(email)
    if existing is None:
        password = _read_password()
        problem = password_error(password)
        if problem:
            sys.exit(problem)
        try:
            create_user(email, args.name, password, role=ROLE_ADMIN)
        except EmailTakenError:
            sys.exit("That email was registered at the same moment; run the script again.")
        print(f"Created admin account {email}.")
        return

    update_user(existing["id"], role=ROLE_ADMIN, is_active=True)
    message = f"{email} already existed; it is now an active admin."
    if args.reset_password:
        password = _read_password()
        problem = password_error(password)
        if problem:
            sys.exit(problem)
        set_password(existing["id"], password)
        message += " Password replaced."
    print(message)


if __name__ == "__main__":
    main()
