"""Email-driven tracking updates keep the canonical `state` column in sync."""

import sqlite3

import pytest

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


_UNMATCHED_CONFIRMATION = {
    "id": "msg-1",
    "sender": "no-reply@us.greenhouse-mail.io",
    "subject": "Thank you for applying to Honor",
    "snippet": "We received your application for Software Engineer.",
    "date": "2026-11-23T15:00:00+00:00",
}


def test_stub_job_from_confirmation_is_in_responded_state(tmp_db):
    from applypilot.database import create_stub_job
    conn = tmp_db()
    url = create_stub_job(_UNMATCHED_CONFIRMATION, "confirmation", conn)
    row = conn.execute(
        "SELECT tracking_status, state FROM jobs WHERE url = ?", (url,)
    ).fetchone()
    assert tuple(row) == ("confirmation", "responded")


def test_stub_job_records_its_applied_origin(tmp_db):
    from applypilot.database import create_stub_job, state_history
    conn = tmp_db()
    url = create_stub_job(_UNMATCHED_CONFIRMATION, "confirmation", conn)
    path = [(h["from_state"], h["to_state"]) for h in reversed(state_history(conn, url))]
    assert path == [(None, "applied"), ("applied", "responded")]


def test_stub_job_follows_a_later_rejection(tmp_db):
    from applypilot.database import create_stub_job
    conn = tmp_db()
    url = create_stub_job(_UNMATCHED_CONFIRMATION, "confirmation", conn)
    update_tracking_status(url, "rejection", conn)
    assert current_state(conn, url) == "rejected"


def test_stub_job_is_not_queued_for_enrichment(tmp_db):
    from applypilot.database import create_stub_job, get_jobs_by_stage
    conn = tmp_db()
    url = create_stub_job(_UNMATCHED_CONFIRMATION, "confirmation", conn)
    pending = get_jobs_by_stage(conn, stage="pending_detail", max_age_days=0, limit=0)
    assert url not in {j["url"] for j in pending}


def test_stub_job_rejects_unknown_classification(tmp_db):
    from applypilot.database import create_stub_job
    conn = tmp_db()
    with pytest.raises(ValueError, match="noise"):
        create_stub_job(_UNMATCHED_CONFIRMATION, "noise", conn)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
