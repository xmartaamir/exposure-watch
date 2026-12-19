"""Password hashing and session tokens.

Everything here uses only the Python standard library:

- Passwords are hashed with PBKDF2-HMAC-SHA256 (600,000 iterations, a fresh
  random salt per user). The plain password is NEVER stored anywhere.
- Login sessions are a small signed token stored in an HttpOnly cookie:
  the token carries the user id + expiry, and an HMAC signature stops anyone
  from forging or editing it without knowing SECRET_KEY.
"""

import base64
import hashlib
import hmac
import secrets
import time

from . import config

# OWASP-recommended iteration count for PBKDF2-HMAC-SHA256 (2023+).
PBKDF2_ITERATIONS = 600_000


# --------------------------------------------------------------------------
# Password hashing
# --------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hash a password for storage.

    Returns a self-describing string:  pbkdf2_sha256$iterations$salt$hash
    (salt and hash are base64). Storing the parameters next to the hash lets
    us raise the iteration count later without breaking old passwords.
    """
    salt = secrets.token_bytes(16)  # unique random salt per user
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Check a login attempt against the stored hash.

    Uses hmac.compare_digest so the comparison takes constant time
    (prevents timing attacks that guess the hash byte by byte).
    """
    try:
        algorithm, iterations, salt_b64, digest_b64 = stored_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations)
        )
    except (ValueError, TypeError):
        return False  # malformed stored hash -> treat as no match
    return hmac.compare_digest(candidate, expected)


# --------------------------------------------------------------------------
# Signed session tokens (stored in a cookie)
# --------------------------------------------------------------------------

def _sign(payload: str) -> str:
    """HMAC-SHA256 signature of `payload`, base64url-encoded."""
    signature = hmac.new(
        config.SECRET_KEY.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")


def create_session_token(user_id: int) -> str:
    """Build a session token:  <user_id>.<expiry_unix_time>.<signature>"""
    expiry = int(time.time()) + config.SESSION_MAX_AGE
    payload = f"{user_id}.{expiry}"
    return f"{payload}.{_sign(payload)}"


def read_session_token(token: str | None) -> int | None:
    """Validate a session token. Return the user id, or None if invalid.

    A token is valid only if the signature matches AND it has not expired.
    """
    if not token:
        return None
    try:
        user_id_str, expiry_str, signature = token.rsplit(".", 2)
        payload = f"{user_id_str}.{expiry_str}"
        # Constant-time compare so attackers can't forge signatures by timing.
        if not hmac.compare_digest(signature, _sign(payload)):
            return None
        if int(expiry_str) < int(time.time()):
            return None  # expired
        return int(user_id_str)
    except (ValueError, TypeError):
        return None
