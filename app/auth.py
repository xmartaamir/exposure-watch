"""Signup / login logic: validation, rate limiting, authentication.

The web routes in main.py stay thin — they collect form data and call the
functions here, which return either a user row or a friendly error message.
"""

import re
import sqlite3
import time
from collections import defaultdict

from . import database, security

# Simple, permissive email check: something@something.something
# (Real proof of ownership comes later via the DNS TXT verification step.)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MIN_PASSWORD_LENGTH = 8

# --- Login rate limiting ---------------------------------------------------
# Remember failed login attempts per (email, IP). After MAX_FAILURES failures
# inside WINDOW_SECONDS, further attempts are refused for a while. This slows
# down password-guessing bots. In-memory is fine for step 1 (it resets when
# the server restarts); a shared store can come later if we scale out.
MAX_FAILURES = 5
WINDOW_SECONDS = 10 * 60  # 10 minutes
_failed_logins: dict[str, list[float]] = defaultdict(list)


def _rate_limit_key(email: str, ip: str) -> str:
    return f"{email.lower()}|{ip}"


def _recent_failures(key: str) -> list[float]:
    """Failure timestamps still inside the window (older ones are dropped)."""
    cutoff = time.time() - WINDOW_SECONDS
    _failed_logins[key] = [t for t in _failed_logins[key] if t > cutoff]
    return _failed_logins[key]


def is_rate_limited(email: str, ip: str) -> bool:
    return len(_recent_failures(_rate_limit_key(email, ip))) >= MAX_FAILURES


def record_failed_login(email: str, ip: str) -> None:
    _recent_failures(_rate_limit_key(email, ip)).append(time.time())


def clear_failed_logins(email: str, ip: str) -> None:
    _failed_logins.pop(_rate_limit_key(email, ip), None)


# --- Validation ------------------------------------------------------------

def validate_signup(email: str, password: str, confirm_password: str) -> str | None:
    """Return an error message, or None if the signup input is acceptable."""
    if not EMAIL_PATTERN.match(email):
        return "Please enter a valid email address."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if password != confirm_password:
        return "Passwords do not match. Please type them again."
    return None


# --- Actions ---------------------------------------------------------------

def signup(email: str, password: str, confirm_password: str):
    """Create an account. Returns (user_id, error_message).

    Exactly one of the two values is set: user_id on success, error on failure.
    """
    email = email.strip().lower()
    error = validate_signup(email, password, confirm_password)
    if error:
        return None, error
    try:
        user_id = database.create_user(email, security.hash_password(password))
    except sqlite3.IntegrityError:
        return None, "An account with this email already exists. Try logging in."
    return user_id, None


def login(email: str, password: str, ip: str):
    """Check credentials. Returns (user_row, error_message).

    The error is deliberately vague ("Invalid email or password") so the
    response never reveals whether an email is registered.
    """
    email = email.strip().lower()
    if is_rate_limited(email, ip):
        return None, "Too many failed attempts. Please wait 10 minutes and try again."

    user = database.get_user_by_email(email)
    # Note: we verify the password even when the user does not exist would
    # leak timing info; for step 1 the vague message + rate limit is enough.
    if user is None or not security.verify_password(password, user["password_hash"]):
        record_failed_login(email, ip)
        return None, "Invalid email or password."

    clear_failed_logins(email, ip)
    return user, None
