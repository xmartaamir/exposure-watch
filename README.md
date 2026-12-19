# Exposure Watch

**See your risk before attackers do.**

Exposure Watch is a domain security monitoring web app. You add your domain,
prove you own it, and Exposure Watch checks it every day — email impersonation
risk (DMARC), SSL certificate expiry, and SPF record — then explains every
result in plain language with exact fix steps, and emails you when something
changes.

> **Status: Step 4 of the build** — accounts (step 1), adding a domain
> and proving ownership with a DNS TXT record (step 2), the security
> checks (step 3: DMARC, SSL, SPF), and Free/Pro plans with daily
> automatic scans, status-change alerts, scan history and PDF reports
> for Pro (step 4).

## Tech stack

- **Python + FastAPI** — web framework
- **SQLite** — database (one file, via Python's built-in `sqlite3`)
- **HTML / CSS / JS** — server-rendered Jinja2 templates, no build step
- **Docker Compose** — run everything with one command

Passwords are hashed with PBKDF2-HMAC-SHA256 (600,000 iterations, random salt
per user — Python standard library, in `app/security.py`). Login sessions are
HMAC-signed cookies. No plain password is ever stored.

## Folder structure

```
exposure-watch/
├── app/
│   ├── main.py          # FastAPI app: all routes (landing, auth, dashboard, domains, report)
│   ├── auth.py          # signup/login logic, validation, login rate limiting
│   ├── domains.py       # domain validation, TXT tokens, DNS ownership check
│   ├── checks.py        # SSL / SPF / DMARC checks + plain-language fixes
│   ├── scheduler.py     # daily automatic scans for verified Pro domains
│   ├── alerts.py        # status-change alerts (stored + SMTP email)
│   ├── pdf_report.py    # downloadable PDF report (fpdf2, Pro)
│   ├── security.py      # password hashing + signed session tokens
│   ├── database.py      # SQLite access (users+plan, domains, scans, alerts)
│   ├── config.py        # settings from environment variables
│   ├── templates/       # HTML pages (base, landing, login, signup, dashboard, domain, report)
│   └── static/
│       ├── style.css    # premium Orbital Command Ring theme — hero composition exactly
│       │                #   like the approved thumbnail (9:16 stage)
│       ├── solar-sentinel-tower.jpg# approved Orbital Command Ring artwork (hero scene)
│       └── solar-sentinel.js      # live beams/sparks/ripples + 24h day/night lighting
├── tests/
│   ├── test_auth.py     # pytest tests for hashing, signup, login
│   ├── test_domains.py  # pytest tests for domains + verification (mocked DNS)
│   ├── test_checks.py   # pytest tests for SSL/SPF/DMARC (mocked network)
│   └── test_step4.py    # pytest tests for plans/daily scans/alerts/PDF
├── data/                # SQLite database file lives here (git-ignored)
├── requirements.txt     # Python dependencies
├── Dockerfile           # container image definition
├── docker-compose.yml   # one-command run
├── .env.example         # example environment variables (copy to .env)
└── README.md            # this file
```

## Run it

### Option A — Docker (easiest)

```bash
docker compose up --build
```

Then open <http://127.0.0.1:8000>. Stop with `Ctrl+C`.
Your database is kept in a Docker volume, so accounts survive restarts.

### Option B — plain Python

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then open <http://127.0.0.1:8000>. (`--reload` restarts the server whenever
you edit code — great while learning.)

## How domain verification works (step 2)

1. You add a domain, e.g. `yourcompany.com`. Exposure Watch generates a
   unique secret code for it.
2. You publish that code as a DNS **TXT record**:
   - **Type:** `TXT`
   - **Host / Name:** `_exposure-watch`
     (this creates `_exposure-watch.yourcompany.com` — it does not touch
     your website or email records)
   - **Value:** `exposure-watch-verify=<your unique code>`
3. You press **Verify now**. Exposure Watch looks up the public DNS
   record (real lookup, via `dnspython`). Only someone who controls the
   domain's DNS can publish that code, so finding it proves ownership.
4. The domain is marked **Verified** with the date. Until then it shows
   **Awaiting verification**, and no scans run on it — nobody can monitor
   a domain they do not own.

DNS changes can take minutes (sometimes hours) to spread worldwide, so
“Record not found yet” right after adding the record is normal: check the
host and value match exactly, wait, and press Verify again. Verify
attempts are rate-limited (10 per 10 minutes per domain) to prevent abuse.

## How the security checks work (step 3)

