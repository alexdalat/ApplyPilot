"""Stored ISO-8601 timestamps ('T' separator) compare correctly against SQLite's datetime('now')."""

from datetime import datetime, timedelta, timezone

from applypilot.database import get_in_flight_by_company, get_jobs_by_stage, get_stats

AGE_DAYS = 14


def _iso(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


def _urls(jobs):
    return {j["url"] for j in jobs}


def test_score_retry_due_a_minute_ago_is_pending(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, fit_score=None, score_error="429", score_attempts=1,
                   score_next_retry_at=_iso(-timedelta(minutes=1)))["url"]
    assert url in _urls(get_jobs_by_stage(conn, stage="pending_score", max_age_days=0, limit=0))


def test_enrich_retry_due_a_minute_ago_is_pending(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, detail_scraped_at=_iso(-timedelta(hours=1)),
                   detail_error_category="retriable",
                   enrich_next_retry_at=_iso(-timedelta(minutes=1)))["url"]
    assert url in _urls(get_jobs_by_stage(conn, stage="pending_detail", max_age_days=0, limit=0))


def test_job_just_past_the_age_cutoff_is_excluded(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, discovered_at=_iso(-timedelta(days=AGE_DAYS, minutes=1)))["url"]
    assert url not in _urls(get_jobs_by_stage(conn, stage="enriched", max_age_days=AGE_DAYS, limit=0))


def test_job_just_past_the_age_cutoff_counts_as_stale(tmp_db, seed_job, monkeypatch):
    from applypilot.config import DEFAULTS
    monkeypatch.setitem(DEFAULTS, "max_job_age_days", AGE_DAYS)
    conn = tmp_db()
    seed_job(conn, discovered_at=_iso(-timedelta(days=AGE_DAYS, minutes=1)))
    assert get_stats(conn)["skipped_stale"] == 1


def test_application_just_past_the_window_is_not_in_flight(tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, apply_status="applied",
             applied_at=_iso(-timedelta(days=AGE_DAYS, minutes=1)))
    assert get_in_flight_by_company(conn, max_window_days=AGE_DAYS) == {}
