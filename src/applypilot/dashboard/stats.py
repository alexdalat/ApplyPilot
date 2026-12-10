"""stats.json: the pipeline timers with what their last run did and what the next would take, and application analytics."""

from __future__ import annotations

import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from applypilot.apply.queue import AGENT_APPLIED_REASON, preview
from applypilot.config import DEFAULTS
from applypilot.dashboard import systemd
from applypilot.dashboard.cards import local_day
from applypilot.dashboard.paths import STATS_FILE, write_json
from applypilot.dashboard.stages import STAGE_META, classify_job
from applypilot.database import _ANNOUNCED_AT, count_jobs_by_stage, get_connection, live_posting_clause
from applypilot.employer import employer_name
from applypilot.pasted_job import PASTE_REASON
from applypilot.pipeline import DEFAULT_BATCH_LIMIT
from applypilot.scoring.tailor import TAILORED_REASON, select_tailor_batch

STATS_VERSION = 1
CALENDAR_DAYS = 35
MAX_WEEKS = 8
WINDOW_DAYS = 30
TOP_CAUSES = 8
TOP_EMPLOYERS = 10
OTHER_CAUSE = "other"
NO_REASON = "no reason"
UNKNOWN_EMPLOYER = "Unknown"
ACQUIRE_PREFIX = "acquire_job: "
# Hand fixes to the data, not apply attempts.
DATA_REPAIR_PREFIX = "data repair: "
# `applypilot apply` with no --limit attempts every job.
NO_LIMIT = 0
LIMIT_FLAG = "--limit"
DAILY_UNIT = "applypilot-daily"
DISCOVER_UNIT = "applypilot-discover"
TRACK_UNIT = "applypilot-track"
TAILOR_STEP, APPLY_STEP = "Tailor", "Apply"
APPLIED = "applied"
NO_EMAIL_OUTCOME = APPLIED
OUTCOMES = ("track_offer", "track_interview", "track_rejection", "track_follow_up", "track_confirmation",
            "track_ghosted", NO_EMAIL_OUTCOME)
REPLIED = frozenset({"track_offer", "track_interview", "track_rejection", "track_follow_up"})
INTERVIEWED = frozenset({"track_offer", "track_interview"})
NO_EMAIL_LABEL = "No email"
NO_EMAIL_COLOR = "#94a3b8"
APPLY_STATES = (APPLIED, "needs_human", "apply_failed", "manual_only")
# What classify_job reads; the description only as a flag.
CLASSIFY_COLUMNS = (
    "url, company, site, strategy, application_url, apply_category, apply_status, applied_at, state, "
    "tracking_status, tailored_resume_path, fit_score, eligibility, tailor_attempts, cover_letter_path, "
    "apply_error, detail_error, (full_description IS NOT NULL) AS full_description"
)
# Last-run counts: label -> (to_state, transition reason or None for any).
RUN_COUNTS = {
    DISCOVER_UNIT: (("Discovered", ("discovered",), None), ("Enriched", ("enriched",), None),
                    ("Scored", ("scored", "low_score"), None), ("Fit", ("scored",), None)),
    DAILY_UNIT: (("Tailored", ("tailored",), None), ("Tailor failed", ("tailor_failed",), None),
                 ("Applied", (APPLIED,), AGENT_APPLIED_REASON), ("Apply failed", ("apply_failed",), None),
                 ("Needs human", ("needs_human",), None), ("Manual", ("manual_only",), None)),
}
NOISE = "noise"
EMAIL_LABELS = {
    "confirmation": "Confirmation", "rejection": "Rejected", "interview": "Interview", "follow_up": "Follow-Up",
    "offer": "Offer", "other": "Other",
}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def outcome(row) -> str:
    stage, tab = classify_job(row)
    return stage if tab == APPLIED and stage in OUTCOMES else NO_EMAIL_OUTCOME


def _auto_urls(conn: sqlite3.Connection) -> set[str]:
    return {url for (url,) in conn.execute(
        "SELECT job_url FROM job_state_transitions WHERE to_state = ? AND reason = ?", (APPLIED, AGENT_APPLIED_REASON),
    )}


def _applied_jobs(conn: sqlite3.Connection) -> list[dict]:
    auto = _auto_urls(conn)
    rows = conn.execute(f"SELECT {CLASSIFY_COLUMNS} FROM jobs WHERE applied_at IS NOT NULL").fetchall()
    return [{**dict(row), "auto": row["url"] in auto, "outcome": outcome(row), "day": local_day(row["applied_at"])}
            for row in rows]


def totals(applied: list[dict]) -> dict:
    auto = sum(job["auto"] for job in applied)
    return {
        "applied": len(applied),
        "auto": auto,
        "hand": len(applied) - auto,
        "replied": sum(job["outcome"] in REPLIED for job in applied),
        "interviews": sum(job["outcome"] in INTERVIEWED for job in applied),
        "offers": sum(job["outcome"] == "track_offer" for job in applied),
    }