Only **verified** domains can be scanned — nobody gets to probe a domain
they have not proved they own. Press **RUN CHECKS** on the dashboard (or
on the report page) and Exposure Watch runs three real checks:

1. **Email impersonation (DMARC)** — reads the TXT record at
   `_dmarc.yourcompany.com`. `p=reject` or `p=quarantine` = **Passed**
   (fake email is refused or sent to spam). `p=none` = **At risk**
   (monitoring only, no protection). No record = **At risk** (criminals
   can send email pretending to be your company).
2. **SSL certificate** — connects to your domain on port 443, exactly
   like a browser, and reads the certificate: who issued it and when it
   expires. More than 30 days left = **Passed**; 30 days or less =
   **Expires soon**; expired, self-signed or wrong-name = **At risk**.
3. **SPF record** — reads the TXT record starting with `v=spf1` on your
   domain. Ending `-all` or `~all` = **Passed** (unauthorised senders
   are rejected or treated as suspicious). Missing, `+all`/`?all`, or
   more than one SPF record = **At risk**.

Every result shows a status pill (**Passed** green, **Expires soon**
amber, **At risk** red, **Could not check** grey), a one-line
plain-language explanation of what it means for your business, the
technical detail found (expiry date, record value), and numbered fix
steps when something is wrong. Results are stored in SQLite (`scans` +
`scan_results` tables); step 4 uses that history for daily scans,
email alerts and PDF reports. The dashboard shows a compact summary of
the last scan on each domain row.

A check never crashes the page: if DNS or the website cannot be reached,
that card says **Could not check** and you simply run the checks again
later. Scans are rate-limited (10 per 10 minutes per domain), every
network call has a short timeout, and only the exact verified domain is
ever contacted — no user-supplied ports, paths or IP addresses.

> **Testing note:** the checks make real outbound connections (DNS on
> UDP/53, HTTPS on port 443). In a restricted sandbox those may be
> blocked, and the cards will honestly show **Could not check**. On
> your own laptop or a real deployment they run for real. The automated
> tests fake the network, so every status rule is covered either way.

## Pricing tiers (Free / Basic / Standard / Premium / Enterprise)

| Tier | Features | Domain limit |
|---|---|---|
| Free | 1 feature: manual checks | 1 |
| Basic | 2 features: manual + daily automatic scans | 3 |
| Standard | 3 features: manual + daily + instant alerts | 10 |
| Premium | 3 features: manual + daily + instant alerts, higher limit | 25 |
| Enterprise (top) | All features: manual, daily, alerts, scan history, PDF reports | 100 |

Legacy `pro` plan = Enterprise (all features).

New accounts start on Free (`users.plan = 'free'`; existing databases
are migrated automatically on startup). The background scheduler starts
with the app, scans every **verified Pro** domain, and only re-scans a
domain when its last scan is at least one interval old, so restarts do
not re-scan or re-alert. When a check's status changes versus the
previous scan, an alert row is stored (`GET /alerts`,
`GET /domains/{id}/alerts`) and one summary email is sent **only if
SMTP is configured** — otherwise the alert honestly records
`email_status = not_configured` (stored/logged only, never claimed as
emailed). The PDF report is a real generated PDF (fpdf2) with the
domain, dates, each check's status, plain-language explanation and
numbered fix steps.

**There is no checkout yet and no bank details anywhere.**
`POST /pro/unlock` is a locked placeholder: it returns 403
("Pro unlocks after payment…") and a signed-in user can never upgrade
themselves. Pro is granted after payment is confirmed outside the app,
either by an admin holding `EXPOSURE_WATCH_ADMIN_TOKEN`
(`POST /admin/users/{id}/plan` with header `X-Admin-Token`, or
`POST /pro/unlock` with that header), or — for a demo — directly in
the database:

```bash
sqlite3 data/exposure_watch.db \
  "UPDATE users SET plan='pro' WHERE email='you@example.com';"
```

## Test step 4 by hand

1. Sign up (Free), add one domain — adding a second is refused with
   "The Free plan includes 1 domain…".
2. `GET /domains/{id}/history`, `GET /alerts` and
   `GET /domains/{id}/report.pdf` all return 403 locked messages.
3. Grant Pro with the sqlite command above, log in again: multiple
   domains work, history/alerts/PDF open, and the PDF downloads.
4. Change a DNS record so a status flips, run checks again — an alert
   appears in `GET /alerts` (emailed only if SMTP is configured).
