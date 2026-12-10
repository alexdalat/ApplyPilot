"""Attributing a reply to one application when several went to the same employer (decision #93).

Subjects, senders and bodies are the SpaceX and Ford emails of 2026-11-25 to 2026-12-08, with the
candidate's name replaced.
"""

import pytest

from applypilot.database import get_applied_jobs
from applypilot.tracking.matcher import email_employer, extract_role_title, match_email_to_job

SPACEX_SENDER = "no-reply-recruiting@spacex.com"
SPACEX_THANKS = "Thank you for applying to SpaceX"
SPACEX_DESCRIPTION = (
    "SpaceX was founded under the belief that a future where humanity is out exploring the stars is "
    "fundamentally more exciting than one where we are not."
)

GNC_STARLINK = "https://builtin.com/job/backend-software-engineer-gnc-starlink/12338539"
DATA_ENGINEER = "https://www.indeed.com/viewjob?jk=67fd6aedb8977926"
EMBEDDED = "https://www.indeed.com/viewjob?jk=b52cd4d06905519c"
ADS = "https://builtin.com/job/software-engineer-ads-product/12618557"
FLIGHT_A = "https://builtin.com/job/software-engineer-flight-software-starship/12487280"
FLIGHT_B = "https://builtin.com/job/software-engineer-flight-software-starship/12487281"
FORD = "https://www.indeed.com/viewjob?jk=90ab953eec6ad93f"


def _receipt(role: str) -> str:
    return (
        "Hi Sam,\r\n\r\nThank you for your interest in a future with SpaceX. We appreciate you taking the time "
        f"to apply for the {role} position. Our team will review your qualifications and contact you if we "
        "choose to move forward.\r\n\r\nTo Mars!\r\n\r\nSpaceX Recruiting"
    )


DATA_ENGINEER_REJECTION_SUBJECT = (
    "SpaceX - In response to your application for Data Engineer, Hardware Reliability (Starlink)"
)
DATA_ENGINEER_REJECTION_BODY = (
    "Dear Sam,\r\n\r\nThank you for your interest in a career with SpaceX. Unfortunately, we were unable to "
    "consider your application for Data Engineer, Hardware Reliability (Starlink), as the position has been filled."
)
FORD_INTERVIEW_BODY = (
    "[Note: This email is HTML-formatted. Plain text version not available.]\n\n<!DOCTYPE html>\r\n<html>"
    "<body><table><tr><td><div>Hi Sam,</div><div><br></div><div><span>Thank you for applying to the </span>"
    "AI Engineer <span>role with Ford.</span><span>\xa0</span></div><div>I would like to schedule a phone "
    "screen with you.</div><div>Please click the button below to select a time that will work for you.</div>"
    '<a href="https://ford.eightfold.ai/scheduling/abc">Find available times</a></td></tr></table></body></html>'
)


def _email(subject, sender, date, body="", sender_name=""):
    return {"id": "m", "subject": subject, "sender": sender, "sender_name": sender_name,
            "date": date, "body": body, "snippet": ""}


