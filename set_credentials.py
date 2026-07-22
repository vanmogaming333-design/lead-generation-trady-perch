"""Run this locally (python set_credentials.py) to set the dashboard's login
ID and password.

Only a salted hash of the password is written to .env — never the plaintext —
and the password itself never leaves this machine (not typed into the app,
not sent anywhere, not visible in any UI). Re-run any time to change it.
"""

import getpass
import secrets
from pathlib import Path

from auth import hash_password

ENV_PATH = Path(__file__).parent / ".env"
KEYS = ("AUTH_USERNAME", "AUTH_SALT", "AUTH_PASSWORD_HASH")


def _update_env(new_values):
    lines = ENV_PATH.read_text().splitlines() if ENV_PATH.exists() else []
    seen = set()
    updated = []
    for line in lines:
        key = line.split("=", 1)[0] if "=" in line else None
        if key in new_values:
            updated.append(f"{key}={new_values[key]}")
            seen.add(key)
        else:
            updated.append(line)
    for key in KEYS:
        if key not in seen:
            updated.append(f"{key}={new_values[key]}")
    ENV_PATH.write_text("\n".join(updated) + "\n")


def main():
    print("Set the dashboard's login ID and password.")
    print("(Your password won't be echoed to the screen, and never leaves this machine.)\n")

    username = input("Choose a login ID: ").strip()
    if not username:
        raise SystemExit("ID can't be empty.")

    password = getpass.getpass("Choose a password: ")
    confirm = getpass.getpass("Confirm password: ")
    if not password:
        raise SystemExit("Password can't be empty.")
    if password != confirm:
        raise SystemExit("Passwords didn't match — run again.")
    if len(password) < 8:
        print("Warning: that's a short password. Longer + random is much harder to guess.")

    salt = secrets.token_hex(16)
    pw_hash = hash_password(password, salt)

    _update_env({"AUTH_USERNAME": username, "AUTH_SALT": salt, "AUTH_PASSWORD_HASH": pw_hash})
    print(f"\nDone. Login credentials saved to {ENV_PATH}.")
    print("Restart the app (or redeploy) for the change to take effect.")


if __name__ == "__main__":
    main()
