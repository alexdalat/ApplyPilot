"""Stage selection, counting, write retry and category reset in the database layer."""

from datetime import datetime, timedelta, timezone

from applypilot.database import get_jobs_by_stage

MAX_AGE_DAYS = 14


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _urls(jobs: list[dict]) -> set[str]:
    return {j["url"] for j in jobs}


def test_age_filter_excludes_old_never_scraped_job_from_pending_detail(tmp_db, seed_job):
    conn = tmp_db()
    old = seed_job(conn, detail_scraped_at=None, full_description=None,
                   discovered_at=_iso(MAX_AGE_DAYS + 16))["url"]
    fresh = seed_job(conn, detail_scraped_at=None, full_description=None,
                     discovered_at=_iso(1))["url"]

    jobs = get_jobs_by_stage(conn, stage="pending_detail",
                             max_age_days=MAX_AGE_DAYS, limit=0)

    assert _urls(jobs) == {fresh}
    assert old not in _urls(jobs)


def test_disabled_age_filter_includes_old_never_scraped_job_in_pending_detail(tmp_db, seed_job):
    conn = tmp_db()
    old = seed_job(conn, detail_scraped_at=None, full_description=None,
                   discovered_at=_iso(MAX_AGE_DAYS + 16))["url"]

    jobs = get_jobs_by_stage(conn, stage="pending_detail", max_age_days=0, limit=0)

    assert _urls(jobs) == {old}
