"""Enrichment failures that must stay retriable instead of failing jobs for good."""

import json

import pytest

from applypilot.enrichment import detail

JOB_URL = "https://example.com/job/1"
APPLY_URL = "https://example.com/apply/1"
MAIN_TEXT_LEN = 300


class _Response:
    status = 200


class _Element:
    def __init__(self, href=None, text=""):
        self._href = href
        self._text = text

    def evaluate(self, js):
        return self._href if "href" in js else "a"

    def inner_text(self):
        return self._text

    def inner_html(self):
        return "<p>" + "x" * MAIN_TEXT_LEN + "</p>"


class _PageWithoutDescriptionMarkup:
    """A rendered page with an Apply link but no JSON-LD or known description block."""

    url = JOB_URL

    def goto(self, url, timeout=0):
        return _Response()

    def wait_for_load_state(self, *args, **kwargs):
        pass

    def title(self):
        return "Job"

    def evaluate(self, js):
        return []

    def query_selector_all(self, selector):
        return [_Element(APPLY_URL, "Apply now")] if selector == "a" else []

    def query_selector(self, selector):
        if selector == "main":
            return _Element(text="y" * MAIN_TEXT_LEN)
        return None


class _ExhaustedClient:
    def ask(self, *args, **kwargs):
        raise RuntimeError("all providers exhausted (429)")


class _ClientReturning:
    def __init__(self, payload: dict):
        self._reply = json.dumps(payload)

    def ask(self, *args, **kwargs):
        return self._reply


@pytest.fixture
def llm_down(monkeypatch):
    monkeypatch.setattr(detail, "get_client", lambda *a, **k: _ExhaustedClient())


def _scrape_and_store(conn) -> dict:
    result = detail.scrape_detail_page(_PageWithoutDescriptionMarkup(), JOB_URL)
    detail._mark_enrich_result(
        conn, JOB_URL,
        status=result["status"],
        full_description=result["full_description"],
        application_url=result["application_url"],
        error=result["error"],
        tier=result["tier_used"],
        retry_count=0,
    )
    conn.commit()
    return dict(conn.execute(
        "SELECT state, full_description, detail_error, detail_error_category, "
        "enrich_next_retry_at FROM jobs WHERE url = ?", (JOB_URL,),
    ).fetchone())


def test_llm_outage_is_reported_as_an_llm_error(llm_down):
    result = detail.scrape_detail_page(_PageWithoutDescriptionMarkup(), JOB_URL)

    assert result["status"] == "error"
    assert result["error"].startswith("LLM error")
    assert "all providers exhausted" in result["error"]


def test_llm_outage_leaves_the_job_queued_for_a_retry(tmp_db, seed_job, llm_down):
    conn = tmp_db()
    seed_job(conn, url_suffix="1", state="discovered", full_description=None)

    row = _scrape_and_store(conn)

    assert row["detail_error_category"] == "retriable"
    assert row["enrich_next_retry_at"] is not None
    assert row["state"] == "discovered"
    assert row["full_description"] is None


def test_page_with_apply_link_but_no_description_is_not_enriched(tmp_db, seed_job, monkeypatch):
    monkeypatch.setattr(detail, "get_client", lambda *a, **k: _ClientReturning(
        {"full_description": None, "application_url": APPLY_URL}))
    conn = tmp_db()
    seed_job(conn, url_suffix="1", state="discovered", full_description=None)

    row = _scrape_and_store(conn)

    assert row["state"] != "enriched"
    assert row["detail_error"] == "no data extracted"


def test_retriable_job_is_due_once_its_retry_time_has_passed_on_the_same_day(tmp_db, seed_job):
    from datetime import datetime, timedelta, timezone

    conn = tmp_db()
    seed_job(conn, url_suffix="1", full_description=None)
    # Same ISO format _classify_detail_error writes, one minute in the past.
    retry_due_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    conn.execute(
        "UPDATE jobs SET detail_scraped_at = ?, detail_error_category = 'retriable', "
        "enrich_next_retry_at = ? WHERE url = ?",
        (retry_due_at.isoformat(), retry_due_at.isoformat(), JOB_URL),
    )
    conn.commit()

    assert detail.count_pending_detail(conn) == 1


BROWSER_GONE_ERRORS = (
    "Page.goto: Target page, context or browser has been closed",
    "Page.goto: Connection closed while reading from the driver",
)


@pytest.mark.parametrize("error", BROWSER_GONE_ERRORS)
def test_dead_browser_error_is_retriable(error):
    category, next_retry_at = detail._classify_detail_error(error, 0)

    assert category == "retriable"
    assert next_retry_at is not None


class _DeadPage:
    url = "about:blank"

    def goto(self, url, timeout=0):
        raise RuntimeError(BROWSER_GONE_ERRORS[0])


class _DeadBrowser:
    def new_context(self, **kwargs):
        return self

    def add_init_script(self, script):
        pass

    def new_page(self):
        return _DeadPage()

    def close(self):
        raise RuntimeError(BROWSER_GONE_ERRORS[0])


class _Playwright:
    class chromium:
        @staticmethod
        def launch(**kwargs):
            return _DeadBrowser()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_dead_browser_stops_the_site_batch_and_leaves_the_rest_pending(tmp_db, seed_job, monkeypatch):
    monkeypatch.setattr(detail, "sync_playwright", _Playwright)
    conn = tmp_db()
    jobs = [seed_job(conn, full_description=None) for _ in range(3)]

    detail.scrape_site_batch(conn, "linkedin", [(j["url"], j["title"]) for j in jobs], delay=0)

    rows = {r["url"]: dict(r) for r in conn.execute(
        "SELECT url, detail_scraped_at, detail_error_category, state FROM jobs")}
    first, *rest = (rows[j["url"]] for j in jobs)
    assert first["detail_error_category"] == "retriable"
    assert first["state"] != "enrich_failed"
    assert all(r["detail_scraped_at"] is None and r["detail_error_category"] is None for r in rest)
