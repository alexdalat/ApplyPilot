"""activity.json: what the pipeline did on each of the last 14 days, and the state of its systemd timers."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from datetime import UTC, date, datetime, timedelta

from applypilot.dashboard.cards import local_day
from applypilot.dashboard.paths import now_iso
from applypilot.database import get_connection

ACTIVITY_VERSION = 1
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
TIMERS = (("applypilot-discover", "Nightly crawl"), ("applypilot-daily", "Daily tailor and apply"))
SYSTEMCTL = "systemctl"
SERVICE_PROPERTIES = "LoadState,ActiveState,Result"
LOADED = "loaded"
USEC_PER_S = 1_000_000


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


def _systemctl(*args: str) -> str:
    return subprocess.run([SYSTEMCTL, "--user", *args], capture_output=True, text=True, check=True).stdout


def _usec_iso(value: int | None) -> str | None:
    # A timer that never ran or is running now reports null or 0.
    if not value:
        return None
    return datetime.fromtimestamp(value / USEC_PER_S, UTC).isoformat()


def _properties(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def timers() -> list[dict] | None:
    """State of each pipeline timer and its service; None when this host has no systemctl."""
    if shutil.which(SYSTEMCTL) is None:
        return None
    listed = {timer["unit"]: timer for timer in json.loads(_systemctl("list-timers", "--all", "--output=json"))}
    result = []
    for unit, label in TIMERS:
        service = _properties(_systemctl("show", f"{unit}.service", "-p", SERVICE_PROPERTIES))
        installed = service.get("LoadState") == LOADED
        timer = listed.get(f"{unit}.timer", {})
        result.append({
            "unit": unit,
            "label": label,
            "installed": installed,
            "state": service["ActiveState"] if installed else None,
            "result": service["Result"] if installed else None,
            "lastAt": _usec_iso(timer.get("last")),
            "nextAt": _usec_iso(timer.get("next")),
        })
    return result


def activity_snapshot(today: date | None = None) -> dict:
    return {
        "version": ACTIVITY_VERSION,
        "generatedAt": now_iso(),
        "days": day_counts(today or datetime.now().astimezone().date()),
        "timers": timers(),
    }
