"""SQLite database access for Exposure Watch.

We use Python's built-in sqlite3 module — no extra dependency, and the whole
database is one file, which keeps Docker and backups simple.

Step 1 added the `users` table. Step 2 adds `domains` (one row per domain
a user wants watched, with its verification token). Step 3 adds `scans`
(one row per check run) and `scan_results` (one row per check inside a
scan). Step 4 adds users.plan (free/pro), scans.source (manual/daily)
and alerts (one row per status change on a Pro domain).
"""

import json
import sqlite3
from pathlib import Path

from . import config

PLAN_FREE = "free"
PLAN_BASIC = "basic"
PLAN_STANDARD = "standard"
PLAN_PREMIUM = "premium"
PLAN_ENTERPRISE = "enterprise"
PLAN_PRO = "pro"
PLANS = (PLAN_FREE, PLAN_BASIC, PLAN_STANDARD, PLAN_PREMIUM, PLAN_ENTERPRISE, PLAN_PRO)
FREE_DOMAIN_LIMIT = 1
PLAN_FEATURES = {
 PLAN_FREE: ("manual_checks",),
 PLAN_BASIC: ("manual_checks","daily_scans"),
 PLAN_STANDARD: ("manual_checks","daily_scans","alerts"),
 PLAN_PREMIUM: ("manual_checks","daily_scans","alerts"),
 PLAN_ENTERPRISE: ("manual_checks","daily_scans","alerts","history","pdf_reports"),
 PLAN_PRO: ("manual_checks","daily_scans","alerts","history","pdf_reports"),
}
PLAN_DOMAIN_LIMITS={PLAN_FREE:1,PLAN_BASIC:3,PLAN_STANDARD:10,PLAN_PREMIUM:25,PLAN_ENTERPRISE:100,PLAN_PRO:100}
PLAN_LABELS={PLAN_FREE:"Free - 1 feature",PLAN_BASIC:"Basic - 2 features",PLAN_STANDARD:"Standard - 3 features",PLAN_PREMIUM:"Premium - 3 features",PLAN_ENTERPRISE:"Enterprise - all features",PLAN_PRO:"Enterprise - all features"}


def user_plan(user) -> str:
    """Plan of a user row/dict; anything unknown counts as free."""
    try:
        plan = user["plan"]
    except (KeyError, IndexError, TypeError):
        plan = None
    return plan if plan in PLANS else PLAN_FREE


def user_is_pro(user) -> bool:
    return user_plan(user) != PLAN_FREE

def user_has_feature(user, feature):
    return feature in PLAN_FEATURES[user_plan(user)]

def user_domain_limit(user):
    return PLAN_DOMAIN_LIMITS[user_plan(user)]


