"""Security checks (step 3): SSL certificate, SPF and DMARC.

For a VERIFIED domain we run three real checks and explain each result
in plain language, with numbered fix steps when something is wrong:

1. Email impersonation (DMARC) — can criminals send email pretending to
   be this company? We read the DMARC record at _dmarc.<domain>.
2. SSL certificate — is the website certificate valid, and when does it
   expire? We connect to the domain on port 443 and read the certificate.
3. SPF record — does DNS say which servers may send email for this
   domain? We read the SPF record (a TXT record starting with v=spf1).

Every check ends in one of four statuses:
    passed           green  — all good
    expires_soon     amber  — SSL only: valid, but 30 days or less left
    at_risk          red    — a real problem an attacker could use
    could_not_check  grey   — the network/DNS failed us; try again later

Golden rule, same as step 2: a check NEVER crashes. Every network or
DNS failure becomes "Could not check" with a friendly message.

Security note: we only ever check the exact verified domain stored in
the database — never a user-supplied port, path or IP address — so this
cannot be abused to probe other machines (no SSRF hole).
"""

import socket
import ssl
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import dns.exception
import dns.resolver

from . import alerts, database
# Reuse step 2's TXT lookup (5-second lifetime, chunk joining).
# Tests replace checks.lookup_txt_records with a fake — no real DNS.
from .domains import lookup_txt_records

# --- Statuses ---------------------------------------------------------------
PASSED = "passed"
EXPIRES_SOON = "expires_soon"
AT_RISK = "at_risk"
COULD_NOT_CHECK = "could_not_check"

STATUS_LABELS = {
    PASSED: "PASSED",
    EXPIRES_SOON: "EXPIRES SOON",
    AT_RISK: "AT RISK",
    COULD_NOT_CHECK: "COULD NOT CHECK",
}

# SSL warning window: 30 days or less left = "Expires soon".
SSL_EXPIRY_WARNING_DAYS = 30

# Every network call gets a short timeout so a slow server cannot hang
# the page (the DNS lookup already has its own 5-second lifetime).
NETWORK_TIMEOUT_SECONDS = 6


@dataclass
class CheckResult:
    """One check's outcome, ready to show on the report page and store."""

    key: str                 # "dmarc" / "ssl" / "spf"
    name: str                # "Email impersonation" / "SSL certificate" / "SPF record"
    status: str              # one of the four statuses above
    explanation: str         # one plain-language line: what it means
    detail: str = ""         # technical detail found (expiry date, record…)
    fix_steps: list = field(default_factory=list)  # numbered in the template


# --------------------------------------------------------------------------
# 1. Email impersonation (DMARC)
# --------------------------------------------------------------------------

def check_dmarc(domain: str) -> CheckResult:
    """Read the DMARC record at _dmarc.<domain> and judge the policy.

    DMARC tells receiving mail servers what to do with email that claims
    to be from this domain but fails authentication:
        p=reject      -> refuse it          (strong protection)
        p=quarantine  -> send it to spam    (strong protection)
        p=none        -> do nothing         (monitoring only, no protection)
        no record     -> no instructions    (no protection at all)
    """
    name = "Email impersonation"
    try:
        records = lookup_txt_records(f"_dmarc.{domain}")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        records = []  # no _dmarc name / no TXT there = no DMARC record
    except dns.exception.DNSException:
        return CheckResult(
            "dmarc", name, COULD_NOT_CHECK,
            "We could not reach DNS to read your DMARC record. "
            "This is usually temporary — run the checks again in a few minutes.",
        )

    dmarc = [r for r in records if r.strip().lower().startswith("v=dmarc1")]
    if not dmarc:
        return CheckResult(
            "dmarc", name, AT_RISK,
            "Criminals can send email pretending to be your company, and "
            "receiving mail servers have no instructions to stop them.",
            detail=f"No DMARC record found at _dmarc.{domain}.",
            fix_steps=[
                "Open your domain's DNS settings where you bought the domain.",
                "Add a TXT record with host _dmarc and value: "
                "v=DMARC1; p=none; rua=mailto:you@" + domain
                + " (use a real mailbox you read). This starts in "
                "monitoring mode so no real email is affected.",
                "After a week or two of reports showing only your real "
                "senders, strengthen the value to p=quarantine, then "
                "finally p=reject for full protection.",
                "Run the checks again here to confirm the new status.",
            ],
        )
    if len(dmarc) > 1:
        return CheckResult(
            "dmarc", name, AT_RISK,
            "More than one DMARC record is published, which mail servers "
            "treat as invalid — so your domain effectively has no DMARC "
            "protection.",
            detail=f"{len(dmarc)} DMARC records found at _dmarc.{domain}.",
            fix_steps=[
                "Open your domain's DNS settings and find the TXT records "
                "with host _dmarc.",
                "Delete all but one, keeping a single record that starts "
                "with v=DMARC1 and uses p=quarantine or p=reject.",
                "Wait a few minutes for DNS to update, then run the "
                "checks again here.",
            ],
        )

    record = dmarc[0].strip()
    policy = _dmarc_policy(record)
    if policy in ("reject", "quarantine"):
        action = "refused" if policy == "reject" else "sent to spam"
        return CheckResult(
            "dmarc", name, PASSED,
            f"Email pretending to be your company is {action} by "
            "receiving mail servers. Your customers are protected from "
            "the most common impersonation trick.",
            detail=record,
        )
    if policy == "none":
        return CheckResult(
            "dmarc", name, AT_RISK,
            "Your DMARC record is in monitoring mode only (p=none), so "
            "criminals can still send email pretending to be your "
            "company and it will be delivered.",
            detail=record,
            fix_steps=[
                "Check your DMARC reports (sent to the rua address) and "
                "confirm only your real services send email as your domain.",
                "In your DNS settings, edit the _dmarc TXT record and "
                "change p=none to p=quarantine.",
                "After another week with no problems, change it to "
                "p=reject for the strongest protection.",
                "Run the checks again here to confirm the new status.",
            ],
        )
    return CheckResult(
        "dmarc", name, AT_RISK,
        "Your DMARC record does not contain a valid policy (p=...), so "
        "mail servers ignore it and impersonation email can get through.",
        detail=record,
        fix_steps=[
            "Open your domain's DNS settings and edit the _dmarc TXT record.",
            "Make sure it looks like: v=DMARC1; p=quarantine; "
            "rua=mailto:you@" + domain,
            "Wait a few minutes for DNS to update, then run the checks "
            "again here.",
        ],
    )


