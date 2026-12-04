"""Discovery stage status reflects scraper errors; init re-run keeps chosen files."""

from applypilot import pipeline


def _clean_workday(**kw):
    return {"found": 5, "new": 2, "existing": 3, "errors": 0, "queries": 1}


def _throttled_workday(**kw):
    return {"found": 5, "new": 2, "existing": 3, "errors": 3, "queries": 1}


def _throttled_greenhouse(**kw):
    return {"found": 1, "new": 1, "existing": 0, "employers": 4,
            "errors": ["stripe: HTTP 429", "carta: HTTP 404"]}


def test_workday_with_employer_errors_reports_partial_with_count(monkeypatch):
    from applypilot.discovery import workday
    monkeypatch.setattr(workday, "run_workday_discovery", _throttled_workday)

    stats = pipeline._run_discover(sources=["workday"])

    assert stats["workday"] == "partial: 3 errors"
    assert stats["status"] == "partial"


def test_ats_crawl_error_list_reports_partial_with_count(monkeypatch):
    from applypilot.discovery import greenhouse
    monkeypatch.setattr(greenhouse, "run_greenhouse_discovery", _throttled_greenhouse)

    stats = pipeline._run_discover(sources=["greenhouse"])

    assert stats["greenhouse"] == "partial: 2 errors"
    assert stats["status"] == "partial"


def test_scraper_without_errors_reports_ok(monkeypatch):
    from applypilot.discovery import workday
    monkeypatch.setattr(workday, "run_workday_discovery", _clean_workday)

    stats = pipeline._run_discover(sources=["workday"])

    assert stats["workday"] == "ok"
    assert stats["status"] == "ok"


def test_sequential_run_marks_discover_partial_without_failing_it(monkeypatch):
    from applypilot.discovery import workday
    monkeypatch.setattr(workday, "run_workday_discovery", _throttled_workday)

    result = pipeline._run_sequential(["discover"], min_score=8, sources=["workday"])

    assert [s["status"] for s in result["stages"]] == ["partial"]
    assert result["errors"] == {}


def test_jobspy_with_failed_searches_reports_partial_with_count(monkeypatch):
    from applypilot.discovery import jobspy
    monkeypatch.setattr(
        jobspy, "run_discovery",
        lambda **kw: {"new": 4, "existing": 9, "errors": 2, "db_total": 13, "queries": 6},
    )

    stats = pipeline._run_discover(sources=["jobspy"])

    assert stats["jobspy"] == "partial: 2 errors"
    assert stats["status"] == "partial"


def test_hackernews_thread_failure_reports_partial(monkeypatch):
    from applypilot.discovery import hackernews
    monkeypatch.setattr(
        hackernews, "run_hn_discovery",
        lambda **kw: {"new": 0, "skipped": 0, "errors": 1, "filtered": 0, "thread_title": None},
    )

    stats = pipeline._run_discover(sources=["hackernews"])

    assert stats["hackernews"] == "partial: 1 errors"
    assert stats["status"] == "partial"
