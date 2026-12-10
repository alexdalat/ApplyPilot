"""Detect ghosted applications — applied jobs with no email response.

A job is marked "ghosted" if:
  - applied_at is more than N days ago (default 7)
  - No tracking emails exist for it
  - Current tracking_status is None (no prior classification)
  - No other job at the same company received an email since it was applied
    to, and no reply left unmatched among that company's applications arrived
    since: that reply may be this job's.
"""

import logging
import sqlite3
from datetime import datetime, timezone, timedelta

from applypilot.tracking.matcher import _slug

log = logging.getLogger(__name__)


def detect_ghosted(
    applied_jobs: list[dict],
    ghosted_days: int = 7,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Mark jobs as ghosted if they have no response after N days.

    Args:
        applied_jobs: List of applied job dicts from get_applied_jobs().
        ghosted_days: Days after application before marking as ghosted.
        conn: Database connection.

    Returns:
        Number of jobs marked as ghosted.
    """
    from applypilot.database import get_connection, update_tracking_status
    from applypilot.scoring.tailor import resolve_company_key

    if conn is None:
        conn = get_connection()

    cutoff = datetime.now(timezone.utc) - timedelta(days=ghosted_days)
    ghosted_count = 0
    company_replies = _company_reply_times(conn)

    for job in applied_jobs:
        # Skip if already has a tracking status
        if job.get("tracking_status"):
            continue

        # Check if applied more than N days ago
        applied_at = job.get("applied_at")
        if not applied_at:
            continue

        try:
            applied_dt = datetime.fromisoformat(applied_at.replace("Z", "+00:00"))
            if applied_dt.tzinfo is None:
                applied_dt = applied_dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue

        if applied_dt > cutoff:
            continue  # Too recent

        # Check if any tracking emails exist for this job
        email_count = conn.execute(
            "SELECT COUNT(*) FROM tracking_emails WHERE job_url = ?",
            (job["url"],),
        ).fetchone()[0]

        if email_count > 0:
            continue  # Has emails, not ghosted

        key = _slug(resolve_company_key(job) or "")
        if key and any(
            url != job["url"] and received >= applied_dt
            for url, received in company_replies.get(key, ())
        ):
            continue

        # Mark as ghosted
        if update_tracking_status(job["url"], "ghosted", conn):
            ghosted_count += 1
            log.info("Marked as ghosted: %s (%s)", job.get("title", ""), job["url"][:60])

    return ghosted_count


def _company_reply_times(conn: sqlite3.Connection) -> dict[str, list[tuple[str, datetime]]]:
    """Map company slug to (job url, received_at) for every email stored on a job or left unmatched."""
    from applypilot.scoring.tailor import resolve_company_key
    from applypilot.tracking import UNMATCHED_EMAIL_JOB_URL
    from applypilot.tracking.matcher import email_employer

    rows = conn.execute(
        "SELECT j.url, j.company, j.application_url, j.site, j.strategy, e.received_at "
        "FROM tracking_emails e JOIN jobs j ON j.url = e.job_url "
        "WHERE e.received_at IS NOT NULL"
    ).fetchall()
    out: dict[str, list[tuple[str, datetime]]] = {}
    for row in rows:
        key = _slug(resolve_company_key(dict(row)) or "")
        if key:
            out.setdefault(key, []).append((row["url"], datetime.fromisoformat(row["received_at"])))
    unmatched = conn.execute(
        "SELECT sender, sender_name, subject, body_text, received_at FROM tracking_emails "
        "WHERE job_url = ? AND received_at IS NOT NULL", (UNMATCHED_EMAIL_JOB_URL,)
    ).fetchall()
    for row in unmatched:
        email = {"sender": row["sender"], "sender_name": row["sender_name"], "subject": row["subject"],
                 "body": row["body_text"]}
        for key in email_employer(email).keys:
            out.setdefault(key, []).append((UNMATCHED_EMAIL_JOB_URL, datetime.fromisoformat(row["received_at"])))
    return out
