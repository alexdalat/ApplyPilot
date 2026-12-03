"""Attributing Gmail search results to applied jobs."""

from datetime import datetime, timedelta, timezone

import pytest

from applypilot.database import get_applied_jobs
from applypilot.tracking.gmail_client import _normalize_email, _parse_search_results
from applypilot.tracking.matcher import match_email_to_job

NORTHWIND_URL = "https://job-boards.greenhouse.io/northwind/jobs/1"
ATS_SENDER = "Recruiting <no-reply@us.greenhouse-mail.io>"


def _searched(subject: str, sender: str = ATS_SENDER) -> dict:
    """One email as search_application_emails yields it (MCP search_emails text format)."""
    text = (
        f"ID: 19c9c2fc461f421f\nSubject: {subject}\nFrom: {sender}\n"
        "Date: Thu, 26 Feb 2026 23:01:41 +0000 (UTC)\n"
    )
    return _normalize_email(_parse_search_results(text)[0])


@pytest.fixture
def applied_northwind(tmp_db, seed_job):
    conn = tmp_db()
    applied_at = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    seed_job(
        conn,
        url_suffix="northwind",
        url=NORTHWIND_URL,
        title="Software Engineer, New Grad",
        company="northwind",
        application_url=NORTHWIND_URL,
        site="greenhouse",
        apply_status="applied",
        applied_at=applied_at,
    )
    return get_applied_jobs(conn)


def test_title_words_and_ats_sender_alone_do_not_match(applied_northwind):
    email = _searched("Update on your Software Engineer application")
    assert match_email_to_job(email, applied_northwind) is None


def test_company_sender_without_company_name_does_not_match(applied_northwind):
    email = _searched("Update on your Software Engineer application", sender="recruiting@barco.com")
    assert match_email_to_job(email, applied_northwind) is None


def test_company_named_in_subject_matches(applied_northwind):
    email = _searched("Update on your Software Engineer application at Northwind")
    assert match_email_to_job(email, applied_northwind)["job_url"] == NORTHWIND_URL


def test_sender_on_company_domain_matches(applied_northwind):
    email = _searched("Update on your application", sender="Northwind Talent <talent@northwind.com>")
    assert match_email_to_job(email, applied_northwind)["job_url"] == NORTHWIND_URL
