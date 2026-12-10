"""Applied jobs on the dashboard: the stage email tracking reached, the employer, and the email timeline (decision #93)."""

import json

import pytest

from applypilot.dashboard import cards
from applypilot.dashboard.detail import job_detail
from applypilot.database import store_tracking_email
from test_web_export_state import UNTAILORED, _card, conn  # noqa: F401  (fixture)

FORD = "https://www.indeed.com/viewjob?jk=90ab953eec6ad93f"
APPLIED = {"apply_status": "applied", "applied_at": "2026-11-25T04:30:54+00:00", **UNTAILORED}


def _email(conn, email_id, job_url, subject, received_at, classification, sender="RecruitingNoReply@ford.com"):  # noqa: F811
    store_tracking_email({
        "email_id": email_id, "job_url": job_url, "sender": sender, "subject": subject,
        "received_at": received_at, "classification": classification, "extracted_data": json.dumps({}),
    }, conn)


@pytest.mark.parametrize(("state", "stage", "label"), [
    ("interview", "track_interview", "Interview"),
    ("offer", "track_offer", "Offer"),
    ("rejected", "track_rejection", "Rejected"),
])
def test_applied_job_shows_the_stage_its_state_records(conn, seed_job, state, stage, label):  # noqa: F811
    seed_job(conn, title="Reached", state=state, tracking_status=None, **APPLIED)
    snapshot = cards.pipeline_snapshot()
    card = next(job for job in snapshot["jobs"] if job["title"] == "Reached")
    assert (card["stage"], card["tab"], snapshot["stages"][card["stage"]]["label"]) == (stage, "applied", label)


def test_interviewing_job_is_listed_under_the_employer_the_email_named(conn, seed_job):  # noqa: F811
    seed_job(conn, url=FORD, title="AI Engineer", company="Ford", site="indeed", strategy="jobspy",
             application_url="https://www.careers.ford.com/en/job/dearborn/ai-engineer/48560/103705329152",
             state="interview", tracking_status="interview", **APPLIED)
    card = _card("AI Engineer")
    assert (card["company"], card["stage"]) == ("Ford", "track_interview")


def test_applied_card_lists_its_emails_oldest_first(conn, seed_job):  # noqa: F811
    seed_job(conn, url=FORD, title="AI Engineer", state="interview", tracking_status="interview", **APPLIED)
    _email(conn, "b", FORD, "Sam, Schedule your interview", "2026-12-08T14:34:16+00:00", "interview",
           sender="pweave17@careers.ford.com")
    _email(conn, "a", FORD, "Your recent job application for AI Engineer - 74499", "2026-11-25T04:30:43+00:00",
           "confirmation")
    assert _card("AI Engineer")["emails"] == [
        {"at": "2026-11-25T04:30:43+00:00", "kind": "confirmation",
         "subject": "Your recent job application for AI Engineer - 74499"},
        {"at": "2026-12-08T14:34:16+00:00", "kind": "interview", "subject": "Sam, Schedule your interview"},
    ]


def test_job_with_no_emails_has_an_empty_timeline(conn, seed_job):  # noqa: F811
    seed_job(conn, title="Quiet", state="applied", **APPLIED)
    assert _card("Quiet")["emails"] == []


def test_job_page_lists_each_email_with_its_sender(conn, seed_job):  # noqa: F811
    seed_job(conn, url=FORD, title="AI Engineer", state="interview", tracking_status="interview", **APPLIED)
    _email(conn, "b", FORD, "Sam, Schedule your interview", "2026-12-08T14:34:16+00:00", "interview",
           sender="pweave17@careers.ford.com")
    assert job_detail(FORD)["emails"] == [
        {"at": "2026-12-08T14:34:16+00:00", "kind": "interview", "subject": "Sam, Schedule your interview",
         "sender": "pweave17@careers.ford.com"},
    ]
