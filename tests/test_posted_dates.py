"""Every scraper stores posted_at as an ISO date or an ISO datetime with offset, and old stored values are rewritten once."""

from datetime import date

import pandas as pd
import pytest

from applypilot import database
from applypilot.discovery import amazon, ats_common, hackernews, smartextract, workday
from applypilot.discovery.jobspy import store_jobspy_results
from applypilot.posted_dates import iso_posted_at


def _posted_at(conn, url: str) -> str | None:
    return conn.execute("SELECT posted_at FROM jobs WHERE url = ?", (url,)).fetchone()["posted_at"]


@pytest.mark.parametrize(("raw", "stored"), [
    ("May  7, 2026", "2026-05-07"),
    ("February 10, 2026", "2026-02-10"),
    ("", None),
])
def test_amazon_named_month_dates_land_as_iso_dates(tmp_db, raw, stored):
    conn = tmp_db()
    url = "https://www.amazon.jobs/en/jobs/3000001"

    amazon._insert_jobs(conn, [{"url": url, "title": "SDE I", "posted_date": raw}])

    assert _posted_at(conn, url) == stored


@pytest.mark.parametrize(("raw", "stored"), [
    ("2026-06-29T19:11:45-04:00", "2026-06-29T19:11:45-04:00"),
    ("2026-07-30T17:58:58.496+00:00", "2026-07-30T17:58:58.496000+00:00"),
])
def test_greenhouse_and_ashby_datetimes_keep_their_offset(tmp_db, raw, stored):
    conn = tmp_db()
    url = "https://job-boards.greenhouse.io/acme/jobs/1"

    ats_common.insert_normalized_jobs(conn, [{"url": url, "title": "SWE", "posted_at": raw}], "Acme", "greenhouse_api")

    assert _posted_at(conn, url) == stored


def test_workday_start_date_lands_as_an_iso_date(tmp_db):
    conn = tmp_db()
    url = "https://corp.wd1.myworkdayjobs.com/jobs/SWE-1"

    workday.store_results(conn, [{"title": "SWE", "apply_url": url, "posted_at": "2026-05-12",
                                  "employer_key": "corp", "employer_name": "Corp"}], {})

    assert _posted_at(conn, url) == "2026-05-12"


def test_hacker_news_comment_time_keeps_its_offset(tmp_db):
    conn = tmp_db()
    url = "https://example.com/hn-job"

    hackernews._store_hn_job(conn, {"url": url, "title": "SWE", "company": "Lago", "description": "x" * 300},
                             "Ask HN: Who is Hiring?", posted_at="2026-08-08T16:29:13+00:00")

    assert _posted_at(conn, url) == "2026-08-08T16:29:13+00:00"


def _jobspy_row(url: str, date_posted) -> pd.DataFrame:
    return pd.DataFrame([{
        "job_url": url, "title": "SWE", "company": "Acme", "location": "Remote", "min_amount": None,
        "max_amount": None, "interval": None, "currency": None, "description": None, "site": "indeed",
        "is_remote": False, "job_url_direct": None, "date_posted": date_posted,
    }], dtype=object)


@pytest.mark.parametrize(("raw", "stored"), [
    (date(2026, 8, 7), "2026-08-07"),
    (pd.Timestamp("2026-08-07 00:00:00"), "2026-08-07"),
    (None, None),
    (float("nan"), None),
])
def test_jobspy_posting_dates_land_as_iso_dates(tmp_db, raw, stored):
    conn = tmp_db()
    url = "https://www.indeed.com/viewjob?jk=1"

    store_jobspy_results(conn, _jobspy_row(url, raw), "q")

    assert _posted_at(conn, url) == stored


@pytest.mark.parametrize(("raw", "stored"), [
    ("2026-06-01", "2026-06-01"),
    ("2026-06-01T09:00:00Z", "2026-06-01T09:00:00+00:00"),
    ("2026-06-01T09:00:00", "2026-06-01"),
])
def test_smart_extract_json_ld_date_posted_lands_as_iso(raw, stored):
    intel = {"json_ld": [{"@type": "JobPosting", "title": "SWE", "url": "https://x.example/1", "datePosted": raw}]}
    plan = {"extraction": {"title": "title", "url": "url", "salary": None, "description": None, "location": None}}

    assert smartextract.execute_json_ld(intel, plan)[0]["posted_at"] == stored


def test_an_unreadable_posting_date_raises():
    with pytest.raises(ValueError, match="3 days ago"):
        iso_posted_at("3 days ago")


def test_normalization_rewrites_named_month_dates_and_leaves_iso_values_alone(tmp_db, seed_job):
    conn = tmp_db()
    old = seed_job(conn, posted_at="May  7, 2026")
    iso_date = seed_job(conn, posted_at="2026-08-07")
    iso_time = seed_job(conn, posted_at="2026-06-29T19:11:45-04:00")
    unposted = seed_job(conn, posted_at=None)

    rewritten, unreadable = database.normalize_posted_dates(conn)

    assert (rewritten, unreadable) == (1, [])
    assert [_posted_at(conn, row["url"]) for row in (old, iso_date, iso_time, unposted)] == [
        "2026-05-07", "2026-08-07", "2026-06-29T19:11:45-04:00", None,
    ]


