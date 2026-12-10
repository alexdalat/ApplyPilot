"""The job page's slow half: full description, timeline, apply outcome, email tracking and emails of one job."""

from __future__ import annotations

from applypilot.dashboard.paths import utc_iso
from applypilot.database import get_connection

TIMELINE = (
    ("Discovered", "discovered_at"),
    ("Enriched", "detail_scraped_at"),
    ("Scored", "scored_at"),
    ("Tailored", "tailored_at"),
    ("Cover letter", "cover_letter_at"),
    ("Applied", "applied_at"),
    ("Last apply attempt", "last_attempted_at"),
)


def job_detail(url: str) -> dict:
    conn = get_connection()
    row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
    if row is None:
        raise LookupError(f"no job with url {url!r}")
    emails = conn.execute(
        "SELECT received_at, classification, subject, sender FROM tracking_emails WHERE job_url = ? "
        "ORDER BY datetime(received_at), email_id", (url,)
    ).fetchall()
    return {
        "url": url,
        "description": row["full_description"],
        "timeline": [{"label": label, "at": utc_iso(row[column])} for label, column in TIMELINE if row[column]],
        "apply": {
            "status": row["apply_status"],
            "attempts": row["apply_attempts"] or 0,
            "error": row["apply_error"],
            "needsHumanReason": row["needs_human_reason"],
            "durationMs": row["apply_duration_ms"],
        },
        "tracking": {
            "status": row["tracking_status"],
            "lastEmailAt": utc_iso(row["last_email_at"]),
            "nextAction": row["next_action"],
            "nextActionDue": row["next_action_due"],
        },
        "emails": [
            {"at": utc_iso(e["received_at"]), "kind": e["classification"], "subject": e["subject"] or "",
             "sender": e["sender"] or ""}
            for e in emails
        ],
    }
