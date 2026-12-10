"""The apply queue: which jobs acquire_job may take, in what order, and a preview of what a run would take.

Imports no browser code, so the dashboard can preview the queue cheaply.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from applypilot import config
from applypilot.database import get_in_flight_by_company, live_posting_clause
from applypilot.scoring.tailor import resolve_company_key

# The transition reason mark_result writes when the agent submitted an application.
AGENT_APPLIED_REASON = "submission completed"
# A job whose application URL another row holds under one of these statuses is never applied to again.
IN_FLIGHT_STATUSES = ("applied", "in_progress", "needs_human", "manual")
CANDIDATE_ORDER = "j.fit_score DESC, j.discovered_at DESC, j.url"
# A bypassPermissions agent must not be sent back to a page it flagged as
# adversarial; these stay parked until a human reviews them.
NEVER_REQUEUE_REASON = "security_concern"


def candidate_where(min_score: int, max_age_days: int, max_score: int | None = None) -> tuple[str, list]:
    """WHERE condition (table alias `j`) and params of the jobs acquire_job may take, before the duplicate guard."""
    conditions = [
        "j.tailored_resume_path IS NOT NULL",
        "(j.apply_status IS NULL OR j.apply_status = 'failed')",
        "(j.apply_attempts IS NULL OR j.apply_attempts < ?)",
        "j.fit_score >= ?",
        "j.application_url IS NOT NULL",
        "j.application_url != ''",
        "(j.eligibility IS NULL OR j.eligibility = 'eligible')",
    ]
    params: list = [config.DEFAULTS["max_apply_attempts"], min_score]
    if max_score is not None:
        conditions.append("j.fit_score <= ?")
        params.append(max_score)
    blocked_sites, blocked_patterns = config.load_blocked_sites()
    for site in sorted(blocked_sites):
        conditions.append("j.site != ?")
        params.append(site)
    for pattern in blocked_patterns:
        conditions.append("j.url NOT LIKE ?")
        params.append(pattern)
    if max_age_days and max_age_days > 0:
        conditions.append("datetime(j.discovered_at) > datetime('now', ?)")
        params.append(f"-{max_age_days} days")
    # An explicit --url skips this: an expired posting is still the owner's to apply to.
    live, live_params = live_posting_clause()
    conditions.append(live)
    params.extend(live_params)
    return " AND ".join(conditions), params


def parked_for_requeue_where(no_hitl: bool) -> tuple[str, list]:
    """WHERE condition and params of the needs_human jobs an apply start returns to the queue.

    Unattended (`no_hitl`) starts re-queue only jobs acquire_job would still take after counting the parked try.
    """
    where = "apply_status = 'needs_human' AND COALESCE(needs_human_reason, '') != ?"
    params: list = [NEVER_REQUEUE_REASON]
    if no_hitl:
        where += " AND COALESCE(apply_attempts, 0) + 1 < ?"
        params.append(config.DEFAULTS["max_apply_attempts"])
    return where, params


def in_flight_counts(conn: sqlite3.Connection) -> Counter:
    """In-flight applications per company key, each within its company's cap window."""
    now = datetime.now(UTC)
    counts: Counter = Counter()
    for key, stamps in get_in_flight_by_company(conn).items():
        _, window = config.get_company_limit(key)
        cutoff = (now - timedelta(days=window)).isoformat()
        counts[key] = sum(1 for ts in stamps if ts and ts > cutoff)
    return counts


def over_cap(job: dict, counts: Counter) -> bool:
    key = resolve_company_key(job)
    if not key:
        return False
    cap, _ = config.get_company_limit(key)
    if cap < 0:
        return False
    return cap == 0 or counts[key] >= cap


def acquire_order(candidates: Iterable, counts: Counter) -> list:
    """Companies with the fewest in-flight applications first, then the highest fit; ties keep the SQL order.

    Net effect: a run cycles through every eligible employer once before a second role at any one of them.
    """
    return sorted(candidates, key=lambda c: (counts[resolve_company_key(dict(c))], -(c["fit_score"] or 0)))


def in_flight_application_urls(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Application URL -> the rows holding it in flight; a pasted job's own url counts as its application URL."""
    statuses = ",".join("?" * len(IN_FLIGHT_STATUSES))
    owners: dict[str, set[str]] = {}
    for url, application_url in conn.execute(
        f"SELECT url, application_url FROM jobs WHERE apply_status IN ({statuses})", IN_FLIGHT_STATUSES
    ):
        _hold(owners, url, application_url)
    return owners


def _hold(owners: dict[str, set[str]], url: str, application_url: str | None) -> None:
    for held in (url, application_url):
        if held:
            owners.setdefault(held, set()).add(url)


def _duplicate(job: dict, owners: dict[str, set[str]]) -> bool:
    return bool(owners.get(job["application_url"], set()) - {job["url"]})


@dataclass(frozen=True)
class ApplyQueue:
    """What an unattended apply run started now would do, in acquire_job's order."""

    urls: list[str]
    ready: int
    over_cap: int
    manual: int
    parked: int


def preview(conn: sqlite3.Connection, min_score: int | None = None, max_age_days: int | None = None) -> ApplyQueue:
    """Walk the queue as successive acquire_job calls would, each taken job applied before the next call.

    `ready` jobs would be applied to, `manual` ones parked as manual ATS, `over_cap` ones skipped by their company's
    cap; `parked` needs_human jobs would be re-queued by a `--no-hitl` start on top of these.
    """
    if min_score is None:
        min_score = config.DEFAULTS["min_score"]
    if max_age_days is None:
        max_age_days = config.DEFAULTS["max_job_age_days"]
    where, params = candidate_where(min_score, max_age_days)
    remaining = [dict(row) for row in conn.execute(
        f"SELECT j.url, j.application_url, j.company, j.site, j.strategy, j.fit_score "
        f"FROM jobs j WHERE {where} ORDER BY {CANDIDATE_ORDER}", params,
    )]
    owners = in_flight_application_urls(conn)
    counts = in_flight_counts(conn)
    taken: list[str] = []
    manual = 0
    while True:
        pick = next((job for job in acquire_order(remaining, counts)
                     if not _duplicate(job, owners) and not over_cap(job, counts)), None)
        if pick is None:
            break
        remaining.remove(pick)
        _hold(owners, pick["url"], pick["application_url"])
        if config.is_manual_ats(pick["application_url"]):
            manual += 1
            continue
        taken.append(pick["url"])
        key = resolve_company_key(pick)
        if key:
            counts[key] += 1
    parked_where, parked_params = parked_for_requeue_where(no_hitl=True)
    parked = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE {parked_where}", parked_params).fetchone()[0]
    return ApplyQueue(
        urls=taken,
        ready=len(taken),
        over_cap=sum(1 for job in remaining if not _duplicate(job, owners)),
        manual=manual,
        parked=parked,
    )
