"""stats.json analytics as the owner reads them on the Stats tab, from the jobs table and the state audit trail."""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from applypilot.apply.queue import AGENT_APPLIED_REASON
from applypilot.dashboard import stats, systemd
from applypilot.pasted_job import PASTE_REASON

NOW = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
SINCE = NOW - timedelta(days=stats.WINDOW_DAYS)
SRC = Path(__file__).resolve().parents[1] / "src"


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


def _transition(conn, url: str, to_state: str, at: str, reason: str | None = None) -> None:
    conn.execute("INSERT INTO job_state_transitions (job_url, from_state, to_state, at, reason) VALUES (?, NULL, ?, ?, ?)",
                 (url, to_state, at, reason))
    conn.commit()


def _applied(conn, seed_job, suffix: str, applied_at: str = "2026-12-08T15:00:00+00:00", auto: bool = True,
             **overrides) -> str:
    row = {"apply_status": "applied", "applied_at": applied_at, "state": "applied", **overrides}
    url = seed_job(conn, url_suffix=suffix, **row)["url"]
    _transition(conn, url, "applied", applied_at, AGENT_APPLIED_REASON if auto else "tracking:stub")
    return url


def test_an_interview_state_beats_a_confirmation_email_and_counts_as_a_reply(conn, seed_job):
    _applied(conn, seed_job, "ford", state="interview", tracking_status="confirmation")

    totals = stats.totals(stats._applied_jobs(conn))

    assert (totals["replied"], totals["interviews"], totals["offers"]) == (1, 1, 0)


def test_a_confirmation_is_a_receipt_and_not_a_reply(conn, seed_job):
    _applied(conn, seed_job, "acme", tracking_status="confirmation")

    applied = stats._applied_jobs(conn)

    assert (applied[0]["outcome"], stats.totals(applied)["replied"]) == ("track_confirmation", 0)


def test_auto_and_by_hand_split_on_the_applied_transition_reason(conn, seed_job):
    _applied(conn, seed_job, "agent")
    _applied(conn, seed_job, "stub", auto=False)

    totals = stats.totals(stats._applied_jobs(conn))

    assert (totals["applied"], totals["auto"], totals["hand"]) == (2, 1, 1)


def test_an_application_on_a_sunday_evening_new_york_time_falls_in_the_week_of_the_monday_before(
    conn, seed_job, new_york,
):
    _applied(conn, seed_job, "late", applied_at="2026-12-07T03:00:00+00:00")

    assert [week["week"] for week in stats.weeks(stats._applied_jobs(conn))] == ["2026-11-30"]


def test_the_calendar_has_35_zero_filled_days_newest_first():
    days = stats.calendar_days([], date(2026, 12, 10))

    assert (len(days), days[0]["day"], days[-1]["day"]) == (35, "2026-12-10", "2026-11-06")
    assert all(day["auto"] == day["hand"] == 0 for day in days)


def test_weeks_with_no_application_are_skipped_and_at_most_eight_are_kept(conn, seed_job, new_york):
    first_monday = date(2026, 9, 7)
    for n in range(10):
        if n == 8:
            continue
        monday = first_monday + timedelta(weeks=n)
        _applied(conn, seed_job, f"w{n}", applied_at=f"{monday.isoformat()}T16:00:00+00:00")

    weeks = [week["week"] for week in stats.weeks(stats._applied_jobs(conn))]

    expected = [first_monday + timedelta(weeks=n) for n in (9, 7, 6, 5, 4, 3, 2, 1)]
    assert weeks == [monday.isoformat() for monday in expected]


def test_apply_causes_strip_the_acquire_prefix_keep_the_top_eight_and_sum_the_rest(conn):
    at = "2026-12-05T12:00:00+00:00"
    for n in range(10):
        for _ in range(10 - n):
            _transition(conn, f"https://x/{n}", "apply_failed", at, f"cause-{n}")
    _transition(conn, "https://x/m", "manual_only", at, "acquire_job: manual ATS")
    _transition(conn, "https://x/p", "manual_only", at, PASTE_REASON)
    _transition(conn, "https://x/r", "manual_only", at, "data repair: tailored with no application_url")
    _transition(conn, "https://x/a", "applied", at, AGENT_APPLIED_REASON)

    rows = stats.attempts(conn, SINCE)["apply"]

    failed = [(row["cause"], row["count"]) for row in rows if row["state"] == "apply_failed"]
    assert failed == [*[(f"cause-{n}", 10 - n) for n in range(8)], ("other", 3)]
    assert [(row["cause"], row["count"]) for row in rows if row["state"] == "manual_only"] == [("manual ATS", 1)]
    assert rows[0] == {"state": "applied", "cause": None, "count": 1}


def test_tailoring_results_count_ok_runs_and_failures_by_reason(conn):
    at = "2026-12-05T12:00:00+00:00"
    _transition(conn, "https://x/1", "tailored", at, "tailored OK")
    _transition(conn, "https://x/2", "tailor_failed", at, "failed_fit")
    _transition(conn, "https://x/3", "tailor_failed", at, "failed_fit")
    _transition(conn, "https://x/4", "tailored", "2026-11-01T12:00:00+00:00", "tailored OK")

    assert stats.attempts(conn, SINCE)["tailor"] == [{"cause": "tailored", "count": 1},
                                                    {"cause": "failed_fit", "count": 2}]


