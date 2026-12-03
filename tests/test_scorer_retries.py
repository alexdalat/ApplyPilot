"""Scorer behaviors: the region pre-filter, failure retries and the score_failed give-up."""

import pytest

from applypilot.scoring.scorer import MAX_SCORE_RETRIES, _check_ineligible, _flush_score_batch

OUT_OF_REGION = "out-of-region location"


def _job(location: str) -> dict:
    return {"title": "Software Engineer", "location": location, "full_description": "US role."}


@pytest.mark.parametrize("location", [
    "Albuquerque, New Mexico",
    "Santa Fe, New Mexico, United States",
    "Remote - United States (New Mexico)",
])
def test_new_mexico_locations_are_not_out_of_region(location):
    assert _check_ineligible(_job(location)) is None


@pytest.mark.parametrize("location", ["Mexico City, Mexico", "Guadalajara, México"])
def test_mexico_locations_stay_out_of_region(location):
    assert _check_ineligible(_job(location)).startswith(OUT_OF_REGION)


# ── Failure retries ─────────────────────────────────────────────────

NOW = "2026-12-03T05:00:00+00:00"
LLM_ERROR = "LLM error: 429"


def _seed_enriched(tmp_db, seed_job, attempts: int):
    conn = tmp_db()
    url = seed_job(conn, title="Software Engineer", state="enriched", fit_score=None,
                   tailored_resume_path=None, cover_letter_path=None,
                   score_attempts=attempts)["url"]
    return conn, url


def _fail_once(conn, url):
    _flush_score_batch(conn, [{"url": url, "score": None, "error": LLM_ERROR}], NOW)
    conn.commit()
    return dict(conn.execute(
        "SELECT state, score_attempts, score_error, score_next_retry_at FROM jobs WHERE url = ?",
        (url,),
    ).fetchone())


def test_final_allowed_failure_marks_the_job_score_failed(tmp_db, seed_job):
    conn, url = _seed_enriched(tmp_db, seed_job, attempts=MAX_SCORE_RETRIES - 1)
    row = _fail_once(conn, url)
    assert row["state"] == "score_failed"
    assert row["score_attempts"] == MAX_SCORE_RETRIES
    assert row["score_next_retry_at"] is None
    assert row["score_error"] == LLM_ERROR


def test_failure_before_the_limit_schedules_a_retry_and_stays_enriched(tmp_db, seed_job):
    conn, url = _seed_enriched(tmp_db, seed_job, attempts=MAX_SCORE_RETRIES - 2)
    row = _fail_once(conn, url)
    assert row["state"] == "enriched"
    assert row["score_attempts"] == MAX_SCORE_RETRIES - 1
    assert row["score_next_retry_at"] is not None
