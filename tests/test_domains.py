"""Tests for step 2: adding domains + DNS TXT ownership verification.

Run from the project root:
    pip install pytest httpx
    python -m pytest tests/ -v

DNS is faked in these tests (monkeypatch): a real verification SUCCESS
needs a domain whose DNS we control, so instead we replace
domains.lookup_txt_records with a function returning known records.
That tests our logic end to end — token matching, status changes,
friendly failures — without touching the real internet.
"""

import os
import sys
import tempfile
from pathlib import Path

# Point the app at a throwaway database BEFORE importing it.
_tmp = tempfile.mkdtemp(prefix="exposure-watch-test-")
os.environ.setdefault("DATABASE_PATH", str(Path(_tmp) / "test.db"))
os.environ.setdefault("SECRET_KEY", "test-secret-key")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dns.exception
import dns.resolver
import pytest
from fastapi.testclient import TestClient

from app import database, domains
from app.main import app


@pytest.fixture()
def client():
    database.init_db()
    domains._verify_attempts.clear()  # fresh rate-limit state per test
    return TestClient(app, follow_redirects=False)


def signup(client, email):
    """Create an account and stay logged in (client keeps the cookie)."""
    r = client.post(
        "/signup",
        data={"email": email, "password": "password123",
              "confirm_password": "password123"},
    )
    assert r.status_code == 303
    return r


# --- Normalizing + validation ----------------------------------------------

def test_normalize_domain_cleans_pasted_urls():
    assert domains.normalize_domain("https://www.YourCompany.com/pricing?x=1") \
        == "yourcompany.com"
    assert domains.normalize_domain("  example.com.  ") == "example.com"
    assert domains.normalize_domain("example.com:8080") == "example.com"
    assert domains.normalize_domain("HTTP://WWW.EXAMPLE.COM") == "example.com"


def test_validate_domain_accepts_real_domains():
    for good in ["example.com", "sub.example.co.uk", "my-shop.io", "a.bc"]:
        assert domains.validate_domain(good) is None, good


def test_validate_domain_rejects_bad_input():
    for bad in ["", "localhost", "not a domain.com", "under_score.com",
                "-bad.com", "bad-.com", "example.c", "example.123",
                "192.168.1.1", "999.999.999.999"]:
        assert domains.validate_domain(bad) is not None, bad


def test_ip_address_gets_plain_language_error():
    assert "IP address" in domains.validate_domain("192.168.1.1")


# --- Adding domains ---------------------------------------------------------

def test_add_domain_shows_txt_instructions(client):
    signup(client, "adder@example.com")
    r = client.post("/domains/add", data={"domain": "https://www.myshop.com/"})
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert page.status_code == 200
    assert "myshop.com" in page.text
    assert "AWAITING VERIFICATION" in page.text
    assert "_exposure-watch" in page.text
    assert "exposure-watch-verify=" in page.text


def test_add_invalid_and_duplicate_domain(client):
    signup(client, "dupes@example.com")
    bad = client.post("/domains/add", data={"domain": "not a domain"})
    assert bad.status_code == 400

    assert client.post("/domains/add",
                       data={"domain": "shop.example.com"}).status_code == 303
    again = client.post("/domains/add", data={"domain": "www.shop.example.com"})
    assert again.status_code == 400
    assert "already on your dashboard" in again.text


def test_each_domain_gets_a_unique_token(client):
    signup(client, "tokens@example.com")
    # Step 4: Free is 1 domain, so this multi-domain user is Pro.
    database.set_user_plan(
        database.get_user_by_email("tokens@example.com")["id"], "pro")
    client.post("/domains/add", data={"domain": "one.example.com"})
    client.post("/domains/add", data={"domain": "two.example.com"})
    user = database.get_user_by_email("tokens@example.com")
    rows = database.list_domains(user["id"])
    tokens = {row["verification_token"] for row in rows}
    assert len(rows) == 2 and len(tokens) == 2
    assert all(len(t) >= 24 for t in tokens)


def test_dashboard_lists_domains_with_pills(client):
    signup(client, "lister@example.com")
    client.post("/domains/add", data={"domain": "listed.example.com"})
    dash = client.get("/dashboard")
    assert "listed.example.com" in dash.text
    assert "AWAITING VERIFICATION" in dash.text
    assert "VERIFY NOW" in dash.text


