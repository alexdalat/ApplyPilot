"""Job-lock heartbeat: a worker holding a job for longer than the stale window keeps it.

The DB, acquire_job, refresh_lock and the orchestrator wait helper run for
real against a tmp DB.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

GREENHOUSE_URL = "https://boards.greenhouse.io/acme/jobs/1"
MIN_SCORE = 7


def _iso_ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _held_past_stale_window(conn, seed_job, **overrides):
    from applypilot.apply.launcher import STALE_LOCK_MINUTES

    fields = {"application_url": GREENHOUSE_URL, "apply_status": "in_progress",
              "agent_id": "worker-0"}
    fields.update(overrides)
    job = seed_job(conn, last_attempted_at=_iso_ago(minutes=STALE_LOCK_MINUTES + 30),
                   **fields)
    return job["url"]


def _row(conn, url):
    return conn.execute(
        "SELECT apply_status, agent_id FROM jobs WHERE url = ?", (url,),
    ).fetchone()


def test_lock_held_past_stale_window_without_heartbeat_is_taken_by_another_worker(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job

    conn = tmp_db()
    url = _held_past_stale_window(conn, seed_job)

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)["url"] == url


def test_heartbeat_keeps_a_long_held_lock_from_another_worker(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job, refresh_lock

    conn = tmp_db()
    url = _held_past_stale_window(conn, seed_job)

    refresh_lock(url, worker_id=0)

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1) is None
    assert tuple(_row(conn, url)) == ("in_progress", "worker-0")


def test_heartbeat_does_not_refresh_a_lock_another_worker_owns(tmp_db, seed_job):
    from applypilot.apply.launcher import acquire_job, refresh_lock

    conn = tmp_db()
    url = _held_past_stale_window(conn, seed_job, agent_id="worker-2")

    refresh_lock(url, worker_id=0)

    assert acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1)["url"] == url


def test_heartbeat_does_not_relock_a_job_that_is_no_longer_in_progress(tmp_db, seed_job):
    from applypilot.apply.launcher import refresh_lock

    conn = tmp_db()
    url = _held_past_stale_window(conn, seed_job, apply_status="failed")

    refresh_lock(url, worker_id=0)

    assert tuple(_row(conn, url)) == ("failed", "worker-0")
    stale_at = datetime.fromisoformat(
        conn.execute("SELECT last_attempted_at FROM jobs WHERE url = ?", (url,)).fetchone()[0])
    assert datetime.now(timezone.utc) - stale_at > timedelta(hours=1)


def test_waiting_for_the_user_keeps_the_lock_fresh(tmp_db, seed_job, monkeypatch):
    from applypilot.apply import launcher, orchestrator

    monkeypatch.setattr(launcher, "LOCK_HEARTBEAT_SECONDS", 0)
    monkeypatch.setattr(orchestrator, "_WAIT_POLL_SECONDS", 0.01)
    conn = tmp_db()
    url = _held_past_stale_window(conn, seed_job)
    user_done = threading.Event()
    threading.Timer(0.2, user_done.set).start()

    orchestrator._wait_holding_lock(user_done, threading.Event(), url, worker_id=0)

    assert launcher.acquire_job(min_score=MIN_SCORE, max_age_days=0, worker_id=1) is None