def get_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database.

    - Creates the parent folder (data/) if it does not exist yet.
    - row_factory lets us read columns by name: row["email"].
    """
    db_path = Path(config.DATABASE_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Enforce foreign keys (SQLite has them off by default).
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column(conn, table: str, column: str, ddl: str) -> None:
    """Add `column` to an existing table if it is missing (migration-safe).

    CREATE TABLE IF NOT EXISTS does nothing for a database created by an
    older step, so new columns are added explicitly. Safe every startup.
    """
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if columns and column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db() -> None:
    """Create tables if they do not exist. Safe to run on every startup."""
    with get_connection() as conn:
        _r=conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        if _r and _r[0] and 'plan' in _r[0] and "'basic'" not in _r[0]:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("ALTER TABLE users RENAME TO users_old_plan")
            conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT,email TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL,plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free','basic','standard','premium','enterprise','pro')),created_at TEXT NOT NULL DEFAULT (datetime('now')))")
            conn.execute("INSERT INTO users(id,email,password_hash,plan,created_at) SELECT id,email,password_hash,plan,created_at FROM users_old_plan")
            conn.execute("DROP TABLE users_old_plan");conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                email         TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                plan          TEXT NOT NULL DEFAULT 'free'
                              CHECK (plan IN ('free','basic','standard','premium','enterprise','pro')),
                created_at    TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        # One row per domain. verified_at stays NULL until the DNS TXT
        # check passes. UNIQUE(user_id, domain) stops the same user
        # adding one domain twice; two different users may both watch
        # the same domain (each must verify with their own token).
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS domains (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id            INTEGER NOT NULL REFERENCES users(id),
                domain             TEXT NOT NULL,
                verification_token TEXT NOT NULL,
                verified_at        TEXT,
                created_at         TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE (user_id, domain)
            )
            """
        )
        # One row per scan run. user_id is stored again here (it is also
        # reachable via domains) so every query can stay owner-scoped
        # with a simple WHERE user_id = ?. ON DELETE CASCADE: deleting
        # a domain removes its scans automatically.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scans (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                domain_id  INTEGER NOT NULL
                           REFERENCES domains(id) ON DELETE CASCADE,
                user_id    INTEGER NOT NULL REFERENCES users(id),
                source     TEXT NOT NULL DEFAULT 'manual',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        # One row per check inside a scan (dmarc / ssl / spf).
        # fix_steps is a JSON list of strings, e.g. '["Step one", ...]'.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scan_results (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id     INTEGER NOT NULL
                            REFERENCES scans(id) ON DELETE CASCADE,
                check_key   TEXT NOT NULL,
                status      TEXT NOT NULL,
                explanation TEXT NOT NULL,
                detail      TEXT NOT NULL DEFAULT '',
                fix_steps   TEXT NOT NULL DEFAULT '[]'
            )
            """
        )

        # Step 4 migrations for databases created by steps 1-3.
        _ensure_column(
            conn, "users", "plan",
            "plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free','basic','standard','premium','enterprise','pro'))",
        )
        _ensure_column(
            conn, "scans", "source",
            "source TEXT NOT NULL DEFAULT 'manual'",
        )
        # One row per status change (Pro). email_status is honest:
        # 'sent', 'failed', or 'not_configured' (no SMTP set up, so the
        # alert was stored/logged only -- never claimed as emailed).
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL REFERENCES users(id),
                domain_id    INTEGER NOT NULL
                             REFERENCES domains(id) ON DELETE CASCADE,
                scan_id      INTEGER REFERENCES scans(id) ON DELETE CASCADE,
                check_key    TEXT NOT NULL,
                old_status   TEXT NOT NULL,
                new_status   TEXT NOT NULL,
                message      TEXT NOT NULL,
                email_status TEXT NOT NULL DEFAULT 'not_configured',
                created_at   TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )


def create_user(email: str, password_hash: str) -> int:
    """Insert a new user and return its id.

    Raises sqlite3.IntegrityError if the email is already registered
    (the UNIQUE constraint above) — the caller turns that into a friendly
    "account already exists" message.
    """
    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            (email, password_hash),
        )
        return cursor.lastrowid


def get_user_by_email(email: str):
    """Return the user row for an email, or None if there is no such user."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()


def get_user_by_id(user_id: int):
    """Return the user row for an id, or None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()


# --------------------------------------------------------------------------
# Domains (step 2)
# --------------------------------------------------------------------------
# Every query below is scoped by user_id: a user can only ever see or
# change their OWN domains. Asking for someone else's domain id simply
# finds nothing, exactly as if it did not exist.

def create_domain(user_id: int, domain: str, verification_token: str) -> int:
    """Insert a new (unverified) domain and return its id."""
    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO domains (user_id, domain, verification_token) "
            "VALUES (?, ?, ?)",
            (user_id, domain, verification_token),
        )
        return cursor.lastrowid


def list_domains(user_id: int):
    """All domains belonging to a user, newest first."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM domains WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()


def get_domain_by_id(user_id: int, domain_id: int):
    """One domain by id, only if it belongs to this user. Else None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM domains WHERE id = ? AND user_id = ?",
            (domain_id, user_id),
        ).fetchone()


def get_domain_for_user(user_id: int, domain: str):
    """One domain by name for this user (duplicate check). Else None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM domains WHERE user_id = ? AND domain = ?",
            (user_id, domain),
        ).fetchone()