def calendar_days(applied: list[dict], today: date) -> list[dict]:
    counts = Counter((job["day"], job["auto"]) for job in applied)
    days = [today - timedelta(days=offset) for offset in range(CALENDAR_DAYS)]
    return [{"day": day.isoformat(), "auto": counts[(day, True)], "hand": counts[(day, False)]} for day in days]


def weeks(applied: list[dict]) -> list[dict]:
    by_week: dict[date, Counter] = defaultdict(Counter)
    for job in applied:
        by_week[_monday(job["day"])][job["outcome"]] += 1
    newest = sorted(by_week, reverse=True)[:MAX_WEEKS]
    return [{"week": week.isoformat(), "applied": sum(by_week[week].values()),
             "outcomes": {key: by_week[week][key] for key in OUTCOMES}} for week in newest]


def outcome_legend() -> list[dict]:
    legend = []
    for key in OUTCOMES:
        if key == NO_EMAIL_OUTCOME:
            legend.append({"key": key, "label": NO_EMAIL_LABEL, "color": NO_EMAIL_COLOR})
        else:
            label, color, _ = STAGE_META[key]
            legend.append({"key": key, "label": label, "color": color})
    return legend


def _ranked(causes: Counter) -> list[tuple[str, int]]:
    ranked = sorted(causes.items(), key=lambda item: (-item[1], item[0]))
    top, rest = ranked[:TOP_CAUSES], ranked[TOP_CAUSES:]
    if rest:
        top.append((OTHER_CAUSE, sum(count for _, count in rest)))
    return top


def _cause(reason: str | None) -> str:
    if not reason:
        return NO_REASON
    return reason.removeprefix(ACQUIRE_PREFIX)


def attempts(conn: sqlite3.Connection, since: datetime) -> dict:
    states = (*APPLY_STATES, "tailored", "tailor_failed")
    rows = conn.execute(
        f"SELECT to_state, reason FROM job_state_transitions "
        f"WHERE to_state IN ({','.join('?' * len(states))}) AND datetime(at) >= datetime(?)",
        (*states, since.isoformat()),
    ).fetchall()
    applied = 0
    causes: dict[str, Counter] = defaultdict(Counter)
    tailor: Counter = Counter()
    for state, reason in rows:
        if state == APPLIED:
            applied += reason == AGENT_APPLIED_REASON
        elif state == "tailored":
            if reason == TAILORED_REASON:
                tailor["tailored"] += 1
        elif state == "tailor_failed":
            tailor[_cause(reason)] += 1
        elif not (state == "manual_only" and (reason == PASTE_REASON or (reason or "").startswith(DATA_REPAIR_PREFIX))):
            causes[state][_cause(reason)] += 1
    apply_rows = [{"state": APPLIED, "cause": None, "count": applied}]
    for state in APPLY_STATES[1:]:
        apply_rows += [{"state": state, "cause": cause, "count": count} for cause, count in _ranked(causes[state])]
    ok = tailor.pop("tailored", 0)
    tailor_rows = [{"cause": "tailored", "count": ok}]
    tailor_rows += [{"cause": cause, "count": count} for cause, count in sorted(tailor.items(), key=lambda i: -i[1])]
    return {"since": since.astimezone().date().isoformat(), "apply": apply_rows, "tailor": tailor_rows}


def conversion(conn: sqlite3.Connection, since: datetime) -> dict:
    """Jobs discovered since `since` that are still listed or were applied to, through each step; each step nests."""
    live, live_params = live_posting_clause()
    rows = conn.execute(
        f"SELECT {CLASSIFY_COLUMNS} FROM jobs WHERE datetime(discovered_at) >= datetime(?) AND {live}",
        (since.isoformat(), *live_params),
    ).fetchall()
    min_score = DEFAULTS["min_score"]
    steps = (
        ("Found", lambda row: True),
        ("Described", lambda row: row["full_description"]),
        ("Scored", lambda row: row["fit_score"] is not None),
        ("Fit", lambda row: row["fit_score"] >= min_score),
        ("Tailored", lambda row: row["tailored_resume_path"]),
        ("Applied", lambda row: row["applied_at"]),
        ("Replied", lambda row: outcome(row) in REPLIED),
        ("Interview", lambda row: outcome(row) in INTERVIEWED),
    )
    remaining = list(rows)
    counts = []
    for label, keep in steps:
        remaining = [row for row in remaining if keep(row)]
        counts.append({"label": label, "count": len(remaining)})
    return {"since": since.astimezone().date().isoformat(), "steps": counts}


def posted_to_applied_days(conn: sqlite3.Connection, since: datetime) -> float | None:
    """Median days from a job's announcement to its automatic application, over applications since `since`."""
    gaps = [gap for (gap,) in conn.execute(
        f"SELECT julianday(j.applied_at) - julianday({_ANNOUNCED_AT}) FROM jobs j "
        "WHERE j.applied_at IS NOT NULL AND datetime(j.applied_at) >= datetime(?) AND j.url IN ("
        "  SELECT job_url FROM job_state_transitions WHERE to_state = ? AND reason = ?)",
        (since.isoformat(), APPLIED, AGENT_APPLIED_REASON),
    ) if gap is not None]
    return round(statistics.median(gaps), 1) if gaps else None


