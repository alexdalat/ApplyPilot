"""Apply-URL extraction and per-site batch behaviour over real captured pages.

Users: the apply agent, which goes wherever ``application_url`` points and
submits the owner's data there, and the enrichment run, whose attempts per job
are limited.
"""

import json
import re
from datetime import datetime, timezone

import pytest

from applypilot.enrichment import detail
from test_detail_site_extraction import (
    BUILTIN_URL,
    HTTP_FORBIDDEN,
    HTTP_OK,
    STARTUP_JOBS_CHALLENGED_URL,
    STARTUP_JOBS_URL,
    WWR_CHALLENGED_URL,
    WWR_JOB_URL,
    _html,
    browser,  # noqa: F401  (fixture)
    llm_finds_nothing,  # noqa: F401  (autouse fixture)
    scrape,  # noqa: F401  (fixture)
)

WWR_LOCKED_CLASSES = 'class="apply-btn apply-btn--locked"'
WWR_EMPLOYER_PAGE = "https://www.oddball.io/careers/integration-engineer"
STARTUP_JOBS_SECOND_CHALLENGED_URL = "https://startup.jobs/backend-engineer-acme-10930001"
HTTP_NOT_FOUND = 404
NO_DELAY = 0.0


def _wwr_posting() -> dict:
    page = _html("weworkremotely_job.html")
    for block in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', page, re.S):
        data = json.loads(block, strict=False)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    raise AssertionError("fixture has no JobPosting")


def test_startup_jobs_apply_url_is_never_a_similar_job_posting(scrape):  # noqa: F811
    result = scrape(STARTUP_JOBS_URL, {STARTUP_JOBS_URL: (HTTP_OK, _html("startup_jobs_job.html"), {})})

    assert result["full_description"]
    assert result["application_url"] is None
    assert result["status"] == "partial"


def test_weworkremotely_posting_with_only_locked_apply_buttons_has_no_apply_url(scrape):  # noqa: F811
    result = scrape(WWR_JOB_URL, {WWR_JOB_URL: (HTTP_OK, _html("weworkremotely_job.html"), {})})

    assert result["full_description"]
    assert result["application_url"] is None
    assert result["status"] == "partial"


@pytest.mark.parametrize("marker", [
    'class="apply-btn" disabled',
    'class="apply-btn" aria-disabled="true"',
])
def test_disabled_apply_control_is_not_an_apply_link(scrape, marker):  # noqa: F811
    page = _html("weworkremotely_job.html").replace(WWR_LOCKED_CLASSES, marker)
    assert marker in page

    result = scrape(WWR_JOB_URL, {WWR_JOB_URL: (HTTP_OK, page, {})})

    assert result["application_url"] is None


def test_builtin_apply_redirect_is_kept(scrape):  # noqa: F811
    result = scrape(BUILTIN_URL, {BUILTIN_URL: (HTTP_OK, _html("builtin_job.html"), {})})

    assert result["application_url"] == BUILTIN_URL + "?handler=ApplyRedirect"


def test_json_ld_bare_site_root_is_not_an_apply_url():
    result = detail.extract_from_json_ld({"json_ld": [_wwr_posting()]})

    assert result["full_description"]
    assert result["application_url"] is None


def test_json_ld_direct_apply_false_string_prefers_the_application_contact():
    contact = "https://jobs.example.com/oddball/apply/42"
    posting = {**_wwr_posting(), "directApply": "False", "url": WWR_EMPLOYER_PAGE,
               "applicationContact": {"@type": "ContactPoint", "url": contact}}

    result = detail.extract_from_json_ld({"json_ld": [posting]})

    assert result["application_url"] == contact


@pytest.mark.parametrize("flag", [True, "true", "TRUE"])
def test_json_ld_direct_apply_true_uses_the_posting_url(flag):
    posting = {**_wwr_posting(), "directApply": flag, "url": WWR_EMPLOYER_PAGE,
               "applicationContact": {"@type": "ContactPoint", "url": "https://jobs.example.com/apply/42"}}

    result = detail.extract_from_json_ld({"json_ld": [posting]})

    assert result["application_url"] == WWR_EMPLOYER_PAGE


