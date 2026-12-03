"""insert_normalized_jobs stores the canonical apply URL for embedded-ATS pages."""

from applypilot.discovery.ats_common import insert_normalized_jobs

EMBEDDED_URL = "https://stripe.com/jobs/search?gh_jid=7123456"
CANONICAL_URL = "https://job-boards.greenhouse.io/stripe/jobs/7123456"


def _insert(conn, url: str, application_url: str) -> None:
    insert_normalized_jobs(conn, [{
        "url": url,
        "application_url": application_url,
        "title": "Software Engineer",
        "location": "Seattle, WA",
        "full_description": "Build payments infrastructure. " * 20,
        "employer_name": "Stripe",
    }], "Greenhouse", "greenhouse_api")


def test_embedded_greenhouse_page_is_stored_with_the_canonical_apply_url(tmp_db):
    conn = tmp_db()

    _insert(conn, EMBEDDED_URL, EMBEDDED_URL)

    row = conn.execute("SELECT url, application_url FROM jobs").fetchone()
    assert row["application_url"] == CANONICAL_URL


def test_embedded_greenhouse_page_keeps_its_original_url_as_the_dedupe_key(tmp_db):
    conn = tmp_db()

    _insert(conn, EMBEDDED_URL, EMBEDDED_URL)
    _insert(conn, EMBEDDED_URL, EMBEDDED_URL)

    rows = conn.execute("SELECT url FROM jobs").fetchall()
    assert [r["url"] for r in rows] == [EMBEDDED_URL]


def test_apply_url_without_an_embedded_ats_is_stored_unchanged(tmp_db):
    conn = tmp_db()
    lever_url = "https://jobs.lever.co/acme/1f2e3d4c-aaaa-bbbb-cccc-1234567890ab"

    _insert(conn, lever_url, lever_url)

    row = conn.execute("SELECT application_url FROM jobs").fetchone()
    assert row["application_url"] == lever_url