@pytest.fixture
def spacex_applications(tmp_db, seed_job):
    conn = tmp_db()
    builtin = {"site": "Spacex", "strategy": "builtin_html", "company": None, "full_description": SPACEX_DESCRIPTION,
               "apply_status": "applied", "state": "applied"}
    indeed = {"site": "indeed", "strategy": "jobspy", "company": None, "full_description": SPACEX_DESCRIPTION,
              "apply_status": "applied", "state": "applied"}
    seed_job(conn, url=GNC_STARLINK, title="Backend Software Engineer, GNC (Starlink)",
             application_url="https://job-boards.greenhouse.io/spacex/jobs/8753321002",
             applied_at="2026-11-25T18:34:06.261860+00:00", **builtin)
    seed_job(conn, url=EMBEDDED, title="Embedded Software Engineer (Starlink)",
             application_url="https://grnh.se/5j2snggv2us", applied_at="2026-11-28T04:28:55.522111+00:00", **indeed)
    seed_job(conn, url=DATA_ENGINEER, title="Data Engineer, Hardware Reliability (Starlink)",
             application_url="https://grnh.se/34n80hle2us", applied_at="2026-11-28T06:36:13.062234+00:00", **indeed)
    seed_job(conn, url=FLIGHT_A, title="Software Engineer, Flight Software (Starship)",
             application_url=f"{FLIGHT_A}?handler=ApplyRedirect", applied_at="2026-12-08T18:25:23.166369+00:00",
             **builtin)
    seed_job(conn, url=FLIGHT_B, title="Software Engineer, Flight Software (Starship)",
             application_url=f"{FLIGHT_B}?handler=ApplyRedirect", applied_at="2026-12-08T18:27:48.736473+00:00",
             **builtin)
    seed_job(conn, url=ADS, title="Software Engineer, Ads Product",
             application_url=f"{ADS}?handler=ApplyRedirect", applied_at="2026-12-08T18:30:21.298436+00:00",
             **builtin)
    return get_applied_jobs(conn)


def test_rejection_goes_to_the_application_for_the_role_it_names(spacex_applications):
    email = _email(DATA_ENGINEER_REJECTION_SUBJECT, SPACEX_SENDER, "2026-12-03T18:39:05+00:00",
                   DATA_ENGINEER_REJECTION_BODY)
    assert match_email_to_job(email, spacex_applications)["job_url"] == DATA_ENGINEER


def test_receipt_goes_to_the_application_for_the_role_in_its_body(spacex_applications):
    email = _email(SPACEX_THANKS, SPACEX_SENDER, "2026-12-08T18:31:08+00:00", _receipt("Software Engineer, Ads Product "))
    assert match_email_to_job(email, spacex_applications)["job_url"] == ADS


def test_receipt_for_a_role_applied_to_twice_goes_to_the_application_sent_just_before_it(spacex_applications):
    first = _email(SPACEX_THANKS, SPACEX_SENDER, "2026-12-08T18:26:08+00:00",
                   _receipt("Software Engineer, Flight Software (Starship)"))
    second = _email(SPACEX_THANKS, SPACEX_SENDER, "2026-12-08T18:28:53+00:00",
                    _receipt("Software Engineer, Flight Software (Starship)"))
    assert [match_email_to_job(e, spacex_applications)["job_url"] for e in (first, second)] == [FLIGHT_A, FLIGHT_B]


def test_receipt_naming_no_role_goes_to_the_application_sent_minutes_before_it(spacex_applications):
    email = _email(SPACEX_THANKS, SPACEX_SENDER, "2026-11-28T04:29:04+00:00")
    assert match_email_to_job(email, spacex_applications)["job_url"] == EMBEDDED


def test_reply_naming_no_role_is_left_unmatched_when_several_applications_could_be_its(spacex_applications):
    email = _email("Your SpaceX application", SPACEX_SENDER, "2026-12-09T15:00:00+00:00")
    assert match_email_to_job(email, spacex_applications)["job_url"] is None


def test_rejection_for_a_role_applied_to_twice_long_ago_is_left_unmatched(spacex_applications):
    email = _email(
        "SpaceX - In response to your application for Software Engineer, Flight Software (Starship)",
        SPACEX_SENDER, "2026-12-20T18:00:00+00:00")
    assert match_email_to_job(email, spacex_applications)["job_url"] is None


def test_reply_for_a_role_never_applied_to_matches_no_application(spacex_applications):
    email = _email(SPACEX_THANKS, SPACEX_SENDER, "2026-12-08T19:00:00+00:00",
                   _receipt("Software Engineer, Beam Planning (Starlink)"))
    assert match_email_to_job(email, spacex_applications) is None


def test_matched_reply_names_the_employer_for_a_job_with_no_company(spacex_applications):
    email = _email(DATA_ENGINEER_REJECTION_SUBJECT, SPACEX_SENDER, "2026-12-03T18:39:05+00:00",
                   DATA_ENGINEER_REJECTION_BODY)
    assert match_email_to_job(email, spacex_applications)["company"] == "SpaceX"


