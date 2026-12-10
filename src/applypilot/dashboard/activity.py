"""activity.json: what the pipeline did on each of the last 14 days."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta

from applypilot.dashboard.cards import local_day
from applypilot.dashboard.paths import now_iso
from applypilot.database import get_connection

ACTIVITY_VERSION = 2
ACTIVITY_DAYS = 14
# Transition target state -> the activity column it counts toward.
COUNTED_STATES = {
    "discovered": "discovered",
    "enriched": "enriched",
    "scored": "scored",
    "low_score": "scored",
    "tailored": "tailored",
    "applied": "applied",
    "apply_failed": "applyFailed",
    "needs_human": "needsHuman",
}
COLUMNS = tuple(dict.fromkeys(COUNTED_STATES.values()))


def _days(today: date) -> list[date]:
    return [today - timedelta(days=offset) for offset in range(ACTIVITY_DAYS)]


def day_counts(today: date) -> list[dict]:
    """Transitions per host-local day over the last ACTIVITY_DAYS days, newest first, every day present."""
    days = _days(today)
    states = list(COUNTED_STATES)
    # One spare day of margin: the UTC cut-off and the host-local days do not line up.
    rows = get_connection().execute(
        f"SELECT to_state, at FROM job_state_transitions WHERE to_state IN ({','.join('?' * len(states))}) "
        "AND datetime(at) >= datetime(?)",
        (*states, (days[-1] - timedelta(days=1)).isoformat()),
    ).fetchall()
    counts = Counter((local_day(at), COUNTED_STATES[state]) for state, at in rows)
    return [{"day": day.isoformat(), **{column: counts[(day, column)] for column in COLUMNS}} for day in days]


def activity_snapshot(today: date | None = None) -> dict:
    return {
        "version": ACTIVITY_VERSION,
        "generatedAt": now_iso(),
        "days": day_counts(today or datetime.now().astimezone().date()),
    }
