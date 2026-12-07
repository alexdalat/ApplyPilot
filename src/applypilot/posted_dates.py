"""Employer-reported posting dates as the ISO 8601 forms SQLite's datetime() and the dashboard read."""

import logging
from datetime import date, datetime

log = logging.getLogger(__name__)

# Amazon's search API writes "May  7, 2026"; everything else arrives as ISO 8601.
NAMED_MONTH_FORMAT = "%B %d, %Y"


def iso_posted_at(value: str | date | datetime | None) -> str | None:
    """An ISO date, or an ISO datetime with its offset; None for no value. Raises ValueError when unreadable.

    A datetime with no offset keeps only its date: the hour is in a timezone the source did not say.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        posted = value
    elif isinstance(value, date):
        return value.isoformat()
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.strptime(text, NAMED_MONTH_FORMAT).date().isoformat()
        except ValueError:
            pass
        try:
            posted = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"unreadable posting date: {value!r}") from None
    else:
        raise ValueError(f"unreadable posting date: {value!r}")
    if posted.tzinfo is None:
        return posted.date().isoformat()
    return posted.isoformat()


def storable_posted_at(value, source: str) -> str | None:
    """iso_posted_at for a scraper about to store a job; an unreadable value is logged and the job stored undated.

    One posting with a date no rule reads must not cost the scraper the rest of its batch.
    """
    try:
        return iso_posted_at(value)
    except ValueError as e:
        log.warning("%s: %s; job stored without a posting date", source, e)
        return None
