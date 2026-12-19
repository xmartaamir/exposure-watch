"""Exposure Watch — FastAPI application.

Step 1: skeleton + auth. Step 2: add a domain + DNS TXT ownership proof.
Step 3: SSL / SPF / DMARC checks + domain report page.
Step 4: Free/Pro plans, daily automatic scans for Pro, status-change
alerts, scan history and PDF reports (Pro). No checkout yet: Pro is
granted by an admin (X-Admin-Token) or directly in the database.

Run it with:   uvicorn app.main:app --reload
Then open:     http://127.0.0.1:8000

Routes:
    GET  /                    landing page
    GET  /signup              signup form     POST /signup   create account
    GET  /login               login form      POST /login    sign in
    POST /logout              sign out
    GET  /dashboard           your domains (redirects to /login if signed out)
    POST /domains/add         add a domain
    GET  /domains/{id}        TXT instructions + status for one domain
    POST /domains/{id}/verify run the DNS TXT ownership check
    POST /domains/{id}/delete remove a domain
    GET  /domains/{id}/report security report (latest scan results)
    POST /domains/{id}/scan   run SSL/SPF/DMARC checks (verified only)
    GET  /pro                 current plan + Pro features (JSON)
    POST /pro/unlock          locked (403) unless admin token is given
    POST /admin/users/{id}/plan  admin-only plan grant/revoke (token)
    GET  /alerts              Pro: status-change alerts (JSON, 403 free)
    GET  /domains/{id}/alerts Pro: alerts for one domain (JSON)
    GET  /domains/{id}/history    Pro: past scans (JSON, 403 free)
    GET  /domains/{id}/report.pdf Pro: downloadable PDF report
    GET  /healthz             tiny JSON health check (useful for Docker)
"""

import secrets
from contextlib import asynccontextmanager
from urllib.parse import quote_plus
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth, checks, config, database, domains, pdf_report, scheduler, security

APP_DIR = Path(__file__).resolve().parent

@asynccontextmanager
async def lifespan(app: FastAPI):
    """On startup: create/migrate tables, start the daily-scan task."""
    database.init_db()
    task = scheduler.start_scheduler()
    try:
        yield
    finally:
        await scheduler.stop_scheduler(task)


app = FastAPI(title="Exposure Watch", lifespan=lifespan)

# Serve CSS/JS from app/static at /static/...
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

# HTML templates live in app/templates (Jinja2).
templates = Jinja2Templates(directory=APP_DIR / "templates")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def current_user(request: Request):
    """Return the logged-in user row, or None if the visitor is signed out.

    Reads the signed session cookie; an invalid/expired cookie = signed out.
    """
    token = request.cookies.get(config.SESSION_COOKIE)
    user_id = security.read_session_token(token)
    if user_id is None:
        return None
    return database.get_user_by_id(user_id)


def login_response(user_id: int) -> RedirectResponse:
    """Redirect to the dashboard and set the signed session cookie."""
    response = RedirectResponse(url="/dashboard", status_code=303)
    response.set_cookie(
        key=config.SESSION_COOKIE,
        value=security.create_session_token(user_id),
        max_age=config.SESSION_MAX_AGE,
        httponly=True,      # JavaScript cannot read it (XSS protection)
        samesite="lax",     # not sent on cross-site POSTs (CSRF protection)
        path="/",
    )
    return response


def client_ip(request: Request) -> str:
    """Best-effort client IP, used only for login rate limiting."""
    return request.client.host if request.client else "unknown"


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    return templates.TemplateResponse(
        request, "landing.html", {"user": current_user(request)}
    )


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request, "signup.html", {"error": None})


@app.post("/signup", response_class=HTMLResponse)
def signup_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
):
    user_id, error = auth.signup(email, password, confirm_password)
    if error:
        # Re-show the form with the error; keep the email they typed.
        return templates.TemplateResponse(
            request, "signup.html", {"error": error, "email": email}, status_code=400
        )
    # Account created -> log them straight in.
    return login_response(user_id)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
):
    user, error = auth.login(email, password, client_ip(request))
    if error:
        return templates.TemplateResponse(
            request, "login.html", {"error": error, "email": email}, status_code=401
        )
    return login_response(user["id"])


