"""Interview invitations classify as interview whatever the LLM calls them (decision #93)."""

import json

import pytest

from applypilot import llm
from applypilot.tracking.classifier import classify_email
from test_tracking_role_match import FORD_INTERVIEW_BODY


class OneVerdictLLM:
    def __init__(self, monkeypatch, classification: str):
        self.reply = json.dumps({"classification": classification, "confidence": 0.8, "summary": "",
                                 "people": [], "dates": [], "action_items": []})
        monkeypatch.setattr(llm, "get_client", lambda quality=False: self)

    def chat(self, messages, **kwargs):
        return self.reply


def _email(subject, body, sender="recruiting@acme.com", sender_name="Acme Recruiting"):
    return {"id": "m", "subject": subject, "body": body, "sender": sender, "sender_name": sender_name,
            "date": "2026-12-08T14:34:16+00:00", "snippet": ""}


INVITES = [
    ("Sam, Schedule your interview", FORD_INTERVIEW_BODY, "pweave17@careers.ford.com", "Paul Weaver"),
    ("Acme: next round", "Please pick a slot: https://calendly.com/acme-recruiting/30min", "jo@acme.com", "Jo Smith"),
    ("Acme interview", "Book here https://app.goodtime.io/schedule/abc123", "no-reply@goodtime.io", "Acme"),
    ("Your Acme application", "Complete your scheduling at https://acme.modernhire.com/s/xyz", "noreply@acme.com", ""),
    ("Next steps", "Hi Sam, thanks for applying to the Data Engineer role. Do you have 30 minutes this week?",
     "jo.smith@acme.com", "Jo Smith"),
]


@pytest.mark.parametrize(("subject", "body", "sender", "sender_name"), INVITES)
@pytest.mark.parametrize("llm_verdict", ["confirmation", "follow_up", "noise"])
def test_interview_invitation_classifies_as_interview(monkeypatch, subject, body, sender, sender_name, llm_verdict):
    OneVerdictLLM(monkeypatch, llm_verdict)
    assert classify_email(_email(subject, body, sender, sender_name))["classification"] == "interview"


def test_rejection_that_mentions_a_phone_screen_stays_a_rejection(monkeypatch):
    OneVerdictLLM(monkeypatch, "rejection")
    body = "Thank you for your time on the phone screen. Unfortunately, we will not be moving forward."
    assert classify_email(_email("Your Acme application", body))["classification"] == "rejection"


def test_confirmation_that_mentions_a_future_interview_stays_a_confirmation(monkeypatch):
    OneVerdictLLM(monkeypatch, "confirmation")
    body = "We received your application. If your profile fits, a recruiter will reach out about next steps."
    assert classify_email(_email("Thank you for applying to Acme", body, "no-reply@acme.com", "Acme"))[
        "classification"] == "confirmation"


def test_automated_next_steps_assessment_stays_a_follow_up(monkeypatch):
    OneVerdictLLM(monkeypatch, "follow_up")
    body = "As a next step, please complete the online assessment within 7 days."
    assert classify_email(_email("Next steps: online assessment", body, "no-reply@acme.com", "Acme"))[
        "classification"] == "follow_up"
