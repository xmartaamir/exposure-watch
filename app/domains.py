"""Domain adding + ownership verification (step 2).

How verification works, in plain words:
1. The user types a domain they own, e.g. "yourcompany.com".
2. We generate a unique secret code (the "token") for that domain.
3. The user adds a DNS TXT record containing the code. Only someone who
   controls the domain's DNS settings can do that — that is the proof.
4. When they press "Verify", we look up the public DNS record. If we find
   the code, the domain is marked Verified.

Security scans live in checks.py (step 3). A domain must be Verified
before any scan is allowed, so nobody can monitor a domain they do not own.
"""

import ipaddress
import re
import secrets
import time
from collections import defaultdict

import dns.exception
import dns.resolver

from . import database

# The TXT record lives on this subdomain:  _exposure-watch.yourcompany.com
# Using a dedicated subdomain keeps the user's root TXT records untouched.
TXT_HOST_PREFIX = "_exposure-watch"

# The TXT record value looks like:  exposure-watch-verify=<token>
TXT_VALUE_PREFIX = "exposure-watch-verify="

# One DNS label (the part between dots): letters/digits, hyphens inside only.
LABEL_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


# --------------------------------------------------------------------------
# Domain input: cleaning + validation
# --------------------------------------------------------------------------

def normalize_domain(raw: str) -> str:
    """Clean up whatever the user typed into a bare domain name.

    People paste all kinds of things, so we forgive the common ones:
        "https://www.YourCompany.com/pricing?x=1" -> "yourcompany.com"
        "yourcompany.com:8080"                    -> "yourcompany.com"
        "  yourcompany.com.  "                    -> "yourcompany.com"
    Validation happens separately in validate_domain().
    """
    value = raw.strip().lower()
    # Drop the scheme: "https://..." or "http://..."
    value = re.sub(r"^[a-z][a-z0-9+.-]*://", "", value)
    # Drop any path, query string or fragment: everything from / ? or #
    value = re.split(r"[/?#]", value, maxsplit=1)[0]
    # Drop a port number: "example.com:8080" -> "example.com"
    value = value.split(":", maxsplit=1)[0]
    # Drop a trailing dot (fully-qualified form) and a leading "www."
    value = value.rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    return value


def validate_domain(domain: str) -> str | None:
    """Return a plain-language error, or None if `domain` looks valid.

    `domain` must already be normalized (see normalize_domain).
    """
    if not domain:
        return "Please type your domain, for example yourcompany.com."
    if len(domain) > 253:
        return "That domain is too long. Please check it and try again."
    if " " in domain or "_" in domain:
        return "Domains cannot contain spaces or underscores. Please check it."

    # An IP address is not a domain — there is no DNS TXT record to check.
    try:
        ipaddress.ip_address(domain)
        return "That looks like an IP address. Please enter a domain name, like yourcompany.com."
    except ValueError:
        pass  # not an IP address — good, keep checking

    labels = domain.split(".")
    if len(labels) < 2:
        return "Please enter the full domain, like yourcompany.com."
    for label in labels:
        if not LABEL_PATTERN.match(label):
            return (
                "That does not look like a valid domain. "
                "Use letters, numbers and hyphens, like yourcompany.com."
            )
    # The last label (the TLD, e.g. "com") must be letters, at least 2,
    # or a punycode TLD like "xn--p1ai".
    tld = labels[-1]
    if not (tld.isalpha() and len(tld) >= 2) and not tld.startswith("xn--"):
        return "That does not look like a valid domain ending. Please check it."
    return None


def to_ascii_domain(domain: str) -> str:
    """Convert an international domain to its DNS (punycode) form.

    "münchen.de" -> "xn--mnchen-3ya.de". Plain ASCII domains pass through
    unchanged. We store the ASCII form so DNS lookups always work.
    """
    return domain.encode("idna").decode("ascii")


# --------------------------------------------------------------------------
# Verification tokens + DNS lookup
# --------------------------------------------------------------------------

def generate_token() -> str:
    """A fresh, unguessable verification code for one domain."""
    return secrets.token_urlsafe(24)


def txt_host(domain: str) -> str:
    """Full DNS name we look up: _exposure-watch.<domain>"""
    return f"{TXT_HOST_PREFIX}.{domain}"


def txt_value(token: str) -> str:
    """The exact TXT record value the user must publish."""
    return f"{TXT_VALUE_PREFIX}{token}"


