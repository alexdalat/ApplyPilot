"""Smart-extract stores resolved absolute job URLs and drops values that are not links."""

from applypilot.discovery.smartextract import _store_jobs_filtered, execute_api_response

# Site names and base URLs come from the packaged config/sites.yaml.
WWR_SITE = "WeWorkRemotely"
POWERTOFLY_SITE = "PowerToFly"
SITE_WITHOUT_BASE_URL = "RemoteOK"


def _store(conn, jobs, site, strategy):
    return _store_jobs_filtered(conn, jobs, site, strategy, accept_locs=[], reject_locs=[])


def _job_urls(conn):
    return [r["url"] for r in conn.execute("SELECT url FROM jobs ORDER BY url")]


def _transition_urls(conn):
    return [r["job_url"] for r in conn.execute(
        "SELECT job_url FROM job_state_transitions ORDER BY job_url")]


def _api_intel(items):
    return {"api_responses": [{"url": "https://powertofly.com/api/v1/jobs?page=1",
                               "_raw_data": {"results": items}}]}


API_PLAN = {"extraction": {"url_pattern": "/api/v1/jobs", "items_path": "results",
                           "title": "title", "url": "link", "location": "location"}}


def test_relative_card_href_is_stored_as_an_absolute_url(tmp_db):
    conn = tmp_db()

    _store(conn, [{"url": "/remote-jobs/acme-backend-engineer", "title": "Backend Engineer"}],
           WWR_SITE, "css_selectors")

    assert _job_urls(conn) == ["https://weworkremotely.com/remote-jobs/acme-backend-engineer"]


def test_discovery_transition_is_recorded_under_the_stored_absolute_url(tmp_db):
    conn = tmp_db()

    _store(conn, [{"url": "/remote-jobs/acme-backend-engineer", "title": "Backend Engineer"}],
           WWR_SITE, "css_selectors")

    assert _transition_urls(conn) == ["https://weworkremotely.com/remote-jobs/acme-backend-engineer"]


def test_rerun_with_the_same_relative_href_does_not_insert_it_again(tmp_db):
    conn = tmp_db()
    jobs = [{"url": "/remote-jobs/acme-backend-engineer", "title": "Backend Engineer"}]

    _store(conn, jobs, WWR_SITE, "css_selectors")
    new, existing = _store(conn, jobs, WWR_SITE, "css_selectors")

    assert (new, existing) == (0, 1)


def test_relative_href_on_a_site_without_a_base_url_is_not_stored(tmp_db):
    conn = tmp_db()

    new, _ = _store(conn, [{"url": "/remote-jobs/123", "title": "Backend Engineer"}],
                    SITE_WITHOUT_BASE_URL, "css_selectors")

    assert new == 0
    assert _job_urls(conn) == []


def test_api_response_bare_numeric_id_is_not_stored(tmp_db):
    conn = tmp_db()
    jobs = execute_api_response(_api_intel([{"title": "Backend Engineer", "link": 2581302}]), API_PLAN)

    _store(conn, jobs, POWERTOFLY_SITE, "api_response")

    assert _job_urls(conn) == []


def test_api_response_slug_is_not_stored(tmp_db):
    conn = tmp_db()
    jobs = execute_api_response(
        _api_intel([{"title": "QA Engineer", "link": "senior-qa-engineer-lemonio"}]), API_PLAN)

    _store(conn, jobs, POWERTOFLY_SITE, "api_response")

    assert _job_urls(conn) == []


def test_api_response_root_relative_path_is_stored_as_an_absolute_url(tmp_db):
    conn = tmp_db()
    jobs = execute_api_response(
        _api_intel([{"title": "Backend Engineer", "link": "/jobs/detail/2581302"}]), API_PLAN)

    _store(conn, jobs, POWERTOFLY_SITE, "api_response")

    assert _job_urls(conn) == ["https://powertofly.com/jobs/detail/2581302"]
