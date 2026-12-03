"""Email-driven tracking updates keep the canonical `state` column in sync."""

import sqlite3

from applypilot.database import (
    current_state,
    transition_state,
    update_tracking_status,
)


def _job_in_state(conn, seed_job, suffix, state):
    url = seed_job(conn, url_suffix=suffix, apply_status="applied",
                   applied_at="2026-11-25T00:00:00+00:00")["url"]
    transition_state(conn, url, state, reason="test setup", force=True)
    conn.commit()
    return url


def _committed_row(db_file, url):
    other = sqlite3.connect(db_file)
    try:
        return other.execute(
            "SELECT tracking_status, state FROM jobs WHERE url = ?", (url,)
        ).fetchone()
    finally:
        other.close()


def test_interview_email_moves_applied_job_to_interview(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-applied-interview", "applied")
    assert update_tracking_status(url, "interview", conn) is True
    assert current_state(conn, url) == "interview"


def test_offer_email_moves_applied_job_to_offer(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-applied-offer", "applied")
    update_tracking_status(url, "offer", conn)
    assert current_state(conn, url) == "offer"


def test_offer_email_moves_responded_job_to_offer(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-responded-offer", "applied")
    update_tracking_status(url, "confirmation", conn)
    update_tracking_status(url, "offer", conn)
    assert current_state(conn, url) == "offer"


def test_rejection_email_moves_ghosted_job_to_rejected(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-ghosted-rejected", "applied")
    update_tracking_status(url, "ghosted", conn)
    update_tracking_status(url, "rejection", conn)
    assert current_state(conn, url) == "rejected"


def test_interview_email_moves_ghosted_job_to_interview(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-ghosted-interview", "applied")
    update_tracking_status(url, "ghosted", conn)
    update_tracking_status(url, "interview", conn)
    assert current_state(conn, url) == "interview"


def test_tracking_status_and_state_are_committed_together(tmp_db, seed_job, tmp_path):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-commit", "applied")
    update_tracking_status(url, "ghosted", conn)
    assert _committed_row(tmp_path / "applypilot.db", url) == ("ghosted", "ghosted")


def test_tracking_update_records_audit_row(tmp_db, seed_job):
    conn = tmp_db()
    url = _job_in_state(conn, seed_job, "sync-audit", "applied")
    update_tracking_status(url, "interview", conn)
    row = conn.execute(
        "SELECT from_state, to_state, reason FROM job_state_transitions "
        "WHERE job_url = ? ORDER BY id DESC LIMIT 1", (url,)
    ).fetchone()
    assert tuple(row) == ("applied", "interview", "tracking:interview")
