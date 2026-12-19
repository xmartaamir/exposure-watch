"""Tests for step 4: Free/Pro plans, daily scans, alerts, history, PDF.

Network is faked (monkeypatch), same as step 3. Pro is granted the
demo way: database.set_user_plan(...) directly, or the admin token.
There is no checkout and no self-upgrade -- that is tested too.
"""

import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="exposure-watch-test-")
os.environ.setdefault("DATABASE_PATH", str(Path(_tmp) / "test.db"))
os.environ.setdefault("SECRET_KEY", "test-secret-key")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from app import alerts, checks, config, database, domains, scheduler
from app.main import app


@pytest.fixture()
def client():
    database.init_db()
    domains._verify_attempts.clear()
    checks._scan_attempts.clear()
    return TestClient(app, follow_redirects=False)


def signup(client, email):
    r = client.post(
        "/signup",
        data={"email": email, "password": "password123",
              "confirm_password": "password123"},
    )
    assert r.status_code == 303
    return database.get_user_by_email(email)


def add_domain(client, user, domain, verified=False):
    r = client.post("/domains/add", data={"domain": domain})
    assert r.status_code == 303, r.text
    row = database.get_domain_for_user(user["id"], domain)
    if verified:
        database.mark_domain_verified(user["id"], row["id"])
        row = database.get_domain_by_id(user["id"], row["id"])
    return row


def make_pro(user):
    database.set_user_plan(user["id"], "pro")
    return database.get_user_by_id(user["id"])


def fake_network(monkeypatch, dmarc="v=DMARC1; p=reject"):
    """All checks pass, unless dmarc=None (record missing -> at risk)."""
    def lookup(host):
        if host.startswith("_dmarc."):
            return [dmarc] if dmarc else []
        return ["v=spf1 include:_spf.google.com -all"]
    monkeypatch.setattr(checks, "lookup_txt_records", lookup)
    monkeypatch.setattr(
        checks, "fetch_certificate",
        lambda domain: {
            "issuer": "Let's Encrypt",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=90),
        },
    )


# --- Plans -------------------------------------------------------------------

def test_new_users_default_to_free(client):
    user = signup(client, "step4-free@example.com")
    assert user["plan"] == "free"
    assert database.user_is_pro(user) is False
    r = client.get("/pro")
    assert r.status_code == 200
    assert r.json()["plan"] == "free"
    assert r.json()["free_domain_limit"] == 1