@pytest.fixture
def ford_application(tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, url=FORD, title="AI Engineer", company=None, site="indeed", strategy="jobspy",
             application_url="https://www.careers.ford.com/en/job/dearborn/ai-engineer/48560/103705329152",
             apply_status="applied", state="applied", applied_at="2026-11-25T04:30:54.322963+00:00")
    seed_job(conn, title="Data Analyst", company="globex",
             application_url="https://boards.greenhouse.io/globex/jobs/2",
             apply_status="applied", state="applied", applied_at="2026-11-25T04:00:00+00:00")
    return get_applied_jobs(conn)


def test_interview_invite_from_a_recruiter_matches_the_role_in_its_html_body(ford_application):
    email = _email("Sam, Schedule your interview", "pweave17@careers.ford.com", "2026-12-08T14:34:16+00:00",
                   FORD_INTERVIEW_BODY, sender_name="Paul Weaver")
    match = match_email_to_job(email, ford_application)
    assert (match["job_url"], match["company"]) == (FORD, "Ford")


def test_receipt_with_a_requisition_number_matches_the_title_without_it(ford_application):
    email = _email("Your recent job application for AI Engineer - 74499", "RecruitingNoReply@ford.com",
                   "2026-11-25T04:30:43+00:00", sender_name="Ford Careers")
    match = match_email_to_job(email, ford_application)
    assert (match["job_url"], match["company"]) == (FORD, "Ford")


@pytest.mark.parametrize(("subject", "body", "role"), [
    (DATA_ENGINEER_REJECTION_SUBJECT, "", "Data Engineer, Hardware Reliability (Starlink)"),
    (SPACEX_THANKS, _receipt("GNC Software Engineer (Starship)"), "GNC Software Engineer (Starship)"),
    ("Sam, Schedule your interview", FORD_INTERVIEW_BODY, "AI Engineer"),
    ("Your application for University Grad Software Engineer 2027 (USA) at Pinterest", "",
     "University Grad Software Engineer 2027 (USA)"),
    ("Thank you for your application for employment", "", None),
    (SPACEX_THANKS, "", None),
])
def test_role_title_is_read_from_the_subject_then_the_body(subject, body, role):
    assert extract_role_title(_email(subject, SPACEX_SENDER, "2026-12-08T00:00:00+00:00", body)) == role


@pytest.mark.parametrize(("subject", "sender", "sender_name", "body", "employer"), [
    (SPACEX_THANKS, SPACEX_SENDER, "", "", "SpaceX"),
    (DATA_ENGINEER_REJECTION_SUBJECT, SPACEX_SENDER, "", "", "SpaceX"),
    ("Your recent job application for AI Engineer - 74499", "RecruitingNoReply@ford.com", "Ford Careers", "", "Ford"),
    ("Sam, Schedule your interview", "pweave17@careers.ford.com", "Paul Weaver", FORD_INTERVIEW_BODY, "Ford"),
    ("We received your application", "no-reply@us.greenhouse-mail.io", "Recruiting", "", None),
])
def test_employer_is_named_from_the_subject_sender_or_body(subject, sender, sender_name, body, employer):
    email = _email(subject, sender, "2026-12-08T00:00:00+00:00", body, sender_name=sender_name)
    assert email_employer(email).name == employer


def test_relay_host_label_names_the_employer():
    email = _email("Sam, we have received your application", "careers@lockheedmartin.vssend.com",
                   "2026-12-08T18:46:01+00:00")
    assert "lockheedmartin" in email_employer(email).keys


def test_sender_name_that_is_a_host_names_the_employer():
    email = _email("Cedars-Sinai Careers: Sorry, you were not selected", "hdkk@workflow.mail.us6.oraclecloud.com",
                   "2026-11-30T22:00:15+00:00", sender_name="jobs.cshs.org")
    assert "cshs" in email_employer(email).keys
