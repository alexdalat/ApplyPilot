"""activity.json: per-day pipeline activity from the state audit trail."""

import time
from datetime import date

import pytest

from applypilot.dashboard import activity

TODAY = date(2026, 12, 7)


@pytest.fixture
def conn(tmp_db):
    return tmp_db()


@pytest.fixture
def new_york(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _transition(conn, to_state: str, at: str, url: str = "https://example.com/job/1") -> None:
    conn.execute("INSERT INTO job_state_transitions (job_url, from_state, to_state, at) VALUES (?, NULL, ?, ?)",
                 (url, to_state, at))
    conn.commit()


def _day(days: list[dict], day: str) -> dict:
    return next(row for row in days if row["day"] == day)


def test_days_cover_the_last_two_weeks_newest_first_with_zeros(conn):
    days = activity.day_counts(TODAY)

    assert [row["day"] for row in days][:2] == ["2026-12-07", "2026-12-06"]
    assert len(days) == activity.ACTIVITY_DAYS
    assert days[-1]["day"] == "2026-11-24"
    assert all(row[column] == 0 for row in days for column in activity.COLUMNS)


def test_low_scores_count_as_scored_and_unlisted_states_count_nowhere(conn, new_york):
    _transition(conn, "scored", "2026-12-06T15:00:00+00:00")
    _transition(conn, "low_score", "2026-12-06T16:00:00+00:00")
    _transition(conn, "archived", "2026-12-06T17:00:00+00:00")
    _transition(conn, "apply_failed", "2026-12-06T18:00:00.123+00:00")

    row = _day(activity.day_counts(TODAY), "2026-12-06")

    assert (row["scored"], row["applyFailed"], row["discovered"]) == (2, 1, 0)


def test_a_transition_just_after_utc_midnight_lands_on_the_host_local_previous_day(conn, new_york):
    _transition(conn, "applied", "2026-12-06T00:30:00+00:00")

    days = activity.day_counts(TODAY)

    assert (_day(days, "2026-12-05")["applied"], _day(days, "2026-12-06")["applied"]) == (1, 0)


def test_transitions_older_than_the_window_are_left_out(conn, new_york):
    _transition(conn, "tailored", "2026-11-20T12:00:00+00:00")

    assert sum(row["tailored"] for row in activity.day_counts(TODAY)) == 0
