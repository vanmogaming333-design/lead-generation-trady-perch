"""Login gate for the dashboard — one shared ID/password, not a full user system.

Credentials are set locally via set_credentials.py (never typed into the app,
never committed to git) and stored in .env as a salted PBKDF2 hash — the
plaintext password is never written anywhere. Failed attempts are tracked in
a local file rather than st.session_state, so a lockout can't be bypassed
just by opening a new browser tab or clearing cookies.
"""

import hashlib
import hmac
import json
import os
import time
from pathlib import Path

import streamlit as st

LOCKOUT_FILE = Path(__file__).parent / ".auth_lockout.json"
MAX_ATTEMPTS = 5
ATTEMPT_WINDOW_SECONDS = 15 * 60
LOCKOUT_SECONDS = 15 * 60
PBKDF2_ITERATIONS = 200_000


def hash_password(password, salt_hex):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), PBKDF2_ITERATIONS
    ).hex()


def _load_lockout_state():
    try:
        return json.loads(LOCKOUT_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"failed_attempts": 0, "first_failed_at": 0, "locked_until": 0}


def _save_lockout_state(state):
    LOCKOUT_FILE.write_text(json.dumps(state))


def _record_failed_attempt():
    state = _load_lockout_state()
    now = time.time()
    if now - state.get("first_failed_at", 0) > ATTEMPT_WINDOW_SECONDS:
        state["failed_attempts"] = 0
        state["first_failed_at"] = now
    state["failed_attempts"] += 1
    if state["failed_attempts"] >= MAX_ATTEMPTS:
        state["locked_until"] = now + LOCKOUT_SECONDS
    _save_lockout_state(state)
    return state


def _clear_lockout_state():
    if LOCKOUT_FILE.exists():
        _save_lockout_state({"failed_attempts": 0, "first_failed_at": 0, "locked_until": 0})


def _seconds_locked_remaining():
    state = _load_lockout_state()
    return max(0, int(state.get("locked_until", 0) - time.time()))


def _verify_credentials(username_input, password_input):
    expected_username = os.getenv("AUTH_USERNAME", "")
    expected_hash = os.getenv("AUTH_PASSWORD_HASH", "")
    salt = os.getenv("AUTH_SALT", "")
    if not expected_username or not expected_hash or not salt:
        return False
    username_ok = hmac.compare_digest(username_input.strip().encode(), expected_username.encode())
    candidate_hash = hash_password(password_input, salt)
    password_ok = hmac.compare_digest(candidate_hash, expected_hash)
    return username_ok and password_ok


def require_login():
    """Call once, right after st.set_page_config(), before rendering anything else."""
    if st.session_state.get("authenticated"):
        return

    if not os.getenv("AUTH_USERNAME") or not os.getenv("AUTH_PASSWORD_HASH"):
        st.title("Lead Finder")
        st.error(
            "No login ID/password is set up yet. On the server, run "
            "`python set_credentials.py` locally, then restart the app."
        )
        st.stop()

    st.title("🔒 Lead Finder")
    st.subheader("Login required")

    remaining = _seconds_locked_remaining()
    if remaining > 0:
        minutes = remaining // 60 + 1
        st.error(f"Too many failed attempts. Try again in about {minutes} minute(s).")
        st.stop()

    with st.form("login_form"):
        username_input = st.text_input("ID")
        password_input = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")

    if submitted:
        if _verify_credentials(username_input, password_input):
            _clear_lockout_state()
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            state = _record_failed_attempt()
            left = max(0, MAX_ATTEMPTS - state["failed_attempts"])
            if left == 0:
                st.error("Too many failed attempts. Locked for 15 minutes.")
            else:
                st.error(f"Incorrect ID or password. {left} attempt(s) left before lockout.")

    st.stop()


def render_logout_button():
    if st.session_state.get("authenticated") and st.button("Log out"):
        st.session_state["authenticated"] = False
        st.rerun()
