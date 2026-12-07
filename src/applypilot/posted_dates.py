"""Employer-reported posting dates as the ISO 8601 forms SQLite's datetime() and the dashboard read."""

from datetime import date, datetime

# Amazon's search API writes "May  7, 2026"; everything else arrives as ISO 8601.
NAMED_MONTH_FORMAT = "%B %d, %Y"


def iso_posted_at(value: str | date | datetime | None) -> str | None:
    """An ISO date, or an ISO datetime with its offset; None for no value. Raises ValueError when unreadable.

    A datetime with no offset keeps only its date: the hour is in a timezone the source did not say.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        posted = value
    elif isinstance(value, date):
        return value.isoformat()
    else:
        text = value.strip()
        try:
            return datetime.strptime(text, NAMED_MONTH_FORMAT).date().isoformat()
        except ValueError:
            pass
        try:
            posted = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"unreadable posting date: {value!r}") from None
    if posted.tzinfo is None:
        return posted.date().isoformat()
    return posted.isoformat()
