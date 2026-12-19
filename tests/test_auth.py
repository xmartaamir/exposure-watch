"""Tests for step 1: password hashing, signup, login, protected dashboard.

Run from the project root:
    pip install pytest httpx
    python -m pytest tests/ -v

Each test uses a fresh temporary SQLite database, so tests never touch
your real data.
"""

import os
import sys
import tempfile
from pathlib import Path

# Point the app at a throwaway database BEFORE importing it.
_tmp = tempfile.mkdtemp(prefix="exposure-watch-test-")
os.environ["DATABASE_PATH"] = str(Path(_tmp) / "test.db")
os.environ["SECRET_KEY"] = "test-secret-key"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from app import auth, database, security
from app.main import app


@pytest.fixture()
def client():
    database.init_db()
    # follow_redirects=False so tests can assert on redirect responses.
    return TestClient(app, follow_redirects=False)


# --- Password hashing -------------------------------------------------------

def test_password_is_hashed_not_stored_plain():
    stored = security.hash_password("correct horse battery")
    assert "correct horse battery" not in stored
    assert stored.startswith("pbkdf2_sha256$")


def test_verify_password_accepts_correct_and_rejects_wrong():
    stored = security.hash_password("s3cret-password")
    assert security.verify_password("s3cret-password", stored) is True
    assert security.verify_password("wrong-password", stored) is False


def test_same_password_hashes_differently_each_time():
    # Random salt per hash -> identical passwords must not look identical.
    assert security.hash_password("password123") != security.hash_password("password123")


def test_session_token_round_trip_and_tamper_proof():
    token = security.create_session_token(42)
    assert security.read_session_token(token) == 42
    # Editing the user id breaks the signature.
    assert security.read_session_token("43." + token.split(".", 1)[1]) is None
    assert security.read_session_token("garbage") is None
    assert security.read_session_token(None) is None


# --- Signup / login flows ---------------------------------------------------

def test_landing_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "See your risk before attackers do" in response.text


def test_signup_then_dashboard_then_logout(client):
    response = client.post(
        "/signup",
        data={"email": "aamir@example.com", "password": "password123",
              "confirm_password": "password123"},
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert "exposure_watch_session" in response.headers.get("set-cookie", "")

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "aamir@example.com" in dashboard.text

    client.post("/logout")
    assert client.get("/dashboard").status_code == 303  # bounced to login


def test_signup_validation_errors(client):
    # Bad email
    r = client.post("/signup", data={"email": "not-an-email",
                                     "password": "password123",
                                     "confirm_password": "password123"})
    assert r.status_code == 400 and "valid email" in r.text
    # Short password
    r = client.post("/signup", data={"email": "a@b.com", "password": "short",
                                     "confirm_password": "short"})
    assert r.status_code == 400 and "at least 8" in r.text
    # Mismatched passwords
    r = client.post("/signup", data={"email": "a@b.com", "password": "password123",
                                     "confirm_password": "password124"})
    assert r.status_code == 400 and "do not match" in r.text


def test_duplicate_signup_is_rejected(client):
    data = {"email": "dup@example.com", "password": "password123",
            "confirm_password": "password123"}
    assert client.post("/signup", data=data).status_code == 303
    client.post("/logout")
    r = client.post("/signup", data=data)
    assert r.status_code == 400 and "already exists" in r.text


def test_login_correct_and_wrong_password(client):
    client.post("/signup", data={"email": "login@example.com",
                                 "password": "password123",
                                 "confirm_password": "password123"})
    client.post("/logout")

    wrong = client.post("/login", data={"email": "login@example.com",
                                        "password": "wrong-password"})
    assert wrong.status_code == 401
    assert "Invalid email or password" in wrong.text

    right = client.post("/login", data={"email": "login@example.com",
                                        "password": "password123"})
    assert right.status_code == 303
    assert right.headers["location"] == "/dashboard"


def test_dashboard_requires_login(client):
    response = client.get("/dashboard")
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_rate_limit():
    # Five failures lock the (email, IP) pair for the window.
    for _ in range(auth.MAX_FAILURES):
        auth.record_failed_login("victim@example.com", "1.2.3.4")
    assert auth.is_rate_limited("victim@example.com", "1.2.3.4") is True
    # A different IP is not locked out.
    assert auth.is_rate_limited("victim@example.com", "5.6.7.8") is False
    auth.clear_failed_logins("victim@example.com", "1.2.3.4")
