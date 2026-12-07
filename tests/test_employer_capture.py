"""Discovery and enrichment store the employer a listing names, and never replace one already stored."""

import json
from pathlib import Path

import pandas as pd
import pytest
from bs4 import BeautifulSoup

from applypilot.discovery.jobspy import store_jobspy_results
from applypilot.enrichment import detail

DETAIL_FIXTURES = Path(__file__).parent / "fixtures" / "detail"
LISTING_URL = "https://www.linkedin.com/jobs/view/4300000001"


def _listing(company: str | None) -> pd.DataFrame:
    """One row as JobSpy 1.1.82 returns it from a LinkedIn search."""
    return pd.DataFrame([{
        "job_url": LISTING_URL,
        "title": "Software Engineer, New Grad",
        "company": company,
        "location": "Seattle, WA, US",
        "min_amount": None,
        "max_amount": None,
        "interval": None,
        "currency": None,
        "description": None,
        "site": "linkedin",
        "is_remote": False,
        "job_url_direct": None,
        "date_posted": None,
    }], dtype=object)


def _company(conn, url: str) -> str | None:
    return conn.execute("SELECT company FROM jobs WHERE url = ?", (url,)).fetchone()["company"]


def test_jobspy_stores_the_employer_of_a_new_listing(tmp_db):
    conn = tmp_db()

    store_jobspy_results(conn, _listing("Eccalon"), "q")

    assert _company(conn, LISTING_URL) == "Eccalon"


def test_jobspy_names_a_stored_listing_with_no_employer_when_found_again(tmp_db):
    conn = tmp_db()
    store_jobspy_results(conn, _listing(None), "q")

    new, existing = store_jobspy_results(conn, _listing("Eccalon"), "q")

    assert (new, existing) == (0, 1)
    assert _company(conn, LISTING_URL) == "Eccalon"


def test_jobspy_never_replaces_a_stored_employer(tmp_db):
    conn = tmp_db()
    store_jobspy_results(conn, _listing("Eccalon, LLC"), "q")

    store_jobspy_results(conn, _listing("Eccalon Staffing"), "q")

    assert _company(conn, LISTING_URL) == "Eccalon, LLC"


def _intel(fixture: str) -> dict:
    """JSON-LD of a stored page, parsed the way collect_detail_intelligence parses it."""
    soup = BeautifulSoup((DETAIL_FIXTURES / fixture).read_text(), "html.parser")
    scripts = soup.find_all("script", type="application/ld+json")
    return {"json_ld": [json.loads(script.get_text(), strict=False) for script in scripts]}


@pytest.mark.parametrize(("fixture", "employer"), [
    ("weworkremotely_job.html", "Oddball"),
    ("startup_jobs_job.html", "Seekr"),
    ("builtin_job.html", "M3"),
])
def test_json_ld_names_the_hiring_organization(fixture, employer):
    assert detail.json_ld_employer(_intel(fixture)) == employer


def test_a_page_with_no_job_posting_names_no_employer():
    assert detail.json_ld_employer(_intel("weworkremotely_home.html")) is None


def test_a_job_board_named_as_the_hiring_organization_is_not_an_employer():
    intel = {"json_ld": [{"@type": "JobPosting", "hiringOrganization": {"name": "LinkedIn"}}]}

    assert detail.json_ld_employer(intel) is None


def _enrich(conn, url: str, company: str | None) -> None:
    detail._mark_enrich_result(conn, url, status="ok", full_description="A full description.",
                               application_url=None, error=None, tier=1, retry_count=0, company=company)
    conn.commit()


def test_enrichment_stores_the_page_employer_on_a_row_with_none(tmp_db, seed_job):
    conn = tmp_db()
    row = seed_job(conn, company=None, state="discovered")

    _enrich(conn, row["url"], "Oddball")

    assert _company(conn, row["url"]) == "Oddball"


def test_enrichment_keeps_the_employer_discovery_stored(tmp_db, seed_job):
    conn = tmp_db()
    row = seed_job(conn, company="Oddball Inc", state="discovered")

    _enrich(conn, row["url"], "Oddball")

    assert _company(conn, row["url"]) == "Oddball Inc"


@pytest.mark.parametrize("blank", ["   ", float("nan"), "nan"])
def test_jobspy_stores_no_employer_for_a_blank_company(tmp_db, blank):
    conn = tmp_db()

    store_jobspy_results(conn, _listing(blank), "q")

    assert _company(conn, LISTING_URL) is None


def test_jobspy_names_a_listing_found_again_after_a_blank_company(tmp_db):
    conn = tmp_db()
    store_jobspy_results(conn, _listing("  "), "q")

    store_jobspy_results(conn, _listing("Eccalon"), "q")

    assert _company(conn, LISTING_URL) == "Eccalon"
