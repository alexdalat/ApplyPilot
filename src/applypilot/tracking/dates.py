"""Email dates: Gmail's RFC 2822 Date header to the UTC ISO-8601 the DB compares as strings."""

import sqlite3
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

# (table, key column, date column, row filter). Stub jobs take applied_at from the email date.
_EMAIL_DATE_COLUMNS = [
    ("tracking_emails", "email_id", "received_at", "1"),
    ("jobs", "url", "last_email_at", "1"),
    ("jobs", "url", "applied_at", "url LIKE 'manual://%'"),
]


def to_utc_iso(header_date: str) -> str:
    """Convert an RFC 2822 Date header to UTC ISO-8601; raises ValueError when unparseable."""
    dt = parsedate_to_datetime(header_date)
    if dt.tzinfo is None:
        # RFC 5322 3.3: a "-0000" zone is UTC with no local offset known.
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _is_iso(value: str) -> bool:
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def normalize_stored_dates(conn: sqlite3.Connection) -> int:
    """Rewrite stored RFC 2822 email dates as UTC ISO-8601. Returns the number of values changed."""
    changed = 0
    for table, key, column, row_filter in _EMAIL_DATE_COLUMNS:
        rows = conn.execute(
            f"SELECT {key}, {column} FROM {table} WHERE {column} IS NOT NULL AND {row_filter}"
        ).fetchall()
        for row_key, value in rows:
            if _is_iso(value):
                continue
            conn.execute(
                f"UPDATE {table} SET {column} = ? WHERE {key} = ?",
                (to_utc_iso(value), row_key),
            )
            changed += 1
    conn.commit()
    return changed