def test_conversion_steps_nest_and_count_an_applied_job_whose_posting_expired(conn, seed_job, posting_retention):
    # Expiry is decided against the database clock, so this test runs on the real date.
    now = datetime.now(UTC)
    recent = (now - timedelta(days=5)).isoformat()
    posted_long_ago = "2026-09-01"
    seed_job(conn, url_suffix="found", discovered_at=recent, full_description=None, fit_score=None,
             tailored_resume_path=None)
    seed_job(conn, url_suffix="low", discovered_at=recent, fit_score=3, tailored_resume_path=None)
    seed_job(conn, url_suffix="fit", discovered_at=recent, fit_score=9, tailored_resume_path=None)
    _applied(conn, seed_job, "sent", discovered_at=recent, posted_at=posted_long_ago, tracking_status="rejection")
    seed_job(conn, url_suffix="expired", discovered_at=recent, posted_at=posted_long_ago, fit_score=9)

    steps = stats.conversion(conn, now - timedelta(days=stats.WINDOW_DAYS))["steps"]

    assert [(step["label"], step["count"]) for step in steps] == [
        ("Found", 4), ("Described", 3), ("Scored", 3), ("Fit", 2), ("Tailored", 1), ("Applied", 1), ("Replied", 1),
        ("Interview", 0)]


@pytest.mark.parametrize(("gaps", "median"), [((1, 2, 6), 2.0), ((1, 2, 4, 6), 3.0), ((), None)])
def test_posted_to_applied_is_the_median_gap_in_days(conn, seed_job, gaps, median):
    applied_at = NOW - timedelta(days=1)
    for n, gap in enumerate(gaps):
        announced = (applied_at - timedelta(days=gap)).isoformat()
        _applied(conn, seed_job, f"gap-{n}", applied_at=applied_at.isoformat(), discovered_at=announced)

    assert stats.posted_to_applied_days(conn, SINCE) == median


def test_employers_group_spellings_under_the_most_frequent_one(conn, seed_job):
    _applied(conn, seed_job, "s1", company="SpaceX")
    _applied(conn, seed_job, "s2", company="SpaceX", tracking_status="rejection")
    _applied(conn, seed_job, "s3", company="Spacex")
    _applied(conn, seed_job, "f1", company="Ford", state="interview")

    rows = stats.employers(stats._applied_jobs(conn))

    assert rows == [{"name": "SpaceX", "applied": 3, "replied": 1, "interviews": 0},
                    {"name": "Ford", "applied": 1, "replied": 1, "interviews": 1}]


def test_last_run_counts_take_transitions_inside_the_run_and_none_a_second_after_it(conn):
    _transition(conn, "https://x/1", "applied", "2026-12-09T19:30:00+00:00", AGENT_APPLIED_REASON)
    _transition(conn, "https://x/2", "applied", "2026-12-09T20:08:36+00:00", AGENT_APPLIED_REASON)
    _transition(conn, "https://x/3", "tailored", "2026-12-09T19:10:00+00:00", "tailored OK")

    counts = stats.run_counts(conn, stats.DAILY_UNIT, "2026-12-09T19:05:08+00:00", "2026-12-09T20:08:35+00:00")

    assert {row["label"]: row["count"] for row in counts}["Applied"] == 1
    assert {row["label"]: row["count"] for row in counts}["Tailored"] == 1


def test_a_running_crawl_counts_up_to_now(conn):
    _transition(conn, "https://x/1", "discovered", (NOW - timedelta(minutes=1)).isoformat())
    unit = systemd.Unit(view={"unit": stats.DISCOVER_UNIT, "last": {
        "startedAt": (NOW - timedelta(hours=1)).isoformat(), "finishedAt": None, "result": None, "steps": []}},
        argvs=[])

    [view] = stats._timer_views(conn, [unit], NOW)

    assert {row["label"]: row["count"] for row in view["last"]["counts"]}["Discovered"] == 1


def test_tracking_counts_each_classified_email_but_noise(conn, seed_job):
    url = seed_job(conn)["url"]
    for n, classification in enumerate(("rejection", "rejection", "noise", "confirmation")):
        conn.execute("INSERT INTO tracking_emails (email_id, job_url, classification, classified_at) VALUES (?, ?, ?, ?)",
                     (f"e{n}", url, classification, "2026-12-09T23:01:30+00:00"))
    conn.commit()

    counts = stats.run_counts(conn, stats.TRACK_UNIT, "2026-12-09T23:01:01+00:00", "2026-12-09T23:02:06+00:00")

    assert {row["label"]: row["count"] for row in counts if row["count"]} == {"Rejected": 2, "Confirmation": 1}


def test_the_apply_limit_caps_what_a_run_takes_but_not_what_is_ready(conn, seed_job):
    for n in range(3):
        seed_job(conn, url_suffix=f"ready-{n}", company=f"employer-{n}",
                 application_url=f"https://jobs.lever.co/employer-{n}/1")
    argvs = [["/x/applypilot", "run", "tailor", "--limit", "50"],
             ["/usr/bin/xvfb-run", "-a", "/x/applypilot", "apply", "--limit", "2", "--no-hitl"]]

    apply = stats.daily_queue(conn, argvs)["apply"]

    assert (apply["take"], apply["ready"], apply["limit"]) == (2, 3, 2)


def test_the_stats_command_writes_stats_json(tmp_db, tmp_path):
    tmp_db()
    out = tmp_path / "web_data"
    out.mkdir()
    env = {**os.environ, "APPLYPILOT_DIR": str(tmp_path), "PYTHONPATH": str(SRC), "PATH": str(tmp_path)}

    subprocess.run([sys.executable, "-m", "applypilot.dashboard", str(out), "stats"], env=env, check=True,
                   capture_output=True)

    written = json.loads((out / "stats.json").read_text())
    assert (written["version"], written["timers"], written["queue"]["daily"]) == (1, None, None)
