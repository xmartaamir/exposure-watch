"""Configuration for Exposure Watch.

All settings come from environment variables so secrets never live in code.
For local development the defaults below work out of the box; in production
set a real SECRET_KEY (see .env.example).
"""

import os
from pathlib import Path

# Project root = the folder that contains the "app" package.
BASE_DIR = Path(__file__).resolve().parent.parent

# Secret used to sign login cookies. CHANGE THIS in production:
#   export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me-in-production")

# Where the SQLite database file lives. Docker Compose points this at a
# volume (/app/data/exposure_watch.db) so data survives container restarts.
DATABASE_PATH = os.environ.get(
    "DATABASE_PATH", str(BASE_DIR / "data" / "exposure_watch.db")
)

# How long a login session stays valid (7 days, in seconds).
SESSION_MAX_AGE = 7 * 24 * 60 * 60

# Name of the cookie that carries the signed session token.
SESSION_COOKIE = "exposure_watch_session"

def _env_int(name: str, default: int) -> int:
    """Read an int env var, falling back to the default on bad input."""
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# --- Step 4: plans, daily scans, alerts ------------------------------------

# Admin token that may grant/revoke Pro (header: X-Admin-Token). Empty =
# admin granting is disabled; nobody can self-upgrade. There is no checkout
# yet, so in a demo Pro is granted by an admin with this token, or by
# setting users.plan='pro' directly in the database.
ADMIN_TOKEN = os.environ.get("EXPOSURE_WATCH_ADMIN_TOKEN", "")

# How often the background scheduler scans verified Pro domains.
# Default: once a day. Set to 0 to disable automatic scans entirely.
DAILY_SCAN_INTERVAL_SECONDS = _env_int("DAILY_SCAN_INTERVAL_SECONDS", 24 * 60 * 60)

# Short wait after startup before the first scheduler pass, so the server
# is fully up (and a just-restarted server does not scan instantly).
DAILY_SCAN_INITIAL_DELAY_SECONDS = _env_int("DAILY_SCAN_INITIAL_DELAY_SECONDS", 5)

# SMTP for alert emails. If SMTP_HOST or SMTP_FROM is empty, alerts are
# still stored in the database (and logged) but no email is sent -- the
# app never pretends an email went out when it did not.
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = _env_int("SMTP_PORT", 587)
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "")
SMTP_USE_TLS = _env_bool("SMTP_USE_TLS", True)