def test_plan_migration_on_old_database(client, monkeypatch, tmp_path):
    """A steps 1-3 database (no plan column) migrates safely."""
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    conn.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute(
        "INSERT INTO users (email, password_hash) VALUES ('old@example.com', 'x')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, "DATABASE_PATH", str(old_db))
    database.init_db()
    database.init_db()  # safe to run again
    user = database.get_user_by_email("old@example.com")
    assert user["plan"] == "free"
    # alerts table + scans.source arrived too
    with database.get_connection() as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        scan_cols = {r[1] for r in conn.execute("PRAGMA table_info(scans)")}
    assert "alerts" in tables and "source" in scan_cols


def test_free_plan_one_domain_max(client):
    user = signup(client, "step4-limit@example.com")
    add_domain(client, user, "step4-one.example.com")
    r = client.post("/domains/add", data={"domain": "step4-two.example.com"})
    assert r.status_code == 400
    assert "Free plan includes 1 domain" in r.text
    assert database.count_domains(user["id"]) == 1


def test_pro_plan_multiple_domains(client):
    user = make_pro(signup(client, "step4-multi@example.com"))
    for name in ("step4-a.example.com", "step4-b.example.com",
                 "step4-c.example.com"):
        add_domain(client, user, name)
    assert database.count_domains(user["id"]) == 3


def test_pro_unlock_is_locked_no_self_upgrade(client, monkeypatch):
    user = signup(client, "step4-unlock@example.com")
    monkeypatch.setattr(config, "ADMIN_TOKEN", "")
    r = client.post("/pro/unlock")
    assert r.status_code == 403
    assert "Pro unlocks after payment" in r.json()["message"]
    assert database.get_user_by_id(user["id"])["plan"] == "free"

    # Even with an admin token configured, a wrong/absent token fails.
    monkeypatch.setattr(config, "ADMIN_TOKEN", "test-admin-token")
    assert client.post("/pro/unlock").status_code == 403
    assert client.post(
        "/pro/unlock", headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert database.get_user_by_id(user["id"])["plan"] == "free"

    # The admin (payment confirmed offline) can unlock.
    r = client.post("/pro/unlock", headers={"X-Admin-Token": "test-admin-token"})
    assert r.status_code == 200 and r.json()["plan"] == "pro"
    assert database.get_user_by_id(user["id"])["plan"] == "pro"


def test_admin_plan_route_requires_token(client, monkeypatch):
    user = signup(client, "step4-admin@example.com")
    monkeypatch.setattr(config, "ADMIN_TOKEN", "test-admin-token")
    url = f"/admin/users/{user['id']}/plan"
    assert client.post(url, data={"plan": "pro"}).status_code == 403
    r = client.post(url, data={"plan": "pro"},
                    headers={"X-Admin-Token": "test-admin-token"})
    assert r.status_code == 200
    assert database.get_user_by_id(user["id"])["plan"] == "pro"
    r = client.post(url, data={"plan": "free"},
                    headers={"X-Admin-Token": "test-admin-token"})
    assert r.status_code == 200
    assert database.get_user_by_id(user["id"])["plan"] == "free"


# --- History + alerts + PDF gating -------------------------------------------

def test_history_and_alerts_are_pro_gated(client, monkeypatch):
    user = signup(client, "step4-history@example.com")
    row = add_domain(client, user, "step4-history.example.com", verified=True)
    fake_network(monkeypatch)
    assert client.post(f"/domains/{row['id']}/scan").status_code == 303

    r = client.get(f"/domains/{row['id']}/history")
    assert r.status_code == 403
    assert r.json()["locked"] is True
    assert "Scan history is a Pro feature" in r.json()["message"]
    assert client.get("/alerts").status_code == 403

    make_pro(user)
    r = client.get(f"/domains/{row['id']}/history")
    assert r.status_code == 200
    history = r.json()["history"]
    assert len(history) == 1
    assert history[0]["source"] == "manual"
    assert [x["status"] for x in history[0]["results"]] == ["passed"] * 3
    assert client.get("/alerts").status_code == 200


def test_pdf_report_gating_and_content(client, monkeypatch):
    user = signup(client, "step4-pdf@example.com")
    row = add_domain(client, user, "step4-pdf.example.com", verified=True)
    fake_network(monkeypatch, dmarc=None)  # DMARC at risk, rest passed
    client.post(f"/domains/{row['id']}/scan")

    r = client.get(f"/domains/{row['id']}/report.pdf")
    assert r.status_code == 403
    assert not r.content.startswith(b"%PDF")

    make_pro(user)
    r = client.get(f"/domains/{row['id']}/report.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF")
    for expected in (b"step4-pdf.example.com", b"Email impersonation",
                     b"AT RISK", b"SSL certificate", b"PASSED",
                     b"How to fix it", b"Last checked"):
        assert expected in r.content, expected


def test_pdf_without_scan_is_honest_409(client):
    user = make_pro(signup(client, "step4-pdf-empty@example.com"))
    row = add_domain(client, user, "step4-pdf-empty.example.com", verified=True)
    r = client.get(f"/domains/{row['id']}/report.pdf")
    assert r.status_code == 409
    assert "Run the checks first" in r.json()["message"]


# --- Alerts on status change ---------------------------------------------------

def test_alert_created_on_status_change_pro_only(client, monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "")
    user = make_pro(signup(client, "step4-alert@example.com"))
    row = add_domain(client, user, "step4-alert.example.com", verified=True)

    fake_network(monkeypatch)  # everything passed
    client.post(f"/domains/{row['id']}/scan")
    assert database.list_alerts(user["id"]) == []  # first scan: no baseline

    fake_network(monkeypatch, dmarc=None)  # DMARC record disappears
    client.post(f"/domains/{row['id']}/scan")
    rows = database.list_alerts(user["id"])
    assert len(rows) == 1
    assert rows[0]["check_key"] == "dmarc"
    assert rows[0]["old_status"] == "passed"
    assert rows[0]["new_status"] == "at_risk"
    # No SMTP configured: stored/logged only, never claimed as emailed.
    assert rows[0]["email_status"] == "not_configured"
    assert "changed from PASSED to AT RISK" in rows[0]["message"]

    r = client.get("/alerts")
    assert r.status_code == 200
    assert r.json()["alerts"][0]["domain"] == "step4-alert.example.com"

    # Same status again -> no duplicate alert.
    client.post(f"/domains/{row['id']}/scan")
    assert len(database.list_alerts(user["id"])) == 1


def test_free_scan_status_change_creates_no_alert(client, monkeypatch):
    user = signup(client, "step4-noalert@example.com")
    row = add_domain(client, user, "step4-noalert.example.com", verified=True)
    fake_network(monkeypatch)
    client.post(f"/domains/{row['id']}/scan")
    fake_network(monkeypatch, dmarc=None)
    client.post(f"/domains/{row['id']}/scan")
    assert database.list_alerts(user["id"]) == []


def test_alert_email_sent_via_smtp_when_configured(client, monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"], sent["port"] = host, port

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            sent["tls"] = True

        def login(self, username, password):
            sent["login"] = username

        def send_message(self, message):
            sent["message"] = message

    monkeypatch.setattr(alerts.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_FROM", "alerts@example.com")
    monkeypatch.setattr(config, "SMTP_USERNAME", "alerts@example.com")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "not-a-real-password")

    user = make_pro(signup(client, "step4-email@example.com"))
    row = add_domain(client, user, "step4-email.example.com", verified=True)
    fake_network(monkeypatch)
    client.post(f"/domains/{row['id']}/scan")
    fake_network(monkeypatch, dmarc=None)
    client.post(f"/domains/{row['id']}/scan")

    rows = database.list_alerts(user["id"])
    assert len(rows) == 1 and rows[0]["email_status"] == "sent"
    assert sent["host"] == "smtp.example.com" and sent["tls"] is True
    assert sent["message"]["To"] == "step4-email@example.com"
    assert "step4-email.example.com" in sent["message"]["Subject"]


# --- Scheduler -----------------------------------------------------------------

def test_scheduler_scans_verified_pro_domains_only(client, monkeypatch):
    fake_network(monkeypatch)
    pro = make_pro(signup(client, "step4-sched@example.com"))
    pro_row = add_domain(client, pro, "step4-sched.example.com", verified=True)
    add_domain(client, pro, "step4-sched-unverified.example.com")  # unverified
    free = signup(client, "step4-sched-free@example.com")
    # signup switched the session; free domain belongs to the free user
    free_row = add_domain(client, free, "step4-sched-free.example.com",
                          verified=True)

    summary = scheduler.run_daily_scans()
    assert pro_row["id"] in summary["domain_ids"]
    assert free_row["id"] not in summary["domain_ids"]
    scan, results = database.get_latest_scan(pro["id"], pro_row["id"])
    assert scan is not None and scan["source"] == "daily"
    assert [r["status"] for r in results] == ["passed"] * 3
    assert database.get_latest_scan(free["id"], free_row["id"]) == (None, [])

    # Not due again within the interval; force re-scans.
    summary = scheduler.run_daily_scans()
    assert pro_row["id"] not in summary["domain_ids"]
    assert summary["skipped_not_due"] >= 1
    summary = scheduler.run_daily_scans(force=True)
    assert pro_row["id"] in summary["domain_ids"]


def test_scheduled_scan_rejected_for_free_user(client, monkeypatch):
    fake_network(monkeypatch)
    user = signup(client, "step4-sched-reject@example.com")
    row = add_domain(client, user, "step4-sched-reject.example.com",
                     verified=True)
    results, error = checks.run_checks(
        user["id"], row["id"], source="daily", scheduled=True)
    assert results is None
    assert "Pro feature" in error


def test_scheduler_disabled_when_interval_zero(monkeypatch):
    monkeypatch.setattr(config, "DAILY_SCAN_INTERVAL_SECONDS", 0)
    assert scheduler.start_scheduler() is None
