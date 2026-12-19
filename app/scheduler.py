"""Daily automatic scans (step 4, Pro).

A background asyncio task, started by the app lifespan in main.py,
wakes up every DAILY_SCAN_INTERVAL_SECONDS (default 24h) and scans
every verified domain owned by a Pro user. Free users are manual-scan
only and are never touched here.

A domain is only re-scanned when its last scan is at least one
interval old (or it has never been scanned), so restarting the
server does not re-scan everything and re-alert on the same change.
Each scan goes through checks.run_checks, so alerts on status change
are created exactly as for a manual Pro scan.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from . import checks, config, database

logger = logging.getLogger("exposure_watch.scheduler")


def _is_due(user_id: int, domain_id: int, interval_seconds: int,
            now: datetime | None = None) -> bool:
    """True if the domain has no scan, or its last scan is old enough."""
    scan, _ = database.get_latest_scan(user_id, domain_id)
    if scan is None:
        return True
    try:
        # SQLite datetime('now') is UTC: "YYYY-MM-DD HH:MM:SS".
        last = datetime.strptime(scan["created_at"], "%Y-%m-%d %H:%M:%S")
        last = last.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return True
    now = now or datetime.now(timezone.utc)
    return now - last >= timedelta(seconds=interval_seconds)


def run_daily_scans(force: bool = False, interval_seconds: int | None = None):
    """Scan every due verified Pro domain once. Returns a summary dict.

    Synchronous (the checks do blocking network I/O); the async loop
    below runs it in a thread. Tests call this directly with the
    network faked. One domain failing never stops the others.
    """
    interval = (
        config.DAILY_SCAN_INTERVAL_SECONDS
        if interval_seconds is None else interval_seconds
    )
    summary = {"scanned": 0, "skipped_not_due": 0, "errors": 0, "domain_ids": []}
    for row in database.list_verified_pro_domains():
        user_id, domain_id = row["user_id"], row["domain_id"]
        if not force and not _is_due(user_id, domain_id, interval):
            summary["skipped_not_due"] += 1
            continue
        try:
            results, error = checks.run_checks(
                user_id, domain_id, source="daily", scheduled=True
            )
        except Exception:  # a scheduler must survive any single failure
            logger.exception("Daily scan crashed for domain_id=%s", domain_id)
            summary["errors"] += 1
            continue
        if error:
            logger.warning("Daily scan skipped domain_id=%s: %s", domain_id, error)
            summary["errors"] += 1
            continue
        summary["scanned"] += 1
        summary["domain_ids"].append(domain_id)
    logger.info("Daily scan pass: %s", summary)
    return summary


async def scheduler_loop(interval_seconds: int | None = None,
                         initial_delay_seconds: int | None = None):
    """Run a scan pass after a short delay, then every interval."""
    interval = (
        config.DAILY_SCAN_INTERVAL_SECONDS
        if interval_seconds is None else interval_seconds
    )
    delay = (
        config.DAILY_SCAN_INITIAL_DELAY_SECONDS
        if initial_delay_seconds is None else initial_delay_seconds
    )
    if delay > 0:
        await asyncio.sleep(delay)
    while True:
        try:
            await asyncio.to_thread(run_daily_scans, False, interval)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily scan pass failed; will retry next interval")
        await asyncio.sleep(interval)


def start_scheduler() -> asyncio.Task | None:
    """Start the background task, or None if automatic scans are off."""
    if config.DAILY_SCAN_INTERVAL_SECONDS <= 0:
        logger.info("Daily scans disabled (DAILY_SCAN_INTERVAL_SECONDS<=0)")
        return None
    return asyncio.create_task(scheduler_loop())


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
