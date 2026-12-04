"""Detail extraction over real builtin.com, startup.jobs and weworkremotely.com pages.

Fixtures are trimmed copies of pages fetched on 2026-12-04 through the
enrichment browser. The browser is real; every request is answered from the
fixtures and anything else is aborted, so the tests run offline.
"""

from pathlib import Path

import pytest
from patchright.sync_api import sync_playwright

from applypilot.enrichment import detail

FIXTURES = Path(__file__).parent / "fixtures" / "detail"

WWR_JOB_URL = "https://weworkremotely.com/remote-jobs/oddball-integration-engineer"
STARTUP_JOBS_URL = "https://startup.jobs/ai-engineer-seekr-10928095"
BUILTIN_URL = "https://builtin.com/job/senior-agentic-software-engineer/12620034"

HTTP_OK = 200


def _html(name: str) -> str:
    return (FIXTURES / name).read_text()


class _LlmFindingNothing:
    """What the LLM answers for a page that holds no job description."""

    def ask(self, *args, **kwargs):
        return '{"full_description": null, "application_url": null}'


@pytest.fixture(autouse=True)
def llm_finds_nothing(monkeypatch):
    monkeypatch.setattr(detail, "get_client", lambda *a, **k: _LlmFindingNothing())


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("patchright chromium is not installed")
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def scrape(browser):
    """Scrape ``url`` with the real cascade; ``pages`` maps URL -> (status, body, headers)."""
    contexts = []

    def _scrape(url: str, pages: dict) -> dict:
        context = browser.new_context()
        contexts.append(context)

        def _serve(route):
            served = pages.get(route.request.url)
            if served is None:
                route.abort()
                return
            status, body, headers = served
            route.fulfill(status=status, body=body, headers={"content-type": "text/html", **headers})

        context.route("**/*", _serve)
        return detail.scrape_detail_page(context.new_page(), url)

    yield _scrape
    for context in contexts:
        context.close()


def test_weworkremotely_description_comes_from_json_ld_with_raw_newlines(scrape):
    result = scrape(WWR_JOB_URL, {WWR_JOB_URL: (HTTP_OK, _html("weworkremotely_job.html"), {})})

    assert result["tier_used"] == 1
    desc = result["full_description"]
    assert "join our CMS team, building the connections between a modern claims platform" in desc
    assert "United States Wage Range: $100,000" in desc


def test_weworkremotely_description_has_no_html_markup_or_entities(scrape):
    result = scrape(WWR_JOB_URL, {WWR_JOB_URL: (HTTP_OK, _html("weworkremotely_job.html"), {})})

    desc = result["full_description"]
    assert "&lt;" not in desc
    assert "<p>" not in desc
    assert "- Build integrations and REST APIs between the new platform and legacy systems" in desc


def test_startup_jobs_description_comes_from_json_ld(scrape):
    result = scrape(STARTUP_JOBS_URL, {STARTUP_JOBS_URL: (HTTP_OK, _html("startup_jobs_job.html"), {})})

    assert result["tier_used"] == 1
    assert "Seekr builds trusted AI for mission-critical decisions" in result["full_description"]


def test_builtin_job_that_failed_enrichment_yields_its_description(scrape):
    result = scrape(BUILTIN_URL, {BUILTIN_URL: (HTTP_OK, _html("builtin_job.html"), {})})

    assert result["tier_used"] == 1
    assert "hospitality-specific software solutions" in result["full_description"]