def mark_domain_verified(user_id: int, domain_id: int) -> None:
    """Stamp verified_at with the current UTC time."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE domains SET verified_at = datetime('now') "
            "WHERE id = ? AND user_id = ?",
            (domain_id, user_id),
        )


def delete_domain(user_id: int, domain_id: int) -> bool:
    """Delete one of the user's domains. True if a row was removed.

    Its scans and results disappear too (ON DELETE CASCADE above).
    """
    with get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM domains WHERE id = ? AND user_id = ?",
            (domain_id, user_id),
        )
        return cursor.rowcount > 0


# --------------------------------------------------------------------------
# Scans + results (step 3)
# --------------------------------------------------------------------------
# Owner-scoped like everything else: user_id is checked on every query,
# so one user can never read another user's report.

def create_scan(user_id: int, domain_id: int, results, source: str = 'manual') -> int:
    """Store one scan and its check results. Returns the scan id.

    `results` is a list of checks.CheckResult objects.
    """
    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO scans (domain_id, user_id, source) VALUES (?, ?, ?)",
            (domain_id, user_id, source),
        )
        scan_id = cursor.lastrowid
        for result in results:
            conn.execute(
                "INSERT INTO scan_results "
                "(scan_id, check_key, status, explanation, detail, fix_steps) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    scan_id,
                    result.key,
                    result.status,
                    result.explanation,
                    result.detail,
                    json.dumps(result.fix_steps),
                ),
            )
        return scan_id


def get_latest_scan(user_id: int, domain_id: int):
    """The newest scan for a domain: (scan_row, [result_dict, ...]).

    Returns (None, []) if the domain has never been scanned.
    fix_steps is converted back from JSON text into a Python list.
    """
    with get_connection() as conn:
        scan = conn.execute(
            "SELECT * FROM scans WHERE user_id = ? AND domain_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (user_id, domain_id),
        ).fetchone()
        if scan is None:
            return None, []
        rows = conn.execute(
            "SELECT * FROM scan_results WHERE scan_id = ? ORDER BY id",
            (scan["id"],),
        ).fetchall()
    results = []
    for row in rows:
        result = dict(row)
        result["fix_steps"] = json.loads(result["fix_steps"])
        results.append(result)
    return scan, results


# --------------------------------------------------------------------------
# Plans, history, alerts, scheduler queries (step 4)
# --------------------------------------------------------------------------

def set_user_plan(user_id: int, plan: str) -> bool:
    """Set a user's plan ('free'/'pro'). True if the user exists.

    This is the demo/admin path only: there is no checkout yet, and no
    route lets a signed-in user call this on themselves without the
    admin token (see main.py). Tests/demo may set it directly here.
    """
    if plan not in PLANS:
        raise ValueError(f"plan must be one of {PLANS}, got {plan!r}")
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE users SET plan = ? WHERE id = ?", (plan, user_id)
        )
        return cursor.rowcount > 0


def count_domains(user_id: int) -> int:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM domains WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row["n"]


def _results_for_scan(conn, scan_id: int):
    rows = conn.execute(
        "SELECT * FROM scan_results WHERE scan_id = ? ORDER BY id", (scan_id,)
    ).fetchall()
    results = []
    for row in rows:
        result = dict(row)
        result["fix_steps"] = json.loads(result["fix_steps"])
        results.append(result)
    return results


def get_scan_history(user_id: int, domain_id: int, limit: int = 50):
    """Past scans for one domain, newest first: [{scan, results}, ...].

    Owner-scoped like everything else. The Pro gate lives in the route;
    this just returns the data.
    """
    with get_connection() as conn:
        scans = conn.execute(
            "SELECT * FROM scans WHERE user_id = ? AND domain_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (user_id, domain_id, limit),
        ).fetchall()
        return [
            {"scan": scan, "results": _results_for_scan(conn, scan["id"])}
            for scan in scans
        ]


def create_alert(user_id, domain_id, scan_id, check_key,
                 old_status, new_status, message, email_status) -> int:
    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO alerts (user_id, domain_id, scan_id, check_key, "
            "old_status, new_status, message, email_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, domain_id, scan_id, check_key, old_status,
             new_status, message, email_status),
        )
        return cursor.lastrowid


def list_alerts(user_id: int, domain_id: int | None = None, limit: int = 50):
    """A user's alerts, newest first, with the domain name joined in."""
    query = (
        "SELECT alerts.*, domains.domain AS domain FROM alerts "
        "JOIN domains ON domains.id = alerts.domain_id "
        "WHERE alerts.user_id = ?"
    )
    params: list = [user_id]
    if domain_id is not None:
        query += " AND alerts.domain_id = ?"
        params.append(domain_id)
    query += " ORDER BY alerts.id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        return conn.execute(query, params).fetchall()


def list_verified_pro_domains():
    """Every verified domain owned by a Pro user (scheduler work list).

    Rows carry user_id, domain_id, domain and the owner's email.
    Free users are manual-scan only, so they never appear here.
    """
    with get_connection() as conn:
        return conn.execute(
            "SELECT domains.id AS domain_id, domains.user_id AS user_id, "
            "domains.domain AS domain, users.email AS email "
            "FROM domains JOIN users ON users.id = domains.user_id "
            "WHERE users.plan IN ('basic','standard','premium','enterprise','pro') AND domains.verified_at IS NOT NULL "
            "ORDER BY domains.id"
        ).fetchall()
