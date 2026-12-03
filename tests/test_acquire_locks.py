"""acquire_job's job locks: HITL resume, stale-lock release, age filter, --url lookup.

The DB, acquire_job and the HITL helpers run for real against a tmp DB.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from applypilot.database import current_state

GREENHOUSE_URL = "https://boards.greenhouse.io/acme/jobs/1"
OTHER_GREENHOUSE_URL = "https://boards.greenhouse.io/globex/jobs/2"
BELOW_MIN_SCORE = 5
MIN_SCORE = 7


def _iso_ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _row(conn, url):
    return conn.execute(
        "SELECT apply_status, agent_id, last_attempted_at FROM jobs WHERE url = ?",
        (url,),
    ).fetchone()


def _park_for_hitl(conn, seed_job):
    from applypilot.apply.launcher import acquire_job, mark_needs_human

    job = seed_job(conn, application_url=GREENHOUSE_URL)
    acquired = acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=0)
    assert acquired["url"] == job["url"]
    mark_needs_human(job["url"], "login_required", GREENHOUSE_URL, "Log in")
    return job["url"]


def test_job_resumed_after_hitl_cannot_be_acquired_by_another_worker(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job, reset_needs_human

    conn = tmp_db()
    url = _park_for_hitl(conn, seed_job)

    reset_needs_human(url, worker_id=0)

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1) is None
    row = _row(conn, url)
    assert (row["apply_status"], row["agent_id"]) == ("in_progress", "worker-0")
    assert current_state(conn, url) == "applying"


def test_job_resumed_after_long_hitl_pause_gets_a_fresh_lock_time(tmp_db, seed_job):
    from applypilot.apply.launcher import reset_needs_human

    conn = tmp_db()
    url = _park_for_hitl(conn, seed_job)
    conn.execute("UPDATE jobs SET last_attempted_at = ? WHERE url = ?",
                 (_iso_ago(hours=5), url))
    conn.commit()
    resumed_at = datetime.now(timezone.utc)

    reset_needs_human(url, worker_id=0)

    locked_at = datetime.fromisoformat(_row(conn, url)["last_attempted_at"])
    assert locked_at >= resumed_at


def test_startup_requeue_of_all_parked_jobs_unlocks_them(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job, reset_needs_human

    conn = tmp_db()
    url = _park_for_hitl(conn, seed_job)

    assert reset_needs_human() == 1

    row = _row(conn, url)
    assert (row["apply_status"], row["agent_id"]) == (None, None)
    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)["url"] == url
