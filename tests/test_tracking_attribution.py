"""run_tracking attribution and robustness, against a fake Gmail MCP server and a fake LLM."""

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from applypilot import llm
from applypilot.database import get_action_items
from applypilot.tracking import run_tracking
from test_tracking_run import FakeGmailServer

NOW = datetime.now(timezone.utc).replace(microsecond=0)
READ_REPLY = (
    "Thread ID: t1\nSubject: x\nFrom: Someone <a@example.com>\nTo: me\n"
    f"Date: {format_datetime(NOW)}\n\nEmail body."
)


def _rfc(dt: datetime) -> str:
    return format_datetime(dt.astimezone(timezone.utc))


def _search_reply(*messages: tuple[str, str, str, str]) -> str:
    return "".join(f"ID: {i}\nSubject: {s}\nFrom: {f}\nDate: {d}\n\n" for i, s, f, d in messages)


def _verdict(classification: str, action_items: tuple = ()) -> str:
    return json.dumps({
        "classification": classification, "confidence": 0.9, "summary": classification,
        "people": [], "dates": [], "action_items": list(action_items),
    })


class FakeLLM:
    """Answers the classifier by the subject line in its prompt; an Exception value is raised."""

    def __init__(self, monkeypatch, replies: dict):
        self.replies = replies
        monkeypatch.setattr(llm, "get_client", lambda quality=False: self)

    def chat(self, messages, **kwargs):
        prompt = messages[-1]["content"]
        subject = next(line[len("Subject: "):] for line in prompt.splitlines() if line.startswith("Subject: "))
        reply = self.replies[subject]
        if isinstance(reply, Exception):
            raise reply
        return reply


def _days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def _job(conn, url):
    return conn.execute(
        "SELECT state, tracking_status, last_email_at FROM jobs WHERE url = ?", (url,)
    ).fetchone()


def _email_rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT email_id, job_url, classification FROM tracking_emails ORDER BY email_id"
    ).fetchall()]


CHIME_CONFIRMATION = "We received your application"


@pytest.fixture
def null_company_greenhouse_job(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, company=None, title="Software Engineer I",
                   application_url="https://boards.greenhouse.io/chime/jobs/123",
                   apply_status="applied", state="applied", applied_at=_days_ago(10))
    return conn, job["url"]


def _chime_reply_run(monkeypatch):
    FakeGmailServer(
        _search_reply(("m1", CHIME_CONFIRMATION, "Chime <no-reply@chime.com>", _rfc(NOW - timedelta(days=9)))),
        READ_REPLY,
    ).install(monkeypatch)
    FakeLLM(monkeypatch, {CHIME_CONFIRMATION: _verdict("confirmation")})
    run_tracking()


def test_reply_is_stored_on_the_job_whose_ats_url_names_the_company(monkeypatch, null_company_greenhouse_job):
    conn, url = null_company_greenhouse_job
    _chime_reply_run(monkeypatch)
    assert _email_rows(conn) == [("m1", url, "confirmation")]


def test_reply_to_a_null_company_job_creates_no_stub(monkeypatch, null_company_greenhouse_job):
    conn, _ = null_company_greenhouse_job
    _chime_reply_run(monkeypatch)
    assert conn.execute("SELECT COUNT(*) FROM jobs WHERE url LIKE 'manual://%'").fetchone()[0] == 0


def test_null_company_job_that_got_a_reply_is_not_ghosted(monkeypatch, null_company_greenhouse_job):
    conn, url = null_company_greenhouse_job
    _chime_reply_run(monkeypatch)
    assert tuple(_job(conn, url))[:2] == ("responded", "confirmation")


ACME_CONFIRMATION = "Thank you for applying to Acme"


@pytest.fixture
def two_acme_applications(tmp_db, seed_job):
    conn = tmp_db()
    older = seed_job(conn, company="acme", apply_status="applied", state="applied", applied_at=_days_ago(12))
    newer = seed_job(conn, company="acme", apply_status="applied", state="applied", applied_at=_days_ago(10))
    other = seed_job(conn, company="globex", application_url="https://boards.greenhouse.io/globex/jobs/2",
                     apply_status="applied", state="applied", applied_at=_days_ago(12))
    return conn, older["url"], newer["url"], other["url"]


def _acme_reply_run(monkeypatch):
    FakeGmailServer(
        _search_reply(("a1", ACME_CONFIRMATION, "Acme <no-reply@acme.com>", _rfc(NOW - timedelta(days=9)))),
        READ_REPLY,
    ).install(monkeypatch)
    FakeLLM(monkeypatch, {ACME_CONFIRMATION: _verdict("confirmation")})
    run_tracking()


