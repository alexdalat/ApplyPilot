"""apply.queue.preview: what an unattended apply run would take, checked against the real acquire_job."""

import pytest

from applypilot import config
from applypilot.apply import queue
from applypilot.apply.launcher import acquire_job, mark_result
from applypilot.apply.orchestrator import requeue_parked_jobs

ACME_CAP = 2
APPLIED = "applied"


@pytest.fixture
def conn(tmp_db, monkeypatch):
    monkeypatch.setattr(config, "_company_limits_cache", {"overrides": {"acme": {"max_in_flight": ACME_CAP}}})
    return tmp_db()


@pytest.fixture
def queue_rows(conn, seed_job):
    """Ready jobs at acme (one past its cap), hooli and initech (a manual ATS), a duplicate, and one parked job."""
    for n, fit in enumerate((10, 9, 8), start=1):
        seed_job(conn, url_suffix=f"acme-{n}", company="acme", fit_score=fit,
                 application_url=f"https://job-boards.greenhouse.io/acme/jobs/{n}")
    seed_job(conn, url_suffix="hooli-1", company="hooli", fit_score=9,
             application_url="https://jobs.lever.co/hooli/1")
    seed_job(conn, url_suffix="initech-1", company="initech", fit_score=10,
             application_url="https://initech.wd5.myworkdayjobs.com/en-US/careers/job/1")
    shared = "https://job-boards.greenhouse.io/globex/jobs/1"
    seed_job(conn, url_suffix="globex-sent", company="globex", apply_status=APPLIED, application_url=shared)
    seed_job(conn, url_suffix="globex-repost", company="globex", fit_score=10, application_url=shared)
    seed_job(conn, url_suffix="parked", company="umbrella", apply_status="needs_human",
             needs_human_reason="login_required", application_url="https://jobs.lever.co/umbrella/1")
    return conn


def _acquire_until_empty() -> list[str]:
    """URLs successive acquire_job calls take, each applied before the next; a manual-ATS park returns None once."""
    taken: list[str] = []
    empty_in_a_row = 0
    while empty_in_a_row < 2:
        job = acquire_job(max_age_days=0)
        if job is None:
            empty_in_a_row += 1
            continue
        empty_in_a_row = 0
        mark_result(job["url"], APPLIED)
        taken.append(job["url"])
    return taken


def test_preview_takes_the_jobs_acquire_job_takes_in_the_same_order(queue_rows):
    preview = queue.preview(queue_rows, max_age_days=0)

    assert preview.urls == _acquire_until_empty()


def test_preview_counts_ready_over_cap_manual_and_parked_jobs(queue_rows):
    preview = queue.preview(queue_rows, max_age_days=0)

    assert (preview.ready, preview.over_cap, preview.manual, preview.parked) == (3, 1, 1, 1)


def test_parked_count_is_what_an_unattended_start_requeues(queue_rows):
    parked = queue.preview(queue_rows, max_age_days=0).parked

    assert requeue_parked_jobs(queue_rows, no_hitl=True) == parked
