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


def test_lock_from_crashed_run_hours_ago_is_released(tmp_db, seed_job):
    from applypilot.apply.launcher import STALE_LOCK_MINUTES, acquire_job

    conn = tmp_db()
    stale = seed_job(conn, apply_status="in_progress", agent_id="worker-0",
                     fit_score=BELOW_MIN_SCORE,
                     last_attempted_at=_iso_ago(minutes=STALE_LOCK_MINUTES + 30))
    conn.execute("UPDATE jobs SET state = 'applying' WHERE url = ?", (stale["url"],))
    conn.commit()

    acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)

    assert _row(conn, stale["url"])["apply_status"] is None
    assert current_state(conn, stale["url"]) == "ready_to_apply"


def test_released_stale_lock_frees_its_ats_lane_for_other_jobs(tmp_db, seed_job):
    from applypilot.apply.launcher import STALE_LOCK_MINUTES, acquire_job

    conn = tmp_db()
    seed_job(conn, apply_status="in_progress", agent_id="worker-0",
             fit_score=BELOW_MIN_SCORE, application_url=GREENHOUSE_URL,
             last_attempted_at=_iso_ago(minutes=STALE_LOCK_MINUTES + 30))
    waiting = seed_job(conn, company="globex", application_url=OTHER_GREENHOUSE_URL)

    acquired = acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)

    assert acquired is not None and acquired["url"] == waiting["url"]


def test_lock_held_for_a_full_agent_session_is_kept(tmp_db, seed_job):
    from applypilot import config
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    session_minutes = config.DEFAULTS["apply_session_timeout"] // 60
    live = seed_job(conn, apply_status="in_progress", agent_id="worker-0",
                    fit_score=BELOW_MIN_SCORE,
                    last_attempted_at=_iso_ago(minutes=session_minutes))

    acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)

    row = _row(conn, live["url"])
    assert (row["apply_status"], row["agent_id"]) == ("in_progress", "worker-0")


def test_job_discovered_before_the_age_cutoff_is_not_acquired(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    max_age_days = 1
    seed_job(conn, discovered_at=_iso_ago(days=max_age_days, hours=2))

    assert acquire_job(min_score=MIN_SCORE, max_age_days=max_age_days) is None


def test_job_discovered_within_the_age_cutoff_is_acquired(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    max_age_days = 1
    job = seed_job(conn, discovered_at=_iso_ago(hours=20))

    assert acquire_job(min_score=MIN_SCORE, max_age_days=max_age_days)["url"] == job["url"]


SIMPLYHIRED_APPLIED = "https://www.simplyhired.com/job?jk=123"
SIMPLYHIRED_OPEN = "https://www.simplyhired.com/job?jk=999"


def _seed_simplyhired_pair(conn, seed_job):
    seed_job(conn, url=SIMPLYHIRED_APPLIED, application_url=SIMPLYHIRED_APPLIED,
             apply_status="applied")
    seed_job(conn, url=SIMPLYHIRED_OPEN, application_url=SIMPLYHIRED_OPEN,
             company="globex")


def test_target_url_already_applied_does_not_fall_back_to_a_sibling_job(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    _seed_simplyhired_pair(conn, seed_job)

    assert acquire_job(target_url=SIMPLYHIRED_APPLIED) is None
    assert _row(conn, SIMPLYHIRED_OPEN)["apply_status"] is None


def test_target_url_acquires_its_own_eligible_job(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    _seed_simplyhired_pair(conn, seed_job)

    assert acquire_job(target_url=SIMPLYHIRED_OPEN)["url"] == SIMPLYHIRED_OPEN


def test_target_url_matching_several_jobs_by_prefix_acquires_none(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    seed_job(conn, url="https://www.simplyhired.com/job?jk=1",
             application_url="https://www.simplyhired.com/job?jk=1")
    seed_job(conn, url="https://www.simplyhired.com/job?jk=2",
             application_url="https://www.simplyhired.com/job?jk=2", company="globex")

    assert acquire_job(target_url="https://www.simplyhired.com/job") is None


def test_target_url_matching_one_job_by_prefix_acquires_it(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    job = seed_job(conn, url="https://jobs.example.org/posting/42?src=feed",
                   application_url="https://jobs.example.org/posting/42?src=feed")

    acquired = acquire_job(target_url="https://jobs.example.org/posting/42/")

    assert acquired["url"] == job["url"]


def test_target_listing_whose_application_was_already_submitted_is_not_acquired(
    tmp_db, seed_job,
):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    seed_job(conn, url="https://www.linkedin.com/jobs/view/1",
             application_url=GREENHOUSE_URL, apply_status="applied")
    repost = seed_job(conn, url="https://www.linkedin.com/jobs/view/2",
                      application_url=GREENHOUSE_URL)

    assert acquire_job(target_url=repost["url"]) is None
    assert _row(conn, repost["url"])["apply_status"] is None


def test_target_application_url_shared_by_listings_acquires_the_tailored_one(
    tmp_db, seed_job,
):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    seed_job(conn, url="https://www.linkedin.com/jobs/view/1",
             application_url=GREENHOUSE_URL, tailored_resume_path=None)
    tailored = seed_job(conn, url="https://www.linkedin.com/jobs/view/2",
                        application_url=GREENHOUSE_URL)

    assert acquire_job(target_url=GREENHOUSE_URL)["url"] == tailored["url"]
