"""Owner policy for which failed or parked jobs go back into the apply queue."""
from __future__ import annotations

from applypilot.apply.launcher import (
    PERMANENT_FAILURE_ATTEMPTS,
    mark_job,
    mark_result,
    reset_failed,
)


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
