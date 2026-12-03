"""reset_by_category re-queues only failed or parked work."""

import pytest

from applypilot.database import reset_by_category


def _apply_columns(conn, url):
    return tuple(conn.execute(
        "SELECT apply_status, apply_category FROM jobs WHERE url = ?", (url,)
    ).fetchone())


@pytest.mark.parametrize("category, status", [
    ("applied", "applied"),
    ("in_progress", "in_progress"),
    ("needs_human", "needs_human"),
])
def test_refuses_category_of_submitted_or_in_flight_work(tmp_db, seed_job, category, status):
    conn = tmp_db()
    url = seed_job(conn, apply_status=status, apply_category=category)["url"]
    with pytest.raises(ValueError, match="blocked_technical"):
        reset_by_category(category, conn)
    assert _apply_columns(conn, url) == (status, category)


def test_resets_blocked_technical_jobs(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, apply_status="failed", apply_error="captcha",
                   apply_category="blocked_technical", apply_attempts=3)["url"]
    assert reset_by_category("blocked_technical", conn) == 1
    assert _apply_columns(conn, url) == (None, None)


def test_leaves_job_with_applied_at_untouched(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, apply_status="failed", apply_error="captcha",
                   apply_category="blocked_technical",
                   applied_at="2026-11-01T00:00:00+00:00")["url"]
    assert reset_by_category("blocked_technical", conn) == 0
    assert _apply_columns(conn, url) == ("failed", "blocked_technical")


def test_reset_moves_state_back_to_ready_to_apply(tmp_db, seed_job):
    from applypilot.database import current_state, state_history, transition_state
    conn = tmp_db()
    url = seed_job(conn, apply_status="failed", apply_error="captcha",
                   apply_category="blocked_technical")["url"]
    transition_state(conn, url, "apply_failed", reason="test setup", force=True)
    conn.commit()
    reset_by_category("blocked_technical", conn)
    assert current_state(conn, url) == "ready_to_apply"
    latest = state_history(conn, url)[0]
    assert (latest["from_state"], latest["to_state"]) == ("apply_failed", "ready_to_apply")
