"""Detail extraction over real builtin.com, startup.jobs and weworkremotely.com pages.

Fixtures are trimmed copies of pages fetched on 2026-12-04 through the
enrichment browser. The browser is real; every request is answered from the
fixtures or a loopback server, and the browser's proxy is a dead port, so
nothing reaches the network.
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from patchright.sync_api import sync_playwright

from applypilot.enrichment import detail

FIXTURES = Path(__file__).parent / "fixtures" / "detail"

WWR_JOB_URL = "https://weworkremotely.com/remote-jobs/oddball-integration-engineer"
WWR_REMOVED_PATH = "/remote-jobs/toptal-smartsheet-expert-for-integrated-project-planning"
WWR_CHALLENGED_URL = "https://weworkremotely.com/remote-jobs/sitecare-wordpress-developer-1"
STARTUP_JOBS_URL = "https://startup.jobs/ai-engineer-seekr-10928095"
STARTUP_JOBS_CHALLENGED_URL = "https://startup.jobs/ai-engineer-knowunity-gmbh-10930794"
BUILTIN_URL = "https://builtin.com/job/senior-agentic-software-engineer/12620034"

HTTP_OK = 200
HTTP_MOVED = 301
HTTP_FORBIDDEN = 403
HTTP_TOO_MANY = 429
LOOPBACK = "127.0.0.1"
DEAD_PROXY = f"http://{LOOPBACK}:9"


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
        b = p.chromium.launch(headless=True, proxy={"server": DEAD_PROXY, "bypass": LOOPBACK})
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


def _store(conn, url: str, result: dict) -> dict:
    detail._mark_enrich_result(
        conn, url,
        status=result["status"],
        full_description=result.get("full_description"),
        application_url=result.get("application_url"),
        error=result.get("error"),
        tier=result.get("tier_used"),
        retry_count=0,
    )
    conn.commit()
    return dict(conn.execute(
        "SELECT state, detail_error, detail_error_category, enrich_next_retry_at "
        "FROM jobs WHERE url = ?", (url,),
    ).fetchone())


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


def test_a_scraped_page_reports_the_employer_its_json_ld_names(scrape):
    result = scrape(WWR_JOB_URL, {WWR_JOB_URL: (HTTP_OK, _html("weworkremotely_job.html"), {})})

    assert result["company"] == "Oddball"


def test_startup_jobs_description_comes_from_json_ld(scrape):
    result = scrape(STARTUP_JOBS_URL, {STARTUP_JOBS_URL: (HTTP_OK, _html("startup_jobs_job.html"), {})})

    assert result["tier_used"] == 1
    assert "Seekr builds trusted AI for mission-critical decisions" in result["full_description"]


def test_builtin_job_that_failed_enrichment_yields_its_description(scrape):
    result = scrape(BUILTIN_URL, {BUILTIN_URL: (HTTP_OK, _html("builtin_job.html"), {})})

    assert result["tier_used"] == 1
    assert "hospitality-specific software solutions" in result["full_description"]


@pytest.mark.parametrize(("url", "fixture"), [
    (STARTUP_JOBS_CHALLENGED_URL, "startup_jobs_cloudflare_challenge.html"),
    (WWR_CHALLENGED_URL, "weworkremotely_cloudflare_challenge.html"),
])
def test_cloudflare_challenge_is_recorded_as_a_bot_challenge(scrape, url, fixture):
    result = scrape(url, {url: (HTTP_FORBIDDEN, _html(fixture), {})})

    assert result["status"] == "error"
    assert result["error"] == detail.BOT_CHALLENGE_ERROR


def test_cloudflare_challenge_leaves_the_job_queued_for_retry(scrape, tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, url=STARTUP_JOBS_CHALLENGED_URL, state="discovered")
    result = scrape(STARTUP_JOBS_CHALLENGED_URL, {
        STARTUP_JOBS_CHALLENGED_URL: (HTTP_FORBIDDEN, _html("startup_jobs_cloudflare_challenge.html"), {}),
    })

    row = _store(conn, STARTUP_JOBS_CHALLENGED_URL, result)

    assert row["state"] == "discovered"
    assert row["detail_error_category"] == "retriable"
    assert row["enrich_next_retry_at"] is not None


def test_rate_limited_response_leaves_the_job_queued_for_retry(scrape, tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, url=BUILTIN_URL, state="discovered")
    result = scrape(BUILTIN_URL, {BUILTIN_URL: (HTTP_TOO_MANY, "Too Many Requests", {})})

    row = _store(conn, BUILTIN_URL, result)

    assert row["detail_error"] == "HTTP 429"
    assert row["state"] == "discovered"
    assert row["detail_error_category"] == "retriable"


@pytest.fixture
def removed_posting_server():
    """Loopback copy of weworkremotely.com answering a removed posting with 301 to /.

    Route-fulfilled redirects are not followed by the browser, so this needs a real server.
    """
    home = _html("weworkremotely_home.html").encode()

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == WWR_REMOVED_PATH:
                self.send_response(HTTP_MOVED)
                self.send_header("Location", "/")
                self.end_headers()
                return
            self.send_response(HTTP_OK)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(home)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((LOOPBACK, 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://{LOOPBACK}:{server.server_port}"
    server.shutdown()


def test_posting_redirected_to_the_home_page_is_expired(browser, removed_posting_server, tmp_db, seed_job):
    url = removed_posting_server + WWR_REMOVED_PATH
    conn = tmp_db()
    seed_job(conn, url=url, state="discovered")
    context = browser.new_context()
    try:
        result = detail.scrape_detail_page(context.new_page(), url)
    finally:
        context.close()

    row = _store(conn, url, result)

    assert result["full_description"] is None
    assert row["state"] == "enrich_failed"
    assert row["detail_error_category"] == "expired"
