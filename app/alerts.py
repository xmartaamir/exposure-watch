"""Status-change alerts (step 4, Pro).

When a Pro domain is scanned and a check's status differs from the
previous scan, we store one alert row per changed check and, if SMTP
is configured in the environment, send one summary email.

Honesty rule: if SMTP is not configured (or sending fails) the alert
is still stored and logged, with email_status saying exactly that --
'not_configured' or 'failed'. We never claim an email was sent when
it was not.
"""

import logging
import smtplib
from email.message import EmailMessage

from . import config, database

logger = logging.getLogger("exposure_watch.alerts")

CHECK_NAMES = {
    "dmarc": "Email impersonation",
    "ssl": "SSL certificate",
    "spf": "SPF record",
}

STATUS_LABELS = {
    "passed": "PASSED",
    "expires_soon": "EXPIRES SOON",
    "at_risk": "AT RISK",
    "could_not_check": "COULD NOT CHECK",
}


def _status_of(result) -> str:
    return result["status"] if isinstance(result, dict) else result.status


def _key_of(result) -> str:
    return result["check_key"] if isinstance(result, dict) else result.key


def find_status_changes(previous_results, new_results):
    """[(check_key, old_status, new_status), ...] for changed checks.

    No previous scan (first ever scan) = no changes: there is nothing
    to compare against, so no alert spam on day one.
    """
    if not previous_results:
        return []
    previous = {_key_of(r): _status_of(r) for r in previous_results}
    changes = []
    for result in new_results:
        key, new_status = _key_of(result), _status_of(result)
        old_status = previous.get(key)
        if old_status is not None and old_status != new_status:
            changes.append((key, old_status, new_status))
    return changes


def send_alert_email(to_email: str, domain: str, messages: list[str]) -> str:
    """Email the alert summary. Returns 'sent'/'failed'/'not_configured'.

    Never raises: a broken mail server must not break scanning.
    """
    if not config.SMTP_HOST or not config.SMTP_FROM:
        logger.info(
            "Alert for %s stored only (SMTP not configured): %s",
            domain, "; ".join(messages),
        )
        return "not_configured"
    email = EmailMessage()
    email["From"] = config.SMTP_FROM
    email["To"] = to_email
    email["Subject"] = f"Exposure Watch alert: {domain} status changed"
    email.set_content(
        f"Something changed for {domain}:\n\n"
        + "\n".join(f"- {m}" for m in messages)
        + "\n\nOpen Exposure Watch to see the full report and fix steps.\n"
    )
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as smtp:
            if config.SMTP_USE_TLS:
                smtp.starttls()
            if config.SMTP_USERNAME:
                smtp.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
            smtp.send_message(email)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("Alert email for %s failed: %s", domain, exc)
        return "failed"
    return "sent"


def create_alerts_for_scan(user, domain_row, scan_id,
                           previous_results, new_results) -> list[int]:
    """Store (and email, if configured) alerts for status changes.

    `user`/`domain_row` are database rows. Returns the alert ids created
    (empty when nothing changed). Caller enforces the Pro gate.
    """
    changes = find_status_changes(previous_results, new_results)
    if not changes:
        return []
    domain = domain_row["domain"]
    messages = [
        f"{CHECK_NAMES.get(key, key)} for {domain} changed from "
        f"{STATUS_LABELS.get(old, old)} to {STATUS_LABELS.get(new, new)}."
        for key, old, new in changes
    ]
    email_status = send_alert_email(user["email"], domain, messages)
    return [
        database.create_alert(
            user["id"], domain_row["id"], scan_id, key, old, new,
            message, email_status,
        )
        for (key, old, new), message in zip(changes, messages)
    ]