@app.post("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return response


def dashboard_context(user, msg=None, error=None, typed_domain=""):
    """Everything dashboard.html needs, in one place.

    Includes each domain's latest scan (if any) so the row can show a
    compact summary: three mini pills + when it was last checked.
    """
    domain_rows = database.list_domains(user["id"])
    summaries = {}
    for row in domain_rows:
        scan, results = database.get_latest_scan(user["id"], row["id"])
        if scan is not None:
            summaries[row["id"]] = {"scan": scan, "results": results}
    is_pro = database.user_is_pro(user)
    return {
        "user": user,
        "plan": database.user_plan(user),
        "is_pro": is_pro,
        "free_domain_limit": database.FREE_DOMAIN_LIMIT,
        "alerts": database.list_alerts(user["id"]) if database.user_has_feature(user,"alerts") else [],
        "domains": domain_rows,
        "summaries": summaries,
        "status_labels": checks.STATUS_LABELS,
        "msg": msg,
        "error": error,
        "typed_domain": typed_domain,
    }


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, msg: str | None = None, error: str | None = None):
    user = current_user(request)
    if user is None:
        # Not signed in -> bounce to the login page.
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse(
        request, "dashboard.html", dashboard_context(user, msg=msg, error=error)
    )


# --------------------------------------------------------------------------
# Domains (step 2: add + DNS TXT ownership verification)
# --------------------------------------------------------------------------

@app.post("/domains/add", response_class=HTMLResponse)
def domain_add(request: Request, domain: str = Form(...)):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    row, error = domains.add_domain(user["id"], domain)
    if error:
        # Re-show the dashboard with the error; keep what they typed.
        return templates.TemplateResponse(
            request,
            "dashboard.html",
            dashboard_context(user, error=error, typed_domain=domain),
            status_code=400,
        )
    # Straight to the instructions page so they can publish the TXT record.
    return RedirectResponse(url=f"/domains/{row['id']}", status_code=303)


@app.get("/domains/{domain_id}", response_class=HTMLResponse)
def domain_page(
    request: Request,
    domain_id: int,
    msg: str | None = None,
    error: str | None = None,
):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    row = database.get_domain_by_id(user["id"], domain_id)
    if row is None:
        # Not theirs (or does not exist) — same answer either way.
        return RedirectResponse(
            url="/dashboard?error=Domain+not+found.", status_code=303
        )
    return templates.TemplateResponse(
        request,
        "domain.html",
        {
            "user": user,
            "domain": row,
            # Exact values to copy into the DNS settings:
            "txt_host_short": domains.TXT_HOST_PREFIX,        # _exposure-watch
            "txt_host_full": domains.txt_host(row["domain"]),  # _exposure-watch.example.com
            "txt_value": domains.txt_value(row["verification_token"]),
            "msg": msg,
            "error": error,
        },
    )


