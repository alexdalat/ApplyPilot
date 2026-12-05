"""Apply-URL extraction and per-site batch behaviour over real captured pages.

Users: the apply agent, which goes wherever ``application_url`` points and
submits the owner's data there, and the enrichment run, whose attempts per job
are limited.
"""

from test_detail_site_extraction import (
    BUILTIN_URL,
    HTTP_OK,
    STARTUP_JOBS_URL,
    _html,
    browser,  # noqa: F401  (fixture)
    llm_finds_nothing,  # noqa: F401  (autouse fixture)
    scrape,  # noqa: F401  (fixture)
)


def test_startup_jobs_apply_url_is_never_a_similar_job_posting(scrape):  # noqa: F811
    result = scrape(STARTUP_JOBS_URL, {STARTUP_JOBS_URL: (HTTP_OK, _html("startup_jobs_job.html"), {})})

    assert result["full_description"]
    assert result["application_url"] is None
    assert result["status"] == "partial"


def test_builtin_apply_redirect_is_kept(scrape):  # noqa: F811
    result = scrape(BUILTIN_URL, {BUILTIN_URL: (HTTP_OK, _html("builtin_job.html"), {})})

    assert result["application_url"] == BUILTIN_URL + "?handler=ApplyRedirect"