def test_normalization_leaves_an_unreadable_value_as_stored_and_reports_it(tmp_db, seed_job):
    conn = tmp_db()
    row = seed_job(conn, posted_at="3 days ago")

    assert database.normalize_posted_dates(conn) == (0, ["3 days ago"])
    assert _posted_at(conn, row["url"]) == "3 days ago"


def test_opening_the_database_announces_an_old_amazon_job_on_its_posting_day(tmp_db, seed_job):
    conn = tmp_db()
    row = seed_job(conn, posted_at="May  7, 2026", discovered_at="2026-11-30T08:00:00+00:00")

    conn = database.init_db(database.DB_PATH)

    announced = conn.execute(f"SELECT {database._ANNOUNCED_DAY} FROM jobs WHERE url = ?", (row["url"],)).fetchone()[0]
    assert announced == "2026-05-07"


UNREADABLE = "Posted 3 days ago"


def _urls_and_dates(conn) -> dict[str, str | None]:
    return {r["url"]: r["posted_at"] for r in conn.execute("SELECT url, posted_at FROM jobs")}


def test_amazon_stores_a_job_with_an_unreadable_date_undated_and_keeps_the_batch(tmp_db, caplog):
    conn = tmp_db()
    bad, good = "https://www.amazon.jobs/en/jobs/1", "https://www.amazon.jobs/en/jobs/2"

    amazon._insert_jobs(conn, [{"url": bad, "title": "SDE", "posted_date": UNREADABLE},
                               {"url": good, "title": "SDE", "posted_date": "May  7, 2026"}])

    assert _urls_and_dates(conn) == {bad: None, good: "2026-05-07"}
    assert UNREADABLE in caplog.text


def test_ats_crawl_stores_a_job_with_an_unreadable_date_undated_and_keeps_the_batch(tmp_db, caplog):
    conn = tmp_db()
    bad, good = "https://job-boards.greenhouse.io/acme/jobs/1", "https://job-boards.greenhouse.io/acme/jobs/2"

    ats_common.insert_normalized_jobs(conn, [{"url": bad, "title": "SWE", "posted_at": UNREADABLE},
                                             {"url": good, "title": "SWE", "posted_at": "2026-08-07"}],
                                      "Acme", "greenhouse_api")

    assert _urls_and_dates(conn) == {bad: None, good: "2026-08-07"}
    assert UNREADABLE in caplog.text


def test_workday_stores_a_job_with_an_unreadable_date_undated_and_keeps_the_batch(tmp_db, caplog):
    conn = tmp_db()
    bad, good = "https://corp.wd1.myworkdayjobs.com/jobs/1", "https://corp.wd1.myworkdayjobs.com/jobs/2"

    workday.store_results(conn, [
        {"title": "SWE", "apply_url": bad, "posted_at": UNREADABLE, "employer_name": "Corp"},
        {"title": "SWE", "apply_url": good, "posted_at": "2026-05-12", "employer_name": "Corp"},
    ], {})

    assert _urls_and_dates(conn) == {bad: None, good: "2026-05-12"}
    assert UNREADABLE in caplog.text


def test_hacker_news_stores_a_job_with_an_unreadable_date_undated(tmp_db, caplog):
    conn = tmp_db()
    url = "https://example.com/hn-job"

    stored = hackernews._store_hn_job(conn, {"url": url, "title": "SWE", "company": "Lago", "description": "x" * 300},
                                      "Ask HN: Who is Hiring?", posted_at=UNREADABLE)

    assert stored
    assert _urls_and_dates(conn) == {url: None}
    assert UNREADABLE in caplog.text


@pytest.mark.parametrize("raw", [UNREADABLE, pd.NaT, 1715000000], ids=["text", "nat", "epoch-int"])
def test_jobspy_stores_a_job_with_an_unreadable_date_undated_and_keeps_the_batch(tmp_db, raw):
    conn = tmp_db()
    bad, good = "https://www.indeed.com/viewjob?jk=1", "https://www.indeed.com/viewjob?jk=2"
    df = pd.concat([_jobspy_row(bad, raw), _jobspy_row(good, date(2026, 8, 7))], ignore_index=True)

    store_jobspy_results(conn, df, "q")

    assert _urls_and_dates(conn) == {bad: None, good: "2026-08-07"}


def test_smart_extract_keeps_every_json_ld_job_when_one_date_is_unreadable(caplog):
    intel = {"json_ld": [
        {"@type": "JobPosting", "title": "A", "url": "https://x.example/1", "datePosted": UNREADABLE},
        {"@type": "JobPosting", "title": "B", "url": "https://x.example/2", "datePosted": "2026-06-01"},
    ]}
    plan = {"extraction": {"title": "title", "url": "url", "salary": None, "description": None, "location": None}}

    jobs = smartextract.execute_json_ld(intel, plan)

    assert [(j["title"], j["posted_at"]) for j in jobs] == [("A", None), ("B", "2026-06-01")]
    assert UNREADABLE in caplog.text


@pytest.mark.parametrize("raw", ["   ", "\n"])
def test_a_blank_posting_date_is_no_date(raw):
    assert iso_posted_at(raw) is None


@pytest.mark.parametrize("raw", [1715000000, 3.5, {"date": "2026-08-07"}])
def test_a_posting_date_of_an_unexpected_type_is_unreadable(raw):
    with pytest.raises(ValueError, match="unreadable posting date"):
        iso_posted_at(raw)
