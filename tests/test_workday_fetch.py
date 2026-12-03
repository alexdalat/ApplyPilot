"""Workday search/detail fetching: rate-limit retries, error reporting, and
skipping detail fetches for postings already stored."""

import email.message
import urllib.error

import pytest

from applypilot.discovery import workday

EMPLOYER_KEY = "acme"
EMPLOYERS = {
    EMPLOYER_KEY: {
        "name": "Acme",
        "tenant": "acme",
        "site_id": "External",
        "base_url": "https://acme.wd1.myworkdayjobs.com",
    },
}
EMPLOYER = EMPLOYERS[EMPLOYER_KEY]
DESCRIPTION = "Build distributed systems for the Acme platform team. " * 10


def _http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://acme.example/jobs", code, "err", headers, None)


def _posting(path: str) -> dict:
    return {"title": "Software Engineer", "locationsText": "Seattle, WA",
            "postedOn": "Posted Today", "externalPath": path}


def _detail(path: str) -> dict:
    return {"jobPostingInfo": {
        "jobDescription": f"<p>{DESCRIPTION}</p>",
        "externalUrl": f"{EMPLOYER['base_url']}/{EMPLOYER['site_id']}{path}",
        "startDate": "2026-12-01",
    }}


@pytest.fixture
def sleeps(monkeypatch):
    waited: list[float] = []
    monkeypatch.setattr(workday.time, "sleep", waited.append)
    return waited


def _scripted(responses):
    """Return a fake HTTP call that raises/returns each scripted response in turn."""
    remaining = list(responses)

    def _call(*_args, **_kwargs):
        item = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        if isinstance(item, Exception):
            raise item
        return item
    return _call


def test_search_retries_a_429_and_returns_the_postings_once_it_clears(monkeypatch, sleeps):
    page = {"total": 1, "jobPostings": [_posting("/job/Seattle/SWE_R1")]}
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(429), page]))

    jobs = workday.search_employer(EMPLOYER_KEY, EMPLOYER, "software engineer", location_filter=False)

    assert [j["external_path"] for j in jobs] == ["/job/Seattle/SWE_R1"]


def test_search_retries_a_408_request_timeout(monkeypatch, sleeps):
    page = {"total": 1, "jobPostings": [_posting("/job/Seattle/SWE_R1")]}
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(408), page]))

    jobs = workday.search_employer(EMPLOYER_KEY, EMPLOYER, "software engineer", location_filter=False)

    assert len(jobs) == 1


def test_search_waits_the_retry_after_seconds_before_retrying(monkeypatch, sleeps):
    page = {"total": 1, "jobPostings": [_posting("/job/Seattle/SWE_R1")]}
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(429, retry_after="17"), page]))

    workday.search_employer(EMPLOYER_KEY, EMPLOYER, "software engineer", location_filter=False)

    assert sleeps == [17]


def test_employer_is_reported_as_errored_when_every_search_attempt_is_429(monkeypatch, sleeps, tmp_db):
    tmp_db()
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(429)]))

    result = workday._process_one(EMPLOYER_KEY, EMPLOYERS, "software engineer", False, [], [])

    assert "429" in result["error"]


def test_employer_is_reported_as_errored_on_a_permanent_4xx(monkeypatch, sleeps, tmp_db):
    tmp_db()
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(422)]))

    result = workday._process_one(EMPLOYER_KEY, EMPLOYERS, "software engineer", False, [], [])

    assert "422" in result["error"]


def test_pages_fetched_before_a_rate_limit_are_stored_and_the_employer_is_errored(
        monkeypatch, sleeps, tmp_db):
    conn = tmp_db()
    first_page = {"total": 40, "jobPostings": [_posting("/job/Seattle/SWE_R1")]}
    monkeypatch.setattr(workday, "workday_search", _scripted([first_page, _http_error(429)]))
    monkeypatch.setattr(workday, "workday_detail", lambda _emp, path: _detail(path))

    result = workday._process_one(EMPLOYER_KEY, EMPLOYERS, "software engineer", False, [], [])

    assert "error" in result
    stored = [r["url"] for r in conn.execute("SELECT url FROM jobs")]
    assert stored == ["https://acme.wd1.myworkdayjobs.com/External/job/Seattle/SWE_R1"]


def test_scrape_employers_counts_a_rate_limited_employer_as_an_error(monkeypatch, sleeps, tmp_db):
    tmp_db()
    monkeypatch.setattr(workday, "workday_search", _scripted([_http_error(429)]))

    result = workday.scrape_employers("software engineer", EMPLOYERS, location_filter=False)

    assert result["errors"] == 1


def test_detail_fetch_retries_a_429_and_keeps_the_description(monkeypatch, sleeps):
    path = "/job/Seattle/SWE_R1"
    monkeypatch.setattr(workday, "workday_detail", _scripted([_http_error(429), _detail(path)]))

    job = workday._fetch_one_detail(EMPLOYER, {"external_path": path})

    assert "detail_error" not in job
    assert job["full_description"].startswith("Build distributed systems")


def test_detail_is_fetched_only_for_postings_not_already_stored(monkeypatch, sleeps, tmp_db, seed_job):
    conn = tmp_db()
    known, fresh = "/job/Seattle/Known_R1", "/job/Seattle/Fresh_R2"
    seed_job(conn, url=f"{EMPLOYER['base_url']}/{EMPLOYER['site_id']}{known}")
    page = {"total": 2, "jobPostings": [_posting(known), _posting(fresh)]}
    monkeypatch.setattr(workday, "workday_search", _scripted([page]))
    fetched: list[str] = []

    def _fake_detail(_emp, path):
        fetched.append(path)
        return _detail(path)
    monkeypatch.setattr(workday, "workday_detail", _fake_detail)

    result = workday._process_one(EMPLOYER_KEY, EMPLOYERS, "software engineer", False, [], [])

    assert fetched == [fresh]
    assert (result["found"], result["new"], result["existing"]) == (2, 1, 1)
