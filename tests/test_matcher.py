"""Attributing Gmail search results to applied jobs."""

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from applypilot.database import get_applied_jobs
from applypilot.tracking.gmail_client import _normalize_email, _parse_search_results
from applypilot.tracking.matcher import match_email_to_job

NORTHWIND_URL = "https://job-boards.greenhouse.io/northwind/jobs/1"
NORTHWIND_LEVER_URL = "https://jobs.lever.co/northwind/0f1e2d3c-4b5a-6978-8091-a2b3c4d5e6f7"
ATS_SENDER = "Recruiting <no-reply@us.greenhouse-mail.io>"


def _searched(subject: str, sender: str = ATS_SENDER) -> dict:
    """One email as search_application_emails yields it (MCP search_emails text format), sent now.

    A reply cannot predate the application it answers, so it is dated after every fixture's applied_at.
    """
    sent = format_datetime(datetime.now(timezone.utc) + timedelta(minutes=1))
    text = (
        f"ID: 19c9c2fc461f421f\nSubject: {subject}\nFrom: {sender}\n"
        f"Date: {sent}\n"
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


@pytest.fixture
def applied_northwind_on_lever(tmp_db, seed_job):
    conn = tmp_db()
    applied_at = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    seed_job(
        conn,
        url_suffix="northwind-lever",
        url=NORTHWIND_LEVER_URL,
        title="Software Engineer, New Grad",
        company="northwind",
        application_url=NORTHWIND_LEVER_URL,
        site="lever",
        apply_status="applied",
        applied_at=applied_at,
    )
    return get_applied_jobs(conn)


def test_shared_ats_sender_domain_alone_does_not_match(applied_northwind_on_lever):
    email = _searched("Update on your Software Engineer application", sender="Barco <no-reply@hire.lever.co>")
    assert match_email_to_job(email, applied_northwind_on_lever) is None


def test_company_named_in_subject_from_shared_ats_sender_matches(applied_northwind_on_lever):
    email = _searched("Thank you for applying to Northwind", sender="Northwind <no-reply@hire.lever.co>")
    assert match_email_to_job(email, applied_northwind_on_lever)["job_url"] == NORTHWIND_LEVER_URL


def test_a_pasted_job_marked_applied_matches_by_its_company(tmp_db, seed_job):
    from applypilot.pasted_job import mark_manual_applied

    conn = tmp_db()
    pasted = "pasted://0123456789abcdef"
    seed_job(conn, url=pasted, title="Software Engineer, New Grad", company="Northwind", site="pasted",
             application_url=None, fit_score=None, state="manual_only", apply_status="manual")
    mark_manual_applied(pasted)

    email = _searched("Thank you for applying to Northwind")
    assert match_email_to_job(email, get_applied_jobs(conn))["job_url"] == pasted