def _dmarc_policy(record: str) -> str | None:
    """Pull the p= value out of a DMARC record, e.g. "reject"."""
    for part in record.split(";"):
        part = part.strip()
        if part.lower().startswith("p="):
            return part[2:].strip().lower()
    return None


# --------------------------------------------------------------------------
# 2. SSL certificate
# --------------------------------------------------------------------------

class CertificateInvalid(Exception):
    """The certificate exists but browsers would reject it.

    Carries OpenSSL's reason, e.g. "certificate has expired",
    "self-signed certificate", "Hostname mismatch".
    """


class CheckUnavailable(Exception):
    """We could not connect at all (DNS, timeout, refused…)."""


def fetch_certificate(domain: str) -> dict:
    """Connect to <domain>:443 and read its TLS certificate.

    Returns {"issuer": str, "expires_at": datetime (UTC)}.
    Raises CertificateInvalid if the certificate fails validation
    (expired / self-signed / wrong name / untrusted issuer), and
    CheckUnavailable if we cannot connect. Kept small and separate so
    tests can replace it with a fake — no real network in tests.
    """
    # Default context = full validation, exactly like a browser:
    # trusted issuer, correct hostname, inside its validity dates.
    context = ssl.create_default_context()
    try:
        with socket.create_connection(
            (domain, 443), timeout=NETWORK_TIMEOUT_SECONDS
        ) as sock:
            with context.wrap_socket(sock, server_hostname=domain) as tls:
                cert = tls.getpeercert()
    except ssl.SSLCertVerificationError as exc:
        # The server answered, but its certificate is not trustworthy.
        raise CertificateInvalid(exc.verify_message or str(exc)) from exc
    except (OSError, ssl.SSLError) as exc:
        # DNS failure, timeout, connection refused, TLS handshake error…
        raise CheckUnavailable(str(exc)) from exc

    # cert["notAfter"] looks like "Jun  1 12:00:00 2027 GMT".
    expires_at = datetime.strptime(
        cert["notAfter"], "%b %d %H:%M:%S %Y %Z"
    ).replace(tzinfo=timezone.utc)
    # Issuer is a tuple of ((key, value),) pairs; find the organisation
    # or common name so we can show who issued the certificate.
    issuer = "unknown issuer"
    for rdn in cert.get("issuer", ()):
        for key, value in rdn:
            if key in ("organizationName", "commonName"):
                issuer = value
    return {"issuer": issuer, "expires_at": expires_at}