5. Leave the server running: verified Pro domains are re-scanned
   daily (`source = 'daily'` in history). Set
   `DAILY_SCAN_INTERVAL_SECONDS=60` to watch it happen in a demo.


## Test step 3 by hand

1. Log in, add a domain you own and verify it (step 2). On the
   dashboard the row now shows **REPORT** and **RUN CHECKS** buttons.
2. Click **RUN CHECKS**. You land on the report page: three cards —
   Email impersonation, SSL certificate, SPF record — each with a
   status pill, a plain-language explanation, the detail found, and
   "How to fix it" steps wherever the status is not Passed. The top
   shows "Last checked" with the date and time.
3. Back on the dashboard, the domain row shows the compact summary,
   e.g. `EMAIL: AT RISK · SSL: PASSED · SPF: PASSED` with the date.
4. Click **RUN CHECKS AGAIN** on the report — a fresh scan replaces the
   cards and the timestamp updates.
5. Try scanning a domain you have **not** verified: there is no button
   for it, and the report page tells you to verify first. Checks never
   run on unverified domains.
6. Quick real-world test: verify a domain with no DMARC record and you
   should see Email impersonation **AT RISK** with the exact TXT record
   to add. Add it, wait a few minutes, re-run — the card updates.

## Test step 2 by hand

1. Log in and open the dashboard. Under **Add a domain**, type
   `https://www.example.com/some-page` and click **ADD DOMAIN** — it is
   cleaned up to `example.com` and you land on the TXT instructions page
   with copy buttons for the record type, host and value.
2. Click **VERIFY NOW** without adding any DNS record. You should get the
   friendly message “Record not found yet. DNS can take time to update…”
   and the domain stays **Awaiting verification**. (This is a real DNS
   lookup — `example.com` has no such record, so failure here is correct.)
3. Back on the dashboard, try adding `example.com` again — “already on
   your dashboard”. Try `192.168.1.1` — it is rejected as an IP address.
4. **Real success test (needs a domain you own):** add your domain, copy
   the TXT host and value into your DNS provider's settings, save, wait a
   few minutes, then press **VERIFY NOW**. The pill turns green:
   **VERIFIED**, with the date. You can leave the record in place — it
   does not affect your website or email.
5. Click **DELETE** on a domain and confirm — it disappears from your
   dashboard. Other users can never see or touch your domains.

## Test step 1 by hand

1. Open <http://127.0.0.1:8000> — you should see the animated Orbital Command Ring hero — exactly like the approved thumbnail,
   the headline, and the three sample status cards
   (Email impersonation **AT RISK**, SSL certificate **EXPIRING**,
   SPF record **PASSED**).
2. Click **START WATCHING MY DOMAIN**, sign up with any email and a password
   of 8+ characters. You land on the dashboard: “Welcome, your@email”.
3. Click **LOG OUT**, then try opening <http://127.0.0.1:8000/dashboard>
   directly — it should bounce you back to the login page.
4. Log in with a **wrong** password — you get “Invalid email or password.”
   (Five wrong tries in a row locks login for 10 minutes: rate limiting.)
5. Log in with the **correct** password — back on the dashboard.
6. Sign up again with the same email — “An account with this email already
   exists.”

## Run the automated tests

```bash
pip install pytest httpx
python -m pytest tests/ -v
```

## Configuration

| Variable        | Default (dev only)              | Meaning                          |
|-----------------|---------------------------------|----------------------------------|
| `SECRET_KEY`    | `dev-only-change-me-in-production` | Signs login cookies. **Change it** for any real deployment. |
| `DATABASE_PATH` | `data/exposure_watch.db`        | SQLite database file location.   |
| `EXPOSURE_WATCH_ADMIN_TOKEN` | *(empty = disabled)* | Admin token that may grant/revoke Pro (`X-Admin-Token` header). |
| `DAILY_SCAN_INTERVAL_SECONDS` | `86400` (24h)     | Daily-scan interval; `0` disables automatic scans. |
| `DAILY_SCAN_INITIAL_DELAY_SECONDS` | `5`          | Wait after startup before the first scan pass. |
| `SMTP_HOST` / `SMTP_FROM` | *(empty)*             | Both required to email alerts; empty = alerts stored/logged only. |
| `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_USE_TLS` | `587` / — / — / `true` | SMTP connection details for alert email. |

Generate a strong secret key:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

## What comes next

- Real payment/checkout for Pro (until then Pro is admin-granted, see
  step 4 above), then deployment hardening.