def test_sibling_application_is_not_ghosted_while_its_company_replied(monkeypatch, two_acme_applications):
    conn, older, _, _ = two_acme_applications
    _acme_reply_run(monkeypatch)
    assert _job(conn, older)["tracking_status"] is None


def test_application_whose_company_never_replied_is_ghosted(monkeypatch, two_acme_applications):
    conn, _, _, other = two_acme_applications
    _acme_reply_run(monkeypatch)
    assert tuple(_job(conn, other))[:2] == ("ghosted", "ghosted")


ACME_REJECTION = "Unfortunately, Acme is not moving forward with your application"


@pytest.fixture
def acme_job(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, company="acme", application_url="https://careers.acme.com/job/1",
                   apply_status="applied", state="applied", applied_at=_days_ago(20))
    return conn, job["url"]


def _run_with_undated_spam(monkeypatch):
    FakeGmailServer(
        _search_reply(
            ("r1", ACME_REJECTION, "Acme <no-reply@acme.com>", _rfc(NOW - timedelta(days=1))),
            ("spam1", "Your application", "x@spam.example", ""),
        ),
        READ_REPLY,
    ).install(monkeypatch)
    return run_tracking()


def test_message_without_a_date_does_not_block_the_rest_of_the_batch(monkeypatch, acme_job):
    conn, url = acme_job
    _run_with_undated_spam(monkeypatch)
    assert _email_rows(conn) == [("r1", url, "rejection")]


def test_message_without_a_date_counts_as_an_error(monkeypatch, acme_job):
    assert _run_with_undated_spam(monkeypatch)["errors"] == 1


ACME_INTERVIEW = "Interview invitation from Acme"
INTERVIEW_TASK = {"task": "Book interview slot", "deadline": "2026-12-01"}


def _rejection_then_older_interview_run(monkeypatch):
    rejected_at = NOW - timedelta(days=1)
    FakeGmailServer(
        _search_reply(
            ("r1", ACME_REJECTION, "Acme <recruiting@acme.com>", _rfc(rejected_at)),
            ("i1", ACME_INTERVIEW, "Acme <recruiting@acme.com>", _rfc(NOW - timedelta(days=10))),
        ),
        READ_REPLY,
    ).install(monkeypatch)
    FakeLLM(monkeypatch, {ACME_INTERVIEW: _verdict("interview", (INTERVIEW_TASK,))})
    run_tracking()
    return rejected_at


def test_older_email_processed_later_keeps_the_newest_last_email_at(monkeypatch, acme_job):
    conn, url = acme_job
    rejected_at = _rejection_then_older_interview_run(monkeypatch)
    assert _job(conn, url)["last_email_at"] == rejected_at.isoformat()


def test_rejected_job_is_left_out_of_action_items(monkeypatch, acme_job):
    conn, url = acme_job
    _rejection_then_older_interview_run(monkeypatch)
    assert [item["url"] for item in get_action_items(conn)] == []


def test_ghosted_job_is_left_out_of_action_items(tmp_db, seed_job):
    conn = tmp_db()
    seed_job(conn, tracking_status="ghosted", next_action="Follow up")
    assert get_action_items(conn) == []


def test_interviewing_job_is_listed_in_action_items(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, tracking_status="interview", next_action="Book interview slot")
    assert [item["url"] for item in get_action_items(conn)] == [job["url"]]


RECEIPT = "Your receipt"


def _receipt_run(monkeypatch, reply):
    FakeGmailServer(
        _search_reply(("n1", RECEIPT, "Shop <noreply@shop.example>", _rfc(NOW - timedelta(days=1)))),
        READ_REPLY,
    ).install(monkeypatch)
    FakeLLM(monkeypatch, {RECEIPT: reply})
    return run_tracking()


def test_llm_noise_email_is_not_classified_again_next_run(monkeypatch, tmp_db):
    tmp_db()
    _receipt_run(monkeypatch, _verdict("noise"))
    assert _receipt_run(monkeypatch, _verdict("noise"))["classified"] == 0


def test_llm_noise_email_creates_no_job(monkeypatch, tmp_db):
    conn = tmp_db()
    _receipt_run(monkeypatch, _verdict("noise"))
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_email_whose_classification_failed_is_classified_next_run(monkeypatch, tmp_db):
    tmp_db()
    _receipt_run(monkeypatch, RuntimeError("LLM unavailable"))
    assert _receipt_run(monkeypatch, _verdict("noise"))["classified"] == 1


def test_email_with_an_unparseable_llm_reply_is_classified_next_run(monkeypatch, tmp_db):
    tmp_db()
    _receipt_run(monkeypatch, "not json at all")
    assert _receipt_run(monkeypatch, _verdict("noise"))["classified"] == 1
