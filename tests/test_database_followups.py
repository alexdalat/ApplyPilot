"""Stage selection, counting, write retry and category reset in the database layer."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from applypilot.database import (
    count_jobs_by_stage,
    get_jobs_by_stage,
    reset_by_category,
    write_with_retry,
)

MIN_SCORE = 8
MAX_AGE_DAYS = 14
# Past the discovery cutoff and inside the posting retention, so only the age filter decides.
PAST_MAX_AGE_DAYS = MAX_AGE_DAYS + 2


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _urls(jobs: list[dict]) -> set[str]:
    return {j["url"] for j in jobs}


def test_age_filter_excludes_old_never_scraped_job_from_pending_detail(tmp_db, seed_job):
    conn = tmp_db()
    old = seed_job(conn, detail_scraped_at=None, full_description=None,
                   discovered_at=_iso(PAST_MAX_AGE_DAYS))["url"]
    fresh = seed_job(conn, detail_scraped_at=None, full_description=None,
                     discovered_at=_iso(1))["url"]

    jobs = get_jobs_by_stage(conn, stage="pending_detail",
                             max_age_days=MAX_AGE_DAYS, limit=0)

    assert _urls(jobs) == {fresh}
    assert old not in _urls(jobs)


def test_disabled_age_filter_includes_old_never_scraped_job_in_pending_detail(tmp_db, seed_job):
    conn = tmp_db()
    old = seed_job(conn, detail_scraped_at=None, full_description=None,
                   discovered_at=_iso(PAST_MAX_AGE_DAYS))["url"]

    jobs = get_jobs_by_stage(conn, stage="pending_detail", max_age_days=0, limit=0)

    assert _urls(jobs) == {old}


def _rows_written(conn, url):
    return conn.execute("SELECT COUNT(*) FROM jobs WHERE url = ?", (url,)).fetchone()[0]


def _insert_then_raise(conn, url, exc):
    conn.execute("INSERT INTO jobs (url, title) VALUES (?, 'partial')", (url,))
    raise exc


@pytest.mark.parametrize("exc", [
    ValueError("illegal transition"),
    sqlite3.OperationalError("no such column: bogus"),
])
def test_failed_write_leaves_no_pending_transaction(tmp_db, exc):
    conn = tmp_db()
    url = "https://example.com/job/partial"

    with pytest.raises(type(exc)):
        write_with_retry(conn, _insert_then_raise, conn, url, exc)

    assert not conn.in_transaction
    conn.execute("UPDATE jobs SET title = title")
    conn.commit()
    assert _rows_written(conn, url) == 0


def _seed_stage_boundaries(conn, seed_job):
    """Rows on both sides of every pending_score/tailor/cover clause."""
    old = _iso(PAST_MAX_AGE_DAYS)
    future = _iso(-1)
    unscored = dict(fit_score=None, tailored_resume_path=None, cover_letter_path=None)
    # pending_score
    seed_job(conn, **unscored)
    seed_job(conn, **unscored, score_error="llm", score_attempts=2)
    seed_job(conn, **unscored, score_error="llm", score_attempts=5)
    seed_job(conn, **unscored, score_error="llm", score_attempts=1, score_next_retry_at=future)
    seed_job(conn, **unscored, full_description=None)
    seed_job(conn, **unscored, discovered_at=old)
    # pending_tailor
    untailored = dict(fit_score=9, tailored_resume_path=None, cover_letter_path=None, state="scored")
    seed_job(conn, **untailored)
    seed_job(conn, **{**untailored, "fit_score": MIN_SCORE - 1})
    seed_job(conn, **untailored, tailor_attempts=5)
    seed_job(conn, **untailored, eligibility="non_us_only")
    seed_job(conn, **untailored, eligibility="eligible", site="greenhouse")
    seed_job(conn, **untailored, discovered_at=old)
    # pending_cover
    tailored = dict(fit_score=9, tailored_resume_path="/tmp/r.txt", cover_letter_path=None,
                    state="tailored")
    seed_job(conn, **tailored)
    seed_job(conn, **{**tailored, "cover_letter_path": "", "state": "cover_failed"})
    seed_job(conn, **{**tailored, "state": "applied"})
    seed_job(conn, **tailored, cover_attempts=5)
    seed_job(conn, **{**tailored, "cover_letter_path": "/tmp/cl.txt"})
    seed_job(conn, **{**tailored, "fit_score": MIN_SCORE - 1})
    seed_job(conn, **tailored, discovered_at=old)


@pytest.mark.parametrize("stage", ["pending_score", "pending_tailor", "pending_cover"])
@pytest.mark.parametrize("max_age_days, expected", [(MAX_AGE_DAYS, 2), (0, 3)])
def test_count_matches_the_jobs_the_runner_selects(tmp_db, seed_job, stage, max_age_days, expected):
    conn = tmp_db()
    _seed_stage_boundaries(conn, seed_job)

    count = count_jobs_by_stage(conn, stage=stage, min_score=MIN_SCORE,
                                max_age_days=max_age_days)
    selected = get_jobs_by_stage(conn, stage=stage, min_score=MIN_SCORE,
                                 max_age_days=max_age_days, limit=0)

    assert count == expected
    assert count == len(selected)


def _apply_columns(conn, url):
    return tuple(conn.execute(
        "SELECT apply_status, apply_error, apply_category FROM jobs WHERE url = ?", (url,)
    ).fetchone())


def test_reset_keeps_job_the_employer_reported_as_already_applied(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, apply_status="failed", apply_error="already_applied",
                   apply_category="archived_expired")["url"]

    reset = reset_by_category("archived_expired", conn)

    assert reset == 0
    assert _apply_columns(conn, url) == ("failed", "already_applied", "archived_expired")


def test_reset_requeues_expired_job_without_prior_application(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, apply_status="failed", apply_error="expired",
                   apply_category="archived_expired")["url"]
    seed_job(conn, apply_status="failed", apply_error="already_applied",
             apply_category="archived_expired")

    reset = reset_by_category("archived_expired", conn)

    assert reset == 1
    assert _apply_columns(conn, url) == (None, None, None)
