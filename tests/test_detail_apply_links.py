"""Apply-URL extraction and per-site batch behaviour over real captured pages.

Users: the apply agent, which goes wherever ``application_url`` points and
submits the owner's data there, and the enrichment run, whose attempts per job
are limited.
"""

import json
import re

import pytest

from applypilot.enrichment import detail
from test_detail_site_extraction import (
    BUILTIN_URL,
    HTTP_OK,
    STARTUP_JOBS_URL,
    WWR_JOB_URL,
    _html,
    browser,  # noqa: F401  (fixture)
    llm_finds_nothing,  # noqa: F401  (autouse fixture)
    scrape,  # noqa: F401  (fixture)
)

WWR_LOCKED_CLASSES = 'class="apply-btn apply-btn--locked"'
WWR_EMPLOYER_PAGE = "https://www.oddball.io/careers/integration-engineer"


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