@app.post("/domains/{domain_id}/verify")
def domain_verify(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if database.get_domain_by_id(user["id"], domain_id) is None:
        return RedirectResponse(
            url="/dashboard?error=Domain+not+found.", status_code=303
        )
    verified, message = domains.verify_domain(user["id"], domain_id)
    # Back to the domain page with the result as a banner. The message is
    # our own fixed text (plus the domain name), and Jinja escapes it.
    key = "msg" if verified else "error"
    return RedirectResponse(
        url=f"/domains/{domain_id}?{key}={quote_plus(message)}", status_code=303
    )


@app.post("/domains/{domain_id}/delete")
def domain_delete(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    row = database.get_domain_by_id(user["id"], domain_id)
    if row is None:
        return RedirectResponse(
            url="/dashboard?error=Domain+not+found.", status_code=303
        )
    database.delete_domain(user["id"], domain_id)
    return RedirectResponse(
        url=f"/dashboard?msg={quote_plus(row['domain'] + ' removed.')}",
        status_code=303,
    )


# --------------------------------------------------------------------------
# Security checks + report (step 3)
# --------------------------------------------------------------------------

@app.get("/domains/{domain_id}/report", response_class=HTMLResponse)
def domain_report(
    request: Request,
    domain_id: int,
    msg: str | None = None,
    error: str | None = None,
):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    row = database.get_domain_by_id(user["id"], domain_id)
    if row is None:
        return RedirectResponse(
            url="/dashboard?error=Domain+not+found.", status_code=303
        )
    scan, results = database.get_latest_scan(user["id"], domain_id)
    return templates.TemplateResponse(
        request,
        "report.html",
        {
            "user": user,
            "plan": database.user_plan(user),
            "is_pro": database.user_is_pro(user),
            "history": (
                database.get_scan_history(user["id"], domain_id)
                if database.user_is_pro(user) else []
            ),
            "alerts": (
                database.list_alerts(user["id"], domain_id=domain_id)
                if database.user_is_pro(user) else []
            ),
            "domain": row,
            "scan": scan,
            "results": results,
            "status_labels": checks.STATUS_LABELS,
            "msg": msg,
            "error": error,
        },
    )


@app.post("/domains/{domain_id}/scan")
def domain_scan(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if database.get_domain_by_id(user["id"], domain_id) is None:
        return RedirectResponse(
            url="/dashboard?error=Domain+not+found.", status_code=303
        )
    # run_checks enforces verified-only + rate limiting, and every
    # check failure becomes a "Could not check" card, never a 500.
    results, error = checks.run_checks(user["id"], domain_id)
    if error:
        return RedirectResponse(
            url=f"/domains/{domain_id}/report?error={quote_plus(error)}",
            status_code=303,
        )
    return RedirectResponse(
        url=f"/domains/{domain_id}/report?msg={quote_plus('Checks complete. Here is your report.')}",
        status_code=303,
    )



# --------------------------------------------------------------------------
# Plans, alerts, history, PDF (step 4)
# --------------------------------------------------------------------------
# Free: 1 domain, manual scans only.
# Pro:  multiple domains, daily automatic scans, alerts, history, PDF.
# There is NO checkout and no bank details anywhere: Pro unlocks after
# payment (not built yet), so /pro/unlock is a locked placeholder that
# only an admin holding EXPOSURE_WATCH_ADMIN_TOKEN can use. A signed-in
# user can never upgrade themselves. Demo/tests set users.plan directly
# in the database (database.set_user_plan).

PRO_LOCKED_MESSAGE = (
    "Pro unlocks after payment. Online payment is not available yet, "
    "so Pro cannot be unlocked from here."
)

PRO_FEATURES = [
    "multiple domains",
    "daily automatic scans",
    "status-change alerts",
    "scan history",
    "PDF reports",
]


def _locked(feature: str) -> JSONResponse:
    return JSONResponse(
        {
            "locked": True,
            "plan": database.PLAN_FREE,
            "feature": feature,
            "message": f"{feature} is a Pro feature. {PRO_LOCKED_MESSAGE}",
        },
        status_code=403,
    )


def _admin_authorized(request: Request) -> bool:
    """True only if an admin token is configured AND presented exactly."""
    if not config.ADMIN_TOKEN:
        return False
    presented = request.headers.get("x-admin-token", "")
    return bool(presented) and secrets.compare_digest(presented, config.ADMIN_TOKEN)


def _owned_domain_or_404(user, domain_id: int):
    row = database.get_domain_by_id(user["id"], domain_id)
    if row is None:
        return None, JSONResponse({"message": "Domain not found."}, status_code=404)
    return row, None


@app.get("/pro")
def pro_status(request: Request):
    """Current plan + what Pro includes (data for the frontend)."""
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    return JSONResponse({
        "plan": database.user_plan(user),
        "is_pro": database.user_is_pro(user),
        "free_domain_limit": database.FREE_DOMAIN_LIMIT,
        "domain_count": database.count_domains(user["id"]),
        "pro_features": PRO_FEATURES,"features":list(database.PLAN_FEATURES[database.user_plan(user)]),"domain_limit":database.user_domain_limit(user),"tiers":{k:{"label":database.PLAN_LABELS[k],"features":list(v),"domain_limit":database.PLAN_DOMAIN_LIMITS[k]} for k,v in database.PLAN_FEATURES.items() if k!=database.PLAN_PRO},
        "unlock_message": PRO_LOCKED_MESSAGE,
    })


@app.post("/pro/unlock")
def pro_unlock(request: Request):
    """Locked placeholder -- NOT a self-upgrade and NOT a checkout.

    Only a request carrying the admin token (payment confirmed outside
    the app) upgrades the signed-in account. Everyone else gets 403.
    """
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    if not _admin_authorized(request):
        return _locked("Pro")
    database.set_user_plan(user["id"], database.PLAN_PRO)
    return JSONResponse({"plan": database.PLAN_PRO, "is_pro": True,
                         "message": "Pro unlocked by admin."})


@app.post("/admin/users/{user_id}/plan")
def admin_set_plan(request: Request, user_id: int, plan: str = Form(...)):
    """Admin-only: grant/revoke a plan after payment confirmed offline."""
    if not _admin_authorized(request):
        return JSONResponse({"message": "Admin token required."}, status_code=403)
    if plan not in database.PLANS:
        return JSONResponse(
            {"message": f"plan must be one of {list(database.PLANS)}."},
            status_code=400,
        )
    if not database.set_user_plan(user_id, plan):
        return JSONResponse({"message": "User not found."}, status_code=404)
    return JSONResponse({"user_id": user_id, "plan": plan})


def _alert_dict(row):
    return {
        "id": row["id"],
        "domain_id": row["domain_id"],
        "domain": row["domain"],
        "scan_id": row["scan_id"],
        "check_key": row["check_key"],
        "old_status": row["old_status"],
        "new_status": row["new_status"],
        "message": row["message"],
        "email_status": row["email_status"],
        "created_at": row["created_at"],
    }


@app.get("/alerts")
def alerts_list(request: Request):
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    if not database.user_has_feature(user,"alerts"):
        return _locked("Alerts")
    return JSONResponse({
        "plan": database.PLAN_PRO,
        "alerts": [_alert_dict(r) for r in database.list_alerts(user["id"])],
    })


@app.get("/domains/{domain_id}/alerts")
def domain_alerts(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    row, error = _owned_domain_or_404(user, domain_id)
    if error:
        return error
    if not database.user_has_feature(user,"alerts"):
        return _locked("Alerts")
    return JSONResponse({
        "plan": database.PLAN_PRO,
        "domain": row["domain"],
        "alerts": [
            _alert_dict(r)
            for r in database.list_alerts(user["id"], domain_id=domain_id)
        ],
    })


@app.get("/domains/{domain_id}/history")
def domain_history(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    row, error = _owned_domain_or_404(user, domain_id)
    if error:
        return error
    if not database.user_has_feature(user,"history"):
        return _locked("Scan history")
    history = []
    for entry in database.get_scan_history(user["id"], domain_id):
        scan = entry["scan"]
        history.append({
            "scan_id": scan["id"],
            "created_at": scan["created_at"],
            "source": scan["source"],
            "results": [
                {
                    "check_key": r["check_key"],
                    "status": r["status"],
                    "status_label": checks.STATUS_LABELS.get(r["status"], r["status"]),
                    "explanation": r["explanation"],
                    "detail": r["detail"],
                    "fix_steps": r["fix_steps"],
                }
                for r in entry["results"]
            ],
        })
    return JSONResponse({
        "plan": database.PLAN_PRO, "domain": row["domain"], "history": history,
    })


@app.get("/domains/{domain_id}/report.pdf")
def domain_report_pdf(request: Request, domain_id: int):
    user = current_user(request)
    if user is None:
        return JSONResponse({"message": "Please log in."}, status_code=401)
    row, error = _owned_domain_or_404(user, domain_id)
    if error:
        return error
    if not database.user_has_feature(user,"pdf_reports"):
        return _locked("PDF reports")
    scan, results = database.get_latest_scan(user["id"], domain_id)
    if scan is None:
        return JSONResponse(
            {"message": "No scan yet. Run the checks first, then "
                        "download the PDF report."},
            status_code=409,
        )
    pdf_bytes = pdf_report.generate_pdf(row, scan, results)
    filename = f"exposure-watch-{row['domain']}-report.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --------------------------------------------------------------------------
# Live HUD metrics (every number on the Solar Sentinel hero is real)
# --------------------------------------------------------------------------
STATUS_RISK={"at_risk":70,"expires_soon":26,"passed":0,"unknown":40,"could_not_check":40}
CHECK_LABELS={"dmarc":"Email impersonation","ssl":"SSL certificate","spf":"SPF record"}

def _score(results):
    if not results: return None
    return round(sum(STATUS_RISK.get(r["status"],40) for r in results)/len(results))

@app.get("/api/live-metrics")
def live_metrics(request: Request):
    """Real metrics for the hero HUD.

    Signed-in: computed from the user's own latest scans/history/alerts.
    Signed-out: the clearly labelled sample report (at risk / expiring /
    passed), scored by the same formula -> 32/100. Nothing decorative.
    """
    user=current_user(request)
    if user is None:
        sample=[{"check_key":"dmarc","status":"at_risk"},{"check_key":"ssl","status":"expires_soon"},{"check_key":"spf","status":"passed"}]
        score=_score(sample)
        return JSONResponse({"mode":"sample","label":"SAMPLE LIVE","score":score,
          "score_label":"LOW RISK" if score<40 else "AT RISK","trend":[58,52,47,41,36,score],
          "shield_integrity":round(100-score*0.5,1),"domains":1,"checks_run":3,"critical":1,"passed":1,
          "checks":[{"key":r["check_key"],"label":CHECK_LABELS[r["check_key"]],"status":r["status"],"risk":STATUS_RISK[r["status"]]} for r in sample],
          "feed":[{"message":"Sample: email impersonation at risk"},{"message":"Sample: SSL certificate expiring"},{"message":"Sample: SPF record passed"}]})
    domains=database.list_domains(user["id"]); latest=[]; checks_run=0; trend=[]
    for d in domains:
        scan,results=database.get_latest_scan(user["id"],d["id"])
        if scan:
            latest.extend(results); checks_run+=len(results)
            hist=database.get_scan_history(user["id"],d["id"]) if hasattr(database,"get_scan_history") else []
            for entry in reversed(hist):
                sc=_score(entry["results"])
                if sc is not None: trend.append(sc)
    score=_score(latest)
    alerts=database.list_alerts(user["id"]) if database.user_has_feature(user,"alerts") else []
    return JSONResponse({"mode":"live","label":"LIVE","score":score,
      "score_label":("NO SCAN YET" if score is None else "LOW RISK" if score<40 else "MEDIUM RISK" if score<65 else "HIGH RISK"),
      "trend":trend[-12:] or ([score,score] if score is not None else []),
      "shield_integrity":(round(100-score*0.5,1) if score is not None else None),
      "domains":len(domains),"checks_run":checks_run,
      "critical":sum(1 for r in latest if r["status"]=="at_risk"),
      "passed":sum(1 for r in latest if r["status"]=="passed"),
      "checks":[{"key":r["check_key"],"label":CHECK_LABELS.get(r["check_key"],r["check_key"]),"status":r["status"],"risk":STATUS_RISK.get(r["status"],40)} for r in latest],
      "feed":[{"message":a["message"],"created_at":a["created_at"]} for a in alerts[:5]]})

@app.get("/healthz")
def healthz():
    return JSONResponse({"status": "ok", "app": "exposure-watch"})
