"""Tests for step 3: SSL / SPF / DMARC checks + the report page.

Run from the project root:
    pip install pytest httpx
    python -m pytest tests/ -v

Network is faked (monkeypatch): checks.lookup_txt_records and
checks.fetch_certificate are replaced with functions returning known
records/certificates. That tests every status rule — passed, expires
soon, at risk, could not check — without touching the real internet.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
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

from app import checks, database, domains
from app.main import app


@pytest.fixture()
def client():
    database.init_db()
    domains._verify_attempts.clear()  # fresh rate-limit state per test
    checks._scan_attempts.clear()
    return TestClient(app, follow_redirects=False)


def signup(client, email):
    r = client.post(
        "/signup",
        data={"email": email, "password": "password123",
              "confirm_password": "password123"},
    )
    assert r.status_code == 303
    return r


def add_domain(client, email, domain, verified=False):
    """Sign up, add a domain, optionally mark it verified directly."""
    signup(client, email)
    client.post("/domains/add", data={"domain": domain})
    user = database.get_user_by_email(email)
    row = database.list_domains(user["id"])[0]
    if verified:
        database.mark_domain_verified(user["id"], row["id"])
        row = database.get_domain_by_id(user["id"], row["id"])
    return user, row


def fake_dns(monkeypatch, records_by_host):
    """Replace DNS with a dict: host -> list of TXT records (or exception)."""
    def lookup(host):
        value = records_by_host.get(host, [])
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(checks, "lookup_txt_records", lookup)


def fake_cert(monkeypatch, days_left=None, error=None):
    """Replace the TLS connection with a known certificate (or failure)."""
    def fetch(domain):
        if error is not None:
            raise error
        return {
            "issuer": "Let's Encrypt",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=days_left),
        }
    monkeypatch.setattr(checks, "fetch_certificate", fetch)


# --- SSL status logic --------------------------------------------------------

def test_ssl_valid_certificate_passes(monkeypatch):
    fake_cert(monkeypatch, days_left=90)
    result = checks.check_ssl("example.com")
    assert result.status == checks.PASSED
    assert "Let's Encrypt" in result.detail
    assert result.fix_steps == []


def test_ssl_expiring_within_30_days_warns(monkeypatch):
    fake_cert(monkeypatch, days_left=10)
    result = checks.check_ssl("example.com")
    assert result.status == checks.EXPIRES_SOON
    assert "10 days" in result.explanation
    assert result.fix_steps  # renewal steps given


def test_ssl_expired_certificate_is_at_risk(monkeypatch):
    fake_cert(monkeypatch,
              error=checks.CertificateInvalid("certificate has expired"))
    result = checks.check_ssl("example.com")
    assert result.status == checks.AT_RISK
    assert "expired" in result.explanation
    assert result.fix_steps


def test_ssl_self_signed_certificate_is_at_risk(monkeypatch):
    fake_cert(monkeypatch,
              error=checks.CertificateInvalid("self-signed certificate"))
    result = checks.check_ssl("example.com")
    assert result.status == checks.AT_RISK
    assert "not trusted" in result.explanation


def test_ssl_unreachable_is_could_not_check(monkeypatch):
    fake_cert(monkeypatch, error=checks.CheckUnavailable("timed out"))
    result = checks.check_ssl("example.com")
    assert result.status == checks.COULD_NOT_CHECK


# --- SPF status logic --------------------------------------------------------

def test_spf_strict_and_softfail_pass(monkeypatch):
    for ending in ("-all", "~all"):
        fake_dns(monkeypatch,
                 {"example.com": [f"v=spf1 include:_spf.google.com {ending}"]})
        assert checks.check_spf("example.com").status == checks.PASSED


def test_spf_missing_is_at_risk(monkeypatch):
    fake_dns(monkeypatch, {"example.com": ["some-other-txt-record"]})
    result = checks.check_spf("example.com")
    assert result.status == checks.AT_RISK
    assert result.fix_steps


def test_spf_plus_all_and_question_all_are_at_risk(monkeypatch):
    for ending in ("+all", "?all", "all"):
        fake_dns(monkeypatch, {"example.com": [f"v=spf1 {ending}"]})
        assert checks.check_spf("example.com").status == checks.AT_RISK, ending


def test_spf_multiple_records_are_at_risk(monkeypatch):
    fake_dns(monkeypatch, {"example.com": ["v=spf1 -all", "v=spf1 ~all"]})
    result = checks.check_spf("example.com")
    assert result.status == checks.AT_RISK
    assert "More than one" in result.explanation


def test_spf_dns_failure_is_could_not_check(monkeypatch):
    fake_dns(monkeypatch, {"example.com": dns.exception.Timeout()})
    assert checks.check_spf("example.com").status == checks.COULD_NOT_CHECK
    # NXDOMAIN means "no such name" = no SPF record = at risk, not unknown.
    fake_dns(monkeypatch, {"example.com": dns.resolver.NXDOMAIN()})
    assert checks.check_spf("example.com").status == checks.AT_RISK


# --- DMARC status logic ------------------------------------------------------

def test_dmarc_reject_and_quarantine_pass(monkeypatch):
    for policy in ("reject", "quarantine"):
        fake_dns(monkeypatch, {
            "_dmarc.example.com": [f"v=DMARC1; p={policy}; rua=mailto:a@example.com"],
        })
        assert checks.check_dmarc("example.com").status == checks.PASSED


def test_dmarc_none_is_at_risk(monkeypatch):
    fake_dns(monkeypatch,
             {"_dmarc.example.com": ["v=DMARC1; p=none; rua=mailto:a@example.com"]})
    result = checks.check_dmarc("example.com")
    assert result.status == checks.AT_RISK
    assert "monitoring mode" in result.explanation
    assert result.fix_steps


def test_dmarc_missing_is_at_risk(monkeypatch):
    fake_dns(monkeypatch, {"_dmarc.example.com": dns.resolver.NXDOMAIN()})
    result = checks.check_dmarc("example.com")
    assert result.status == checks.AT_RISK
    assert "pretending to be your company" in result.explanation


def test_dmarc_dns_failure_is_could_not_check(monkeypatch):
    fake_dns(monkeypatch, {"_dmarc.example.com": dns.exception.Timeout()})
    assert checks.check_dmarc("example.com").status == checks.COULD_NOT_CHECK


# --- Scanning rules (integration) --------------------------------------------

def test_unverified_domain_cannot_be_scanned(client):
    user, row = add_domain(client, "unverified@example.com", "raw.example.com")
    r = client.post(f"/domains/{row['id']}/scan")
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert "not verified yet" in page.text
    scan, results = database.get_latest_scan(user["id"], row["id"])
    assert scan is None and results == []


def test_scan_persists_and_report_renders_three_cards(client, monkeypatch):
    user, row = add_domain(client, "scanner@example.com", "scan.example.com",
                           verified=True)
    fake_dns(monkeypatch, {
        "_dmarc.scan.example.com": ["v=DMARC1; p=none"],
        "scan.example.com": ["v=spf1 include:_spf.google.com -all"],
    })
    fake_cert(monkeypatch, days_left=12)

    r = client.post(f"/domains/{row['id']}/scan")
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert page.status_code == 200
    # Three cards, landing order, with the right verdicts.
    assert "Email impersonation" in page.text and "AT RISK" in page.text
    assert "SSL certificate" in page.text and "EXPIRES SOON" in page.text
    assert "SPF record" in page.text and "PASSED" in page.text
    assert "How to fix it" in page.text
    assert "Last checked" in page.text
    assert "RUN CHECKS AGAIN" in page.text

    # Results were stored, in order, with fix steps.
    scan, results = database.get_latest_scan(user["id"], row["id"])
    assert [r["check_key"] for r in results] == ["dmarc", "ssl", "spf"]
    assert [r["status"] for r in results] == ["at_risk", "expires_soon", "passed"]
    assert results[0]["fix_steps"] and results[2]["fix_steps"] == []

    # Dashboard shows the compact summary.
    dash = client.get("/dashboard")
    assert "EMAIL: AT RISK" in dash.text
    assert "SSL: EXPIRES SOON" in dash.text
    assert "SPF: PASSED" in dash.text
    assert "REPORT" in dash.text


def test_report_before_first_scan_offers_run_checks(client):
    user, row = add_domain(client, "fresh@example.com", "fresh.example.com",
                           verified=True)
    page = client.get(f"/domains/{row['id']}/report")
    assert page.status_code == 200
    assert "RUN CHECKS" in page.text
    assert "Last checked" not in page.text


def test_users_cannot_scan_or_read_each_others_reports(client, monkeypatch):
    user, row = add_domain(client, "owner3@example.com", "mine3.example.com",
                           verified=True)
    fake_dns(monkeypatch, {})
    fake_cert(monkeypatch, days_left=90)
    client.post(f"/domains/{row['id']}/scan")
    client.post("/logout")

    signup(client, "stranger3@example.com")
    view = client.get(f"/domains/{row['id']}/report")
    assert view.status_code == 303
    assert "mine3.example.com" not in client.get("/dashboard").text
    assert client.post(f"/domains/{row['id']}/scan").status_code == 303
    # The owner's scan is untouched; no second scan was created.
    scan, _ = database.get_latest_scan(user["id"], row["id"])
    assert scan is not None


def test_scan_rate_limit(client, monkeypatch):
    user, row = add_domain(client, "spammy3@example.com", "spam3.example.com",
                           verified=True)
    fake_dns(monkeypatch, {})
    fake_cert(monkeypatch, days_left=90)
    for _ in range(checks.MAX_SCANS):
        results, error = checks.run_checks(user["id"], row["id"])
        assert error is None
    results, error = checks.run_checks(user["id"], row["id"])
    assert results is None
    assert "wait 10 minutes" in error


def test_deleting_domain_removes_its_scans(client, monkeypatch):
    user, row = add_domain(client, "deleter3@example.com", "gone3.example.com",
                           verified=True)
    fake_dns(monkeypatch, {})
    fake_cert(monkeypatch, days_left=90)
    client.post(f"/domains/{row['id']}/scan")
    assert database.get_latest_scan(user["id"], row["id"])[0] is not None
    client.post(f"/domains/{row['id']}/delete")
    assert database.get_latest_scan(user["id"], row["id"]) == (None, [])