@pytest.mark.parametrize("apply_url", [
    "https://stellaritgroup.oorwin.ai/#/careers/index.html/job/details/d5f3257ee885943f53a1e07cbabce49b89457a3a",
    "http://icr-team.com/?gnk=job&gni=8a78839e7239c8330172be730ca73913",
])
def test_json_ld_site_root_with_a_query_or_fragment_route_is_kept(apply_url):
    posting = {**_wwr_posting(), "directApply": True, "url": apply_url}

    result = detail.extract_from_json_ld({"json_ld": [posting]})

    assert result["application_url"] == apply_url


@pytest.fixture
def site_page(browser):  # noqa: F811
    """A real page whose requests are answered from ``pages`` (URL -> (status, body))."""
    contexts = []

    def _page(pages: dict):
        context = browser.new_context()
        contexts.append(context)

        def _serve(route):
            served = pages.get(route.request.url)
            if served is None:
                route.abort()
                return
            status, body = served
            route.fulfill(status=status, body=body, headers={"content-type": "text/html"})

        context.route("**/*", _serve)
        return context.new_page()

    yield _page
    for context in contexts:
        context.close()


def _row(conn, url: str) -> dict:
    return dict(conn.execute(
        "SELECT state, detail_error, detail_error_category, detail_scraped_at, "
        "COALESCE(enrich_attempts, 0) AS attempts FROM jobs WHERE url = ?", (url,),
    ).fetchone())


def _run_batch(conn, page, urls: list[str]) -> dict:
    stats = {"processed": 0, "ok": 0, "partial": 0, "error": 0, "tiers": {1: 0, 2: 0, 3: 0}}
    detail._scrape_jobs(
        conn, "Startup.jobs", page, [(u, "AI Engineer") for u in urls], stats,
        delay=NO_DELAY, now=datetime.now(timezone.utc).isoformat(),
    )
    return stats


def test_bot_challenge_leaves_the_rest_of_the_site_batch_untouched(site_page, tmp_db, seed_job):
    conn = tmp_db()
    urls = [STARTUP_JOBS_CHALLENGED_URL, STARTUP_JOBS_SECOND_CHALLENGED_URL]
    for url in urls:
        seed_job(conn, url=url, state="discovered", full_description=None, detail_scraped_at=None)
    challenge = _html("startup_jobs_cloudflare_challenge.html")
    page = site_page({url: (HTTP_FORBIDDEN, challenge) for url in urls})

    _run_batch(conn, page, urls)

    challenged, untouched = _row(conn, urls[0]), _row(conn, urls[1])
    assert challenged["detail_error"] == detail.BOT_CHALLENGE_ERROR
    assert challenged["detail_error_category"] == "retriable"
    assert untouched == {"state": "discovered", "detail_error": None, "detail_error_category": None,
                         "detail_scraped_at": None, "attempts": 0}


def test_job_after_a_non_challenge_error_is_still_scraped(site_page, tmp_db, seed_job):
    conn = tmp_db()
    gone, live = WWR_CHALLENGED_URL, WWR_JOB_URL
    for url in (gone, live):
        seed_job(conn, url=url, state="discovered", full_description=None, detail_scraped_at=None)
    page = site_page({gone: (HTTP_NOT_FOUND, "Not Found"), live: (HTTP_OK, _html("weworkremotely_job.html"))})

    _run_batch(conn, page, [gone, live])

    assert _row(conn, gone)["detail_error_category"] == "expired"
    assert _row(conn, live)["state"] == "enriched"


DISCOVERY_APPLY_URL = "https://jobs.example.com/acme/apply/42"
FOUND_APPLY_URL = "https://jobs.example.com/acme/apply/43"
DESCRIPTION = "Build integrations between a modern claims platform and legacy systems."


def _enrich(conn, job: dict, status: str, application_url: str | None) -> str | None:
    detail._mark_enrich_result(
        conn, job["url"], status=status, full_description=DESCRIPTION,
        application_url=application_url, error=None, tier=1, retry_count=0)
    conn.commit()
    return conn.execute(
        "SELECT application_url FROM jobs WHERE url = ?", (job["url"],)).fetchone()[0]


def test_enrichment_that_finds_no_apply_url_keeps_the_one_discovery_stored(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, state="discovered", full_description=None,
                   application_url=DISCOVERY_APPLY_URL)

    assert _enrich(conn, job, "partial", None) == DISCOVERY_APPLY_URL


def test_enrichment_that_finds_an_apply_url_replaces_the_one_discovery_stored(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, state="discovered", full_description=None,
                   application_url=DISCOVERY_APPLY_URL)

    assert _enrich(conn, job, "ok", FOUND_APPLY_URL) == FOUND_APPLY_URL
