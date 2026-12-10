"""Re-matching stored emails under the role rules, and storing replies that fit several applications (decision #93)."""

import json

import pytest

from applypilot.database import create_stub_job, store_tracking_email, update_tracking_status
from applypilot.tracking import UNMATCHED_EMAIL_JOB_URL, rematch_stored_emails, run_tracking
from test_tracking_attribution import NOW, READ_REPLY, FakeLLM, _rfc, _search_reply, _verdict
from test_tracking_role_match import (
    DATA_ENGINEER,
    DATA_ENGINEER_REJECTION_BODY,
    DATA_ENGINEER_REJECTION_SUBJECT,
    FLIGHT_A,
    FLIGHT_B,
    FORD,
    GNC_STARLINK,
    SPACEX_SENDER,
    SPACEX_THANKS,
    _receipt,
    ford_application,  # noqa: F401  (fixture)
    spacex_applications,  # noqa: F401  (fixture)
)
from test_tracking_run import FakeGmailServer

FLIGHT_ROLE = "Software Engineer, Flight Software (Starship)"
EXPIRED_TOKEN_REPLY = "Error: invalid_grant"


def _store(conn, email_id, job_url, subject, received_at, classification, body="", sender=SPACEX_SENDER,
           sender_name=""):
    store_tracking_email({
        "email_id": email_id, "job_url": job_url, "sender": sender, "sender_name": sender_name,
        "subject": subject, "received_at": received_at, "body_text": body, "classification": classification,
        "extracted_data": json.dumps({}), "classified_at": received_at,
    }, conn)
    update_tracking_status(job_url, classification, conn)


@pytest.fixture
def spacex_pile(spacex_applications, tmp_db):  # noqa: F811
    """The live DB on 2026-12-09: every SpaceX reply stored on the Starlink GNC application."""
    conn = tmp_db()
    _store(conn, "a1", GNC_STARLINK, SPACEX_THANKS, "2026-11-25T18:34:12+00:00", "confirmation")
    _store(conn, "a2", GNC_STARLINK, DATA_ENGINEER_REJECTION_SUBJECT, "2026-12-03T18:39:05+00:00", "rejection",
           DATA_ENGINEER_REJECTION_BODY)
    _store(conn, "a3", GNC_STARLINK, SPACEX_THANKS, "2026-12-08T18:26:08+00:00", "confirmation",
           _receipt(FLIGHT_ROLE))
    _store(conn, "a4", GNC_STARLINK, SPACEX_THANKS, "2026-12-08T18:28:53+00:00", "confirmation",
           _receipt(FLIGHT_ROLE))
    return conn


def _placement(conn):
    return dict(conn.execute("SELECT email_id, job_url FROM tracking_emails ORDER BY email_id").fetchall())


def _status(conn, url):
    return tuple(conn.execute("SELECT state, tracking_status, company FROM jobs WHERE url = ?", (url,)).fetchone())


def test_rematch_moves_each_reply_to_the_application_for_its_role(spacex_pile):
    rematch_stored_emails(spacex_pile)
    assert _placement(spacex_pile) == {"a1": GNC_STARLINK, "a2": DATA_ENGINEER, "a3": FLIGHT_A, "a4": FLIGHT_B}


def test_rematch_lowers_the_status_of_a_job_whose_rejection_was_another_roles(spacex_pile):
    rematch_stored_emails(spacex_pile)
    assert _status(spacex_pile, GNC_STARLINK)[:2] == ("responded", "confirmation")


def test_rematch_gives_the_rejected_role_its_rejection_and_its_employer(spacex_pile):
    rematch_stored_emails(spacex_pile)
    assert _status(spacex_pile, DATA_ENGINEER) == ("rejected", "rejection", "SpaceX")


def test_rematch_twice_changes_nothing_the_second_time(spacex_pile):
    rematch_stored_emails(spacex_pile)
    before = (_placement(spacex_pile), [_status(spacex_pile, u) for u in (GNC_STARLINK, DATA_ENGINEER, FLIGHT_A)])
    assert rematch_stored_emails(spacex_pile)["moved"] == 0
    assert (_placement(spacex_pile),
            [_status(spacex_pile, u) for u in (GNC_STARLINK, DATA_ENGINEER, FLIGHT_A)]) == before


def test_rematch_runs_before_gmail_so_a_failed_fetch_still_repairs(monkeypatch, spacex_pile):
    FakeGmailServer(EXPIRED_TOKEN_REPLY, "").install(monkeypatch)
    run_tracking()
    assert _placement(spacex_pile)["a2"] == DATA_ENGINEER


def test_reply_that_fits_several_applications_is_stored_unmatched(monkeypatch, spacex_applications, tmp_db):  # noqa: F811
    conn = tmp_db()
    subject = "Your SpaceX application"
    FakeGmailServer(_search_reply(("u1", subject, SPACEX_SENDER, _rfc(NOW))), READ_REPLY).install(monkeypatch)
    FakeLLM(monkeypatch, {subject: _verdict("follow_up")})
    run_tracking()
    assert _placement(conn) == {"u1": UNMATCHED_EMAIL_JOB_URL}


def test_reply_that_fits_several_applications_creates_no_job(monkeypatch, spacex_applications, tmp_db):  # noqa: F811
    conn = tmp_db()
    subject = "Your SpaceX application"
    FakeGmailServer(_search_reply(("u1", subject, SPACEX_SENDER, _rfc(NOW))), READ_REPLY).install(monkeypatch)
    FakeLLM(monkeypatch, {subject: _verdict("follow_up")})
    run_tracking()
    assert conn.execute("SELECT COUNT(*) FROM jobs WHERE url LIKE 'manual://%'").fetchone()[0] == 0


def test_interview_invite_sets_interview_and_names_the_employer(monkeypatch, ford_application, tmp_db):  # noqa: F811
    conn = tmp_db()
    subject = "Sam, Schedule your interview"
    FakeGmailServer(
        _search_reply(("f1", subject, "Paul Weaver <pweave17@careers.ford.com>", _rfc(NOW))),
        "Thread ID: t1\nSubject: x\nFrom: Paul Weaver <pweave17@careers.ford.com>\nTo: me\n"
        f"Date: {_rfc(NOW)}\n\nThank you for applying to the AI Engineer role with Ford. "
        "I would like to schedule a phone screen with you.",
    ).install(monkeypatch)
    FakeLLM(monkeypatch, {subject: _verdict("interview")})
    run_tracking()
    assert _status(conn, FORD) == ("interview", "interview", "Ford")


def test_stubs_for_two_roles_at_one_employer_are_two_jobs(tmp_db):
    conn = tmp_db()
    first = {"sender": SPACEX_SENDER, "subject": SPACEX_THANKS, "date": "2026-12-08T18:26:08+00:00",
             "body": _receipt("Software Engineer, Beam Planning (Starlink)"), "snippet": ""}
    second = {**first, "body": _receipt("Software Engineer, Starlink Network")}
    assert create_stub_job(first, "confirmation", conn) != create_stub_job(second, "confirmation", conn)
