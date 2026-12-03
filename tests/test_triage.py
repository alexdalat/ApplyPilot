"""Triage on Gmail search metadata, which carries no snippet or body."""

from applypilot.tracking.gmail_client import _normalize_email, _parse_search_results
from applypilot.tracking.triage import triage_email


def _searched(subject: str, sender: str = "Barco Recruiting <no-reply@us.greenhouse-mail.io>") -> dict:
    """One email as search_application_emails yields it (MCP search_emails text format)."""
    text = (
        f"ID: 19c9c2fc461f421f\nSubject: {subject}\nFrom: {sender}\n"
        "Date: Thu, 26 Feb 2026 23:01:41 +0000 (UTC)\n"
    )
    return _normalize_email(_parse_search_results(text)[0])


def test_rejection_language_wins_over_confirmation_language():
    email = _searched("Thank you for applying to Barco - the position has been filled")
    assert triage_email(email).classification == "rejection"


def test_confirmation_subject_without_body_goes_to_body_read():
    email = _searched("Thank you for your application to Barco")
    assert triage_email(email).classification == "llm_needed"


def test_application_received_subject_is_not_auto_confirmed():
    email = _searched("Application received: Software Engineer, New Grad")
    assert triage_email(email).classification == "llm_needed"


def test_rejection_subject_is_auto_rejected():
    email = _searched("Unfortunately, we will not be moving forward with your application")
    assert triage_email(email).classification == "rejection"


def test_job_alert_subject_is_noise():
    email = _searched("Job alert: 12 new jobs for Software Engineer", sender="alerts@example.com")
    assert triage_email(email).classification == "noise"
