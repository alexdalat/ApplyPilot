"""Startup re-queue of jobs parked as needs_human by a previous session."""
from __future__ import annotations

from applypilot.apply.orchestrator import requeue_parked_jobs


def _row(conn, url):
    return conn.execute(
        "SELECT apply_status, state, needs_human_reason FROM jobs WHERE url = ?",
        (url,),
    ).fetchone()


def test_captcha_park_is_requeued(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="needs_human", needs_human_reason="captcha",
                   state="needs_human")

    requeue_parked_jobs(conn)

    assert tuple(_row(conn, job["url"])) == (None, "ready_to_apply", None)


def test_security_concern_park_stays_parked(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="needs_human",
                   needs_human_reason="security_concern", state="needs_human")

    requeue_parked_jobs(conn)

    assert tuple(_row(conn, job["url"])) == ("needs_human", "needs_human", "security_concern")


def test_returns_number_of_requeued_jobs(tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, apply_status="needs_human", needs_human_reason="captcha")
    seed_job(conn, apply_status="needs_human", needs_human_reason="sms_verification")
    seed_job(conn, apply_status="needs_human", needs_human_reason="security_concern")
    seed_job(conn, apply_status=None)

    assert requeue_parked_jobs(conn) == 2