def check_ssl(domain: str) -> CheckResult:
    """Judge the website certificate: valid? expiring? broken?"""
    name = "SSL certificate"
    try:
        cert = fetch_certificate(domain)
    except CertificateInvalid as exc:
        reason = str(exc)
        if "expired" in reason.lower():
            meaning = (
                "Your website certificate has expired. Visitors see a "
                "full-page security warning and most will leave."
            )
        else:
            meaning = (
                "Your website certificate is not trusted by browsers "
                "(for example self-signed, or issued for a different "
                "name). Visitors see a security warning and most will leave."
            )
        return CheckResult(
            "ssl", name, AT_RISK, meaning,
            detail=f"Certificate problem: {reason}",
            fix_steps=[
                "Renew or replace the certificate for " + domain
                + " — most hosts offer a free Let's Encrypt certificate "
                "with automatic renewal; switch that on if it is off.",
                "Make sure the certificate covers " + domain
                + " (and www." + domain + " if you use it).",
                "Visit https://" + domain + " yourself and confirm the "
                "padlock shows with no warning.",
                "Run the checks again here to confirm the new status.",
            ],
        )
    except CheckUnavailable:
        return CheckResult(
            "ssl", name, COULD_NOT_CHECK,
            "We could not connect to your website on the secure port "
            "(443). The site may be down, or HTTPS may not be set up "
            "yet — run the checks again in a few minutes.",
            detail=f"Could not connect to {domain}:443.",
        )

    now = datetime.now(timezone.utc)
    # Round UP: a certificate expiring in 9 days 23 hours is "10 days".
    seconds_left = (cert["expires_at"] - now).total_seconds()
    days_left = max(0, -(-int(seconds_left) // 86400))
    expiry_text = cert["expires_at"].strftime("%d %B %Y")
    detail = (
        f"Issued by {cert['issuer']}. Expires {expiry_text} "
        f"({days_left} days from now)."
    )
    if days_left <= SSL_EXPIRY_WARNING_DAYS:
        return CheckResult(
            "ssl", name, EXPIRES_SOON,
            f"Your website certificate expires in {days_left} days. "
            "If it lapses, visitors will see a security warning and "
            "most will leave.",
            detail=detail,
            fix_steps=[
                "Renew the certificate for " + domain + " now — or switch "
                "on automatic renewal (free with Let's Encrypt on most hosts).",
                "After renewing, visit https://" + domain
                + " and confirm the padlock shows with no warning.",
                "Run the checks again here to confirm the new expiry date.",
            ],
        )
    return CheckResult(
        "ssl", name, PASSED,
        "Your website certificate is valid and trusted, so visitors "
        "see the padlock and their connection to you is encrypted.",
        detail=detail,
    )


# --------------------------------------------------------------------------
# 3. SPF record
# --------------------------------------------------------------------------

def check_spf(domain: str) -> CheckResult:
    """Read the SPF record and judge how strict it is.

    SPF lists the servers allowed to send email for the domain. The
    ending says what to do with everyone else:
        -all  -> reject them        (strict, good)
        ~all  -> treat as suspicious (soft fail, acceptable)
        ?all  -> no opinion         (no protection)
        +all  -> allow everyone     (dangerous: anyone may send as you)
    """
    name = "SPF record"
    try:
        records = lookup_txt_records(domain)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        records = []  # no TXT records at all = no SPF record
    except dns.exception.DNSException:
        return CheckResult(
            "spf", name, COULD_NOT_CHECK,
            "We could not reach DNS to read your SPF record. "
            "This is usually temporary — run the checks again in a few minutes.",
        )

    spf = [r.strip() for r in records if _is_spf_record(r)]
    if not spf:
        return CheckResult(
            "spf", name, AT_RISK,
            "Your DNS does not say which servers may send email for "
            "your domain, so receiving mail servers cannot tell your "
            "real email from a criminal's fake.",
            detail=f"No SPF record (v=spf1…) found on {domain}.",
            fix_steps=[
                "List every service that sends email as your domain "
                "(your mailbox provider, newsletter tool, invoicing app…).",
                "In your DNS settings, add a TXT record on the root host "
                "(@) with a value like: v=spf1 include:_spf.google.com "
                "-all — replace the include with your own provider's "
                "value, which they publish in their help pages.",
                "Keep the ending -all so unauthorised senders are rejected.",
                "Wait a few minutes for DNS to update, then run the "
                "checks again here.",
            ],
        )
    if len(spf) > 1:
        return CheckResult(
            "spf", name, AT_RISK,
            "More than one SPF record is published, which mail servers "
            "treat as invalid — so your domain effectively has no SPF "
            "protection.",
            detail=f"{len(spf)} SPF records found on {domain}.",
            fix_steps=[
                "Open your domain's DNS settings and find every TXT "
                "record starting with v=spf1.",
                "Merge them into ONE record listing all your sending "
                "services, ending with -all, and delete the others.",
                "Wait a few minutes for DNS to update, then run the "
                "checks again here.",
            ],
        )

    record = spf[0]
    ending = _spf_ending(record)
    if ending in ("-all", "~all"):
        strictness = "rejected" if ending == "-all" else "treated as suspicious"
        return CheckResult(
            "spf", name, PASSED,
            "Your DNS lists the servers allowed to send email for your "
            f"domain, and everyone else is {strictness}.",
            detail=record,
        )
    if ending in ("+all", "all"):
        return CheckResult(
            "spf", name, AT_RISK,
            "Your SPF record ends with +all, which tells the world that "
            "ANY server may send email as your company. Criminals love "
            "this setting.",
            detail=record,
            fix_steps=[
                "Open your domain's DNS settings and edit the TXT record "
                "starting with v=spf1.",
                "Change the ending +all to -all, keeping your real "
                "sending services (the include: parts) untouched.",
                "Wait a few minutes for DNS to update, then run the "
                "checks again here.",
            ],
        )
    # ?all, or no "all" mechanism at all: no real instruction given.
    return CheckResult(
        "spf", name, AT_RISK,
        "Your SPF record does not tell mail servers what to do with "
        "unauthorised senders, so fake email as your company can "
        "still get through.",
        detail=record,
        fix_steps=[
            "Open your domain's DNS settings and edit the TXT record "
            "starting with v=spf1.",
            "End the record with -all (for example: "
            "v=spf1 include:_spf.google.com -all), keeping your real "
            "sending services listed.",
            "Wait a few minutes for DNS to update, then run the "
            "checks again here.",
        ],
    )


def _is_spf_record(record: str) -> bool:
    """True if a TXT record is an SPF record: starts with v=spf1."""
    text = record.strip().lower()
    return text == "v=spf1" or text.startswith("v=spf1 ") or text.startswith("v=spf1\t")


def _spf_ending(record: str) -> str | None:
    """The 'all' mechanism of an SPF record, e.g. "-all". None if absent."""
    for token in record.lower().split():
        if token in ("-all", "~all", "+all", "?all", "all"):
            return token
    return None


# --------------------------------------------------------------------------
# Running a scan (called by the web routes in main.py)
# --------------------------------------------------------------------------

# Same pattern as the verify limiter in domains.py: each scan costs
# three real network checks, so cap scans per (user, domain).
MAX_SCANS = 10
SCAN_WINDOW_SECONDS = 10 * 60  # 10 minutes
_scan_attempts: dict[str, list[float]] = defaultdict(list)


def _scan_key(user_id: int, domain_id: int) -> str:
    return f"{user_id}|{domain_id}"


def scan_rate_limited(user_id: int, domain_id: int) -> bool:
    """True if this user has run checks too often for this domain."""
    key = _scan_key(user_id, domain_id)
    cutoff = time.time() - SCAN_WINDOW_SECONDS
    _scan_attempts[key] = [t for t in _scan_attempts[key] if t > cutoff]
    return len(_scan_attempts[key]) >= MAX_SCANS


def record_scan_attempt(user_id: int, domain_id: int) -> None:
    _scan_attempts[_scan_key(user_id, domain_id)].append(time.time())


def run_checks(user_id: int, domain_id: int, source: str = "manual",
               scheduled: bool = False):
    """Run all three checks on a verified domain and store the scan.

    Returns (results, error): exactly one is set, same pattern as
    domains.add_domain(). Only verified domains may be scanned —
    nobody gets to probe a domain they have not proved they own.

    Step 4: scheduled (daily) scans are Pro-only and skip the manual
    rate limit; after any Pro scan, status changes vs the previous
    scan create alerts (stored, and emailed if SMTP is configured).
    Free users scan manually and get no alerts.
    """
    row = database.get_domain_by_id(user_id, domain_id)
    if row is None:
        return None, "Domain not found."
    if not row["verified_at"]:
        return None, (
            f"{row['domain']} is not verified yet. Publish the TXT "
            "record and press Verify first — checks only run on "
            "domains you have proved you own."
        )
    user = database.get_user_by_id(user_id)
    is_pro = database.user_is_pro(user)
    if scheduled and not is_pro:
        return None, "Daily automatic scans are a Pro feature."
    if not scheduled:
        if scan_rate_limited(user_id, domain_id):
            return None, (
                "Checks were run many times in the last few minutes. "
                "Please wait 10 minutes and run them again."
            )
        record_scan_attempt(user_id, domain_id)

    # Previous results BEFORE this scan, for alert comparison.
    _, previous_results = database.get_latest_scan(user_id, domain_id)
    domain = row["domain"]
    # Same order as the landing-page sample cards.
    results = [check_dmarc(domain), check_ssl(domain), check_spf(domain)]
    scan_id = database.create_scan(user_id, domain_id, results, source=source)
    if is_pro:
        # Alert failures (e.g. mail server down) never fail the scan:
        # alerts.py stores the alert with an honest email_status.
        alerts.create_alerts_for_scan(
            user, row, scan_id, previous_results, results
        )
    return results, None