def lookup_txt_records(host: str) -> list[str]:
    """Return all TXT record strings published at `host`.

    Uses dnspython (the standard library cannot do TXT lookups).
    Raises dns.exception.DNSException subclasses on any DNS problem —
    the caller turns those into a friendly message, never a crash.
    Kept as its own small function so tests can replace it with a fake.
    """
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 5.0  # give up after 5 seconds, don't hang the page
    answers = resolver.resolve(host, "TXT")
    records = []
    for answer in answers:
        # A TXT record can be split into chunks; join them back together.
        records.append(b"".join(answer.strings).decode("utf-8", "replace"))
    return records


# --- Verify rate limiting --------------------------------------------------
# Each "Verify" press costs a real DNS lookup, so we cap attempts per
# (user, domain): MAX_VERIFY_ATTEMPTS inside WINDOW_SECONDS. DNS changes
# can take a while to spread, so the cap is generous. In-memory is fine
# for now, same as the login rate limiter in auth.py.
MAX_VERIFY_ATTEMPTS = 10
VERIFY_WINDOW_SECONDS = 10 * 60  # 10 minutes
_verify_attempts: dict[str, list[float]] = defaultdict(list)


def _verify_key(user_id: int, domain_id: int) -> str:
    return f"{user_id}|{domain_id}"


def verify_rate_limited(user_id: int, domain_id: int) -> bool:
    """True if this user has pressed Verify too often for this domain."""
    key = _verify_key(user_id, domain_id)
    cutoff = time.time() - VERIFY_WINDOW_SECONDS
    _verify_attempts[key] = [t for t in _verify_attempts[key] if t > cutoff]
    return len(_verify_attempts[key]) >= MAX_VERIFY_ATTEMPTS


def record_verify_attempt(user_id: int, domain_id: int) -> None:
    _verify_attempts[_verify_key(user_id, domain_id)].append(time.time())


# --------------------------------------------------------------------------
# Actions (called by the web routes in main.py)
# --------------------------------------------------------------------------

def add_domain(user_id: int, raw_domain: str):
    """Validate and save a new domain. Returns (domain_row, error).

    Exactly one of the two values is set, same pattern as auth.signup().
    """
    domain = normalize_domain(raw_domain)
    error = validate_domain(domain)
    if error:
        return None, error
    try:
        domain = to_ascii_domain(domain)
    except (UnicodeError, ValueError):
        return None, "That does not look like a valid domain. Please check it."

    if database.get_domain_for_user(user_id, domain) is not None:
        return None, f"{domain} is already on your dashboard."

    # Step 4 plan gate: Free = 1 domain, manual scans only.
    # Pro = multiple domains + daily scans, alerts, history, PDF.
    user = database.get_user_by_id(user_id)
    if database.count_domains(user_id) >= database.user_domain_limit(user):
        return None, (
            "The Free plan includes 1 domain. Upgrade to watch "
            "more domains, with daily automatic scans, alerts, scan "
            "history and PDF reports."
        )

    domain_id = database.create_domain(user_id, domain, generate_token())
    return database.get_domain_by_id(user_id, domain_id), None


def verify_domain(user_id: int, domain_id: int):
    """Check the DNS TXT record. Returns (verified: bool, message: str).

    Every failure is a plain-language message, never an exception:
    DNS is slow and records take time to appear, so "not found yet"
    is a normal answer, not an error page.
    """
    row = database.get_domain_by_id(user_id, domain_id)
    if row is None:
        return False, "Domain not found."
    if row["verified_at"]:
        return True, f"{row['domain']} is already verified."

    if verify_rate_limited(user_id, domain_id):
        return False, (
            "Too many verification attempts. DNS changes can take time to "
            "spread — please wait 10 minutes and try again."
        )
    record_verify_attempt(user_id, domain_id)

    try:
        records = lookup_txt_records(txt_host(row["domain"]))
    except dns.resolver.NXDOMAIN:
        records = []  # the _exposure-watch name does not exist yet
    except dns.resolver.NoAnswer:
        records = []  # name exists, but no TXT record on it yet
    except dns.exception.DNSException:
        return False, (
            "We could not check DNS just now. Please wait a minute "
            "and press Verify again."
        )

    # The token is long and random, so finding it inside any TXT record
    # at our host is proof enough (some DNS providers split long values).
    if any(row["verification_token"] in record for record in records):
        database.mark_domain_verified(user_id, domain_id)
        return True, f"{row['domain']} is verified. Ownership confirmed."

    return False, (
        "Record not found yet. DNS can take time to update — check the "
        "host and value match exactly, wait a few minutes, and try again."
    )