def employers(applied: list[dict]) -> list[dict]:
    groups: dict[str, dict] = {}
    for job in applied:
        name = employer_name(job) or UNKNOWN_EMPLOYER
        group = groups.setdefault(name.casefold(), {"names": Counter(), "applied": 0, "replied": 0, "interviews": 0})
        group["names"][name] += 1
        group["applied"] += 1
        group["replied"] += job["outcome"] in REPLIED
        group["interviews"] += job["outcome"] in INTERVIEWED
    rows = [{"name": group["names"].most_common(1)[0][0], "applied": group["applied"], "replied": group["replied"],
             "interviews": group["interviews"]} for group in groups.values()]
    rows.sort(key=lambda row: (-row["applied"], -row["replied"], row["name"].casefold()))
    return rows[:TOP_EMPLOYERS]


def run_counts(conn: sqlite3.Connection, unit: str, started_at: str, ended_at: str) -> list[dict]:
    """What a run did between its start and end, counted from the state audit trail (tracking: classified emails)."""
    if unit == TRACK_UNIT:
        found = Counter(dict(conn.execute(
            "SELECT classification, COUNT(*) FROM tracking_emails WHERE classification != ? "
            "AND datetime(classified_at) >= datetime(?) AND datetime(classified_at) <= datetime(?) "
            "GROUP BY classification", (NOISE, started_at, ended_at),
        ).fetchall()))
        labels = {**EMAIL_LABELS, **{word: word for word in found if word not in EMAIL_LABELS}}
        return [{"label": label, "count": found[word]} for word, label in labels.items()]
    counts = []
    for label, states, reason in RUN_COUNTS.get(unit, ()):
        sql = (f"SELECT COUNT(*) FROM job_state_transitions WHERE to_state IN ({','.join('?' * len(states))}) "
               "AND datetime(at) >= datetime(?) AND datetime(at) <= datetime(?)")
        params: list = [*states, started_at, ended_at]
        if reason is not None:
            sql += " AND reason = ?"
            params.append(reason)
        counts.append({"label": label, "count": conn.execute(sql, params).fetchone()[0]})
    return counts


def _limit(argvs: list[list[str]], step: str, default: int) -> int:
    for argv in argvs:
        if systemd.step_label(argv) == step and LIMIT_FLAG in argv:
            return int(argv[argv.index(LIMIT_FLAG) + 1])
    return default


def daily_queue(conn: sqlite3.Connection, argvs: list[list[str]]) -> dict:
    """What the daily run would tailor and apply to if it started now."""
    tailor_limit = _limit(argvs, TAILOR_STEP, DEFAULT_BATCH_LIMIT)
    apply_limit = _limit(argvs, APPLY_STEP, NO_LIMIT)
    batch = select_tailor_batch(conn, DEFAULTS["min_score"], tailor_limit, None)
    queue = preview(conn)
    return {
        "tailor": {"take": len(batch.jobs), "eligible": batch.eligible, "overCap": batch.over_cap,
                   "limit": tailor_limit},
        "apply": {"take": min(apply_limit, queue.ready) if apply_limit else queue.ready, "ready": queue.ready,
                  "overCap": queue.over_cap, "manual": queue.manual, "parked": queue.parked, "limit": apply_limit},
    }


def _timer_views(conn: sqlite3.Connection, units: list[systemd.Unit] | None, now: datetime) -> list[dict] | None:
    if units is None:
        return None
    views = []
    for unit in units:
        view = unit.view
        if view["last"] is not None:
            ended = view["last"]["finishedAt"] or _iso(now)
            view["last"]["counts"] = run_counts(conn, view["unit"], view["last"]["startedAt"], ended)
        views.append(view)
    return views


def stats_snapshot(now: datetime | None = None) -> dict:
    from applypilot.enrichment.detail import count_pending_detail

    now = now or datetime.now(UTC)
    today = now.astimezone().date()
    since = now - timedelta(days=WINDOW_DAYS)
    conn = get_connection()
    units = systemd.read_units()
    daily = next((u for u in units or () if u.view["unit"] == DAILY_UNIT and u.view["installed"]), None)
    applied = _applied_jobs(conn)
    return {
        "version": STATS_VERSION,
        "generatedAt": _iso(now),
        "timers": _timer_views(conn, units, now),
        "queue": {
            "daily": daily_queue(conn, daily.argvs) if daily else None,
            "crawl": {"enrich": count_pending_detail(conn), "score": count_jobs_by_stage(conn, "pending_score")},
        },
        "totals": totals(applied),
        "days": calendar_days(applied, today),
        "weeks": weeks(applied),
        "outcomes": outcome_legend(),
        "attempts": attempts(conn, since),
        "conversion": conversion(conn, since),
        "postedToAppliedDays": posted_to_applied_days(conn, since),
        "employers": employers(applied),
    }


def write_stats(out_dir: Path) -> None:
    write_json(out_dir / STATS_FILE, stats_snapshot())
