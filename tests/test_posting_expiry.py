"""Postings announced more than the retention period ago are never enriched, scored, tailored, covered or applied to."""

from datetime import UTC, datetime, timedelta

import pytest

from applypilot import config
from applypilot.apply.launcher import acquire_job
from applypilot.database import get_jobs_by_stage
from applypilot.enrichment.detail import pending_detail_jobs


pytestmark = pytest.mark.usefixtures("posting_retention")


def _ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def expired_posting(**overrides) -> dict:
    """Found today, so the discovery-age filter passes; posted 40 days ago, so the posting has expired."""
    return {"discovered_at": _ago(0), "posted_at": _ago(40)[:10], **overrides}


STAGE_SEEDS = {
    "pending_score": {"state": "enriched", "fit_score": None, "tailored_resume_path": None, "cover_letter_path": None},
    "pending_tailor": {"state": "scored", "tailored_resume_path": None, "cover_letter_path": None},
    "pending_cover": {"state": "tailored", "cover_letter_path": None},
}


@pytest.mark.parametrize("stage", sorted(STAGE_SEEDS))
def test_each_stage_skips_an_expired_job_and_takes_a_fresh_one(tmp_db, seed_job, stage):
    db = tmp_db()
    seed_job(db, title="Expired", **expired_posting(**STAGE_SEEDS[stage]))
    seed_job(db, title="Fresh", **STAGE_SEEDS[stage])

    assert [job["title"] for job in get_jobs_by_stage(db, stage)] == ["Fresh"]


def test_enrichment_skips_an_expired_job_and_takes_a_fresh_one(tmp_db, seed_job):
    db = tmp_db()
    seed_job(db, title="Expired", full_description=None, **expired_posting())
    seed_job(db, title="Fresh", full_description=None)

    assert [job["title"] for job in pending_detail_jobs(db)] == ["Fresh"]


@pytest.fixture
def apply_env(monkeypatch):
    monkeypatch.setattr(config, "get_company_limit", lambda key: (-1, 30))


def test_the_apply_queue_skips_an_expired_job_and_takes_a_fresh_one(tmp_db, seed_job, apply_env):
    db = tmp_db()
    seed_job(db, title="Expired", fit_score=10, **expired_posting())
    seed_job(db, title="Fresh", fit_score=9, company="other",
             application_url="https://boards.greenhouse.io/other/jobs/2")

    assert acquire_job()["title"] == "Fresh"


def test_an_explicit_apply_url_still_takes_an_expired_job(tmp_db, seed_job, apply_env):
    db = tmp_db()
    url = seed_job(db, title="Expired", **expired_posting())["url"]

    assert acquire_job(target_url=url)["url"] == url


def test_retention_zero_lets_every_stage_take_an_old_posting(tmp_db, seed_job, monkeypatch):
    monkeypatch.setitem(config.DEFAULTS, "posting_retention_days", 0)
    db = tmp_db()
    seed_job(db, title="Scorable", **expired_posting(**STAGE_SEEDS["pending_score"]))

    assert [job["title"] for job in get_jobs_by_stage(db, "pending_score")] == ["Scorable"]