def test_adding_domain_requires_login(client):
    r = client.post("/domains/add", data={"domain": "example.com"})
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


# --- Ownership isolation ----------------------------------------------------

def test_users_cannot_see_or_touch_each_others_domains(client):
    signup(client, "owner@example.com")
    r = client.post("/domains/add", data={"domain": "mine.example.com"})
    domain_url = r.headers["location"]  # /domains/<id>
    client.post("/logout")

    signup(client, "stranger@example.com")
    # Cannot view the instructions page...
    view = client.get(domain_url)
    assert view.status_code == 303
    assert "mine.example.com" not in client.get("/dashboard").text
    # ...cannot verify it, cannot delete it.
    assert client.post(domain_url + "/verify").status_code == 303
    assert client.post(domain_url + "/delete").status_code == 303

    owner = database.get_user_by_email("owner@example.com")
    rows = database.list_domains(owner["id"])
    assert len(rows) == 1 and rows[0]["domain"] == "mine.example.com"


# --- Verification (mocked DNS) ----------------------------------------------

def _add_and_get_row(client, email, domain):
    signup(client, email)
    client.post("/domains/add", data={"domain": domain})
    user = database.get_user_by_email(email)
    return user, database.list_domains(user["id"])[0]


def test_verify_success_with_mocked_dns(client, monkeypatch):
    user, row = _add_and_get_row(client, "winner@example.com", "win.example.com")

    def fake_lookup(host):
        assert host == "_exposure-watch.win.example.com"
        return [domains.txt_value(row["verification_token"])]

    monkeypatch.setattr(domains, "lookup_txt_records", fake_lookup)
    r = client.post(f"/domains/{row['id']}/verify")
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert "VERIFIED" in page.text
    assert "Ownership confirmed" in page.text
    assert database.get_domain_by_id(user["id"], row["id"])["verified_at"]


def test_verify_record_not_found_yet(client, monkeypatch):
    user, row = _add_and_get_row(client, "waiter@example.com", "wait.example.com")
    monkeypatch.setattr(domains, "lookup_txt_records", lambda host: [])
    r = client.post(f"/domains/{row['id']}/verify")
    page = client.get(r.headers["location"])
    assert "Record not found yet" in page.text
    assert "AWAITING VERIFICATION" in page.text
    assert database.get_domain_by_id(user["id"], row["id"])["verified_at"] is None


def test_verify_wrong_token_does_not_verify(client, monkeypatch):
    user, row = _add_and_get_row(client, "wrong@example.com", "wrong.example.com")
    monkeypatch.setattr(
        domains, "lookup_txt_records",
        lambda host: ["exposure-watch-verify=someone-elses-token"],
    )
    verified, message = domains.verify_domain(user["id"], row["id"])
    assert verified is False
    assert "not found yet" in message


def test_verify_dns_errors_never_crash(client, monkeypatch):
    user, row = _add_and_get_row(client, "dnserr@example.com", "err.example.com")

    def nxdomain(host):
        raise dns.resolver.NXDOMAIN()

    monkeypatch.setattr(domains, "lookup_txt_records", nxdomain)
    verified, message = domains.verify_domain(user["id"], row["id"])
    assert verified is False and "not found yet" in message

    def timeout(host):
        raise dns.exception.Timeout()

    monkeypatch.setattr(domains, "lookup_txt_records", timeout)
    verified, message = domains.verify_domain(user["id"], row["id"])
    assert verified is False and "could not check DNS" in message


def test_verify_rate_limit(client, monkeypatch):
    user, row = _add_and_get_row(client, "spammy@example.com", "spam.example.com")
    monkeypatch.setattr(domains, "lookup_txt_records", lambda host: [])
    for _ in range(domains.MAX_VERIFY_ATTEMPTS):
        domains.verify_domain(user["id"], row["id"])
    verified, message = domains.verify_domain(user["id"], row["id"])
    assert verified is False
    assert "Too many verification attempts" in message


# --- Deleting ----------------------------------------------------------------

def test_delete_domain(client):
    user, row = _add_and_get_row(client, "deleter@example.com", "gone.example.com")
    r = client.post(f"/domains/{row['id']}/delete")
    assert r.status_code == 303
    assert database.list_domains(user["id"]) == []
    assert "gone.example.com" not in client.get("/dashboard").text
