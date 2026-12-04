"""Owner policy for which failed or parked jobs go back into the apply queue."""
from __future__ import annotations

from applypilot import config
from applypilot.apply.hitl import mark_needs_human
from applypilot.apply.launcher import (
    PERMANENT_FAILURE_ATTEMPTS,
    acquire_job,
    mark_job,
    mark_result,
    reset_failed,
)
from applypilot.apply.orchestrator import requeue_parked_jobs

MAX_ATTEMPTS = config.DEFAULTS["max_apply_attempts"]
MIN_SCORE = 7


def _apply_row(conn, url):
    return conn.execute(
        "SELECT apply_status, apply_attempts, apply_error, state FROM jobs WHERE url = ?",
        (url,),
    ).fetchone()


def test_reset_failed_requeues_a_retryable_failure(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="failed", apply_attempts=2,
                   apply_error="page_error", state="apply_failed")

    assert reset_failed() == 1

    row = _apply_row(conn, job["url"])
    assert (row["apply_status"], row["apply_attempts"], row["state"]) == (None, 0, "ready_to_apply")


def test_reset_failed_keeps_a_permanent_agent_failure(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="in_progress")
    mark_result(job["url"], "failed", error="not_eligible_location", permanent=True)

    assert reset_failed() == 0

    row = _apply_row(conn, job["url"])
    assert (row["apply_status"], row["apply_error"], row["state"]) == (
        "failed", "not_eligible_location", "apply_failed")


def test_reset_failed_keeps_a_job_marked_failed_from_the_cli(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn)
    mark_job(job["url"], "failed", reason="consulting firm")

    reset_failed()

    assert _apply_row(conn, job["url"])["apply_status"] == "failed"


def test_reset_failed_keeps_a_manually_skipped_job(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="failed", apply_error="manually skipped",
                   apply_attempts=PERMANENT_FAILURE_ATTEMPTS, state="manual_only")

    reset_failed()

    assert _apply_row(conn, job["url"])["apply_status"] == "failed"


def test_reset_failed_keeps_manual_and_other_statuses(tmp_db, seed_job):
    conn = tmp_db()
    manual = seed_job(conn, apply_status="manual", apply_attempts=1, state="manual_only")
    other = seed_job(conn, apply_status="expired", apply_attempts=1)

    assert reset_failed() == 0

    assert _apply_row(conn, manual["url"])["apply_status"] == "manual"
    assert _apply_row(conn, other["url"])["apply_status"] == "expired"


def _park(conn, seed_job, attempts):
    return seed_job(conn, apply_status="needs_human", needs_human_reason="captcha",
                    apply_attempts=attempts, state="needs_human")["url"]


def test_unattended_start_requeues_a_parked_job_and_counts_the_try(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=0)

    assert requeue_parked_jobs(conn, no_hitl=True) == 1

    row = _apply_row(conn, url)
    assert (row["apply_status"], row["apply_attempts"], row["state"]) == (None, 1, "ready_to_apply")


def test_unattended_start_leaves_a_job_without_tries_left_parked(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=MAX_ATTEMPTS - 1)

    assert requeue_parked_jobs(conn, no_hitl=True) == 0

    row = _apply_row(conn, url)
    assert (row["apply_status"], row["apply_attempts"], row["state"]) == (
        "needs_human", MAX_ATTEMPTS - 1, "needs_human")


def test_unattended_requeued_job_can_be_acquired(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=MAX_ATTEMPTS - 2)

    requeue_parked_jobs(conn, no_hitl=True)

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=0)["url"] == url


def test_unattended_starts_stop_retrying_a_job_that_keeps_parking(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=0)

    tries = 0
    for _ in range(MAX_ATTEMPTS + 2):
        requeue_parked_jobs(conn, no_hitl=True)
        job = acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=0)
        if job is None:
            break
        tries += 1
        mark_needs_human(url, "captcha", job["application_url"], "Solve the captcha")

    # The parked run before the first start is the first try.
    assert tries == MAX_ATTEMPTS - 1
    assert _apply_row(conn, url)["apply_status"] == "needs_human"


def test_attended_start_requeues_a_job_that_used_up_its_unattended_tries(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=MAX_ATTEMPTS)

    assert requeue_parked_jobs(conn, no_hitl=False) == 1

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=0)["url"] == url


def test_attended_start_does_not_count_the_requeue_as_a_try(tmp_db, seed_job):
    conn = tmp_db()
    url = _park(conn, seed_job, attempts=1)

    requeue_parked_jobs(conn, no_hitl=False)

    assert _apply_row(conn, url)["apply_attempts"] == 1


def test_attended_start_keeps_a_security_concern_parked(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, apply_status="needs_human", needs_human_reason="security_concern",
                   apply_attempts=0, state="needs_human")["url"]

    assert requeue_parked_jobs(conn, no_hitl=False) == 0

    assert _apply_row(conn, url)["apply_status"] == "needs_human"
