"""A tracking run moves application confirmations out of the inbox and leaves every other email there.

Gmail is the external boundary: the Gmail MCP server is replaced by the fake in
tests/fixtures/gmail_mcp/fake_server.py, started over stdio as the real one is,
holding a mailbox whose labels the test reads back. The LLM classifier is the
other boundary and answers from a fixed verdict per message.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from applypilot.tracking import gmail_client, run_tracking

FAKE_SERVER = Path(__file__).parent / "fixtures" / "gmail_mcp" / "fake_server.py"
sys.path.insert(0, str(FAKE_SERVER.parent))
from fake_server import FAKE_GMAIL_CALLS_ENV, FAKE_GMAIL_MAILBOX_ENV  # noqa: E402

INBOX = "INBOX"
FORD_THREAD = "19d0a1b2c3d4e5f6"
CONFIRMATION = "19d0a1b2c3d4e5f6"
FOLLOW_UP = "19d0a1f0e9d8c7b6"
INTERVIEW = "19d0b2c3d4e5f6a7"
OFFER = "19d0c3d4e5f6a7b8"
REJECTION = "19d0d4e5f6a7b8c9"
NOISE = "19d0e5f6a7b8c9d0"
BACKLOG = "19c0f6a7b8c9d0e1"
FORD_SENDER = "Ford Talent Acquisition <no-reply@ford.com>"

VERDICTS = {
    CONFIRMATION: "confirmation",
    FOLLOW_UP: "follow_up",
    INTERVIEW: "interview",
    OFFER: "offer",
    REJECTION: "rejection",
    NOISE: "noise",
}
NOT_ARCHIVED = [FOLLOW_UP, INTERVIEW, OFFER, REJECTION, NOISE]


def _sent(hours_ago: int) -> str:
    return format_datetime(datetime.now(timezone.utc) - timedelta(hours=hours_ago))


def _message(message_id, subject, hours_ago, thread=None, labels=(INBOX, "UNREAD")):
    return {
        "id": message_id, "threadId": thread or message_id, "subject": subject,
        "from": FORD_SENDER, "date": _sent(hours_ago),
        "body": f"{subject}. Thank you for your interest in Ford.", "labelIds": list(labels),
    }


def _mailbox() -> dict:
    return {"messages": [
        _message(CONFIRMATION, "Thank you for applying to AI Engineer", 48, FORD_THREAD,
                 labels=(INBOX, "UNREAD", "CATEGORY_UPDATES")),
        _message(FOLLOW_UP, "Re: Thank you for applying to AI Engineer", 2, FORD_THREAD),
        _message(INTERVIEW, "Interview invitation: AI Engineer", 5),
        _message(OFFER, "Your offer from Ford", 4),
        _message(REJECTION, "Update on your AI Engineer application", 6),
        _message(NOISE, "Ford careers community events", 7),
    ]}


def _verdict(email: dict) -> dict:
    return {"classification": VERDICTS[email["id"]], "confidence": 0.9, "summary": "",
            "people": [], "dates": [], "action_items": []}


class Gmail:
    """The fake server's mailbox and call log, as files the test reads and edits."""

    def __init__(self, tmp_path: Path, mailbox: dict):
        self.mailbox_file = tmp_path / "mailbox.json"
        self.calls_file = tmp_path / "gmail_calls.txt"
        self.mailbox_file.write_text(json.dumps(mailbox), encoding="utf-8")
        self.calls_file.touch()

    def labels(self, message_id: str) -> list[str]:
        mailbox = json.loads(self.mailbox_file.read_text(encoding="utf-8"))
        return next(m["labelIds"] for m in mailbox["messages"] if m["id"] == message_id)

    def fail_modify(self, message_id: str | None, error: str = "") -> None:
        mailbox = json.loads(self.mailbox_file.read_text(encoding="utf-8"))
        mailbox["modify_errors"] = {message_id: error} if message_id else {}
        self.mailbox_file.write_text(json.dumps(mailbox), encoding="utf-8")

    def calls(self) -> list[str]:
        return self.calls_file.read_text(encoding="utf-8").split()

    def clear_calls(self) -> None:
        self.calls_file.write_text("", encoding="utf-8")

    def server_parameters(self) -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=[str(FAKE_SERVER)], env={
            **os.environ,
            FAKE_GMAIL_CALLS_ENV: str(self.calls_file),
            FAKE_GMAIL_MAILBOX_ENV: str(self.mailbox_file),
        })


@pytest.fixture
def tracking_env(tmp_db, seed_job, tmp_path, monkeypatch):
    from applypilot.tracking import classifier, markdown_gen

    conn = tmp_db()
    job = seed_job(conn, company="Ford", title="AI Engineer", apply_status="applied",
             applied_at=(datetime.now(timezone.utc) - timedelta(days=3)).isoformat())
    monkeypatch.setattr(markdown_gen, "TRACKING_DIR", tmp_path / "tracking")
    monkeypatch.setattr(classifier, "classify_email", _verdict)

    def install(mailbox: dict) -> Gmail:
        gmail = Gmail(tmp_path, mailbox)
        monkeypatch.setattr(gmail_client, "server_parameters", gmail.server_parameters)
        return gmail

    return conn, install, job["url"]


def _archived_at(conn, email_id):
    return conn.execute(
        "SELECT archived_at FROM tracking_emails WHERE email_id = ?", (email_id,)
    ).fetchone()[0]


def _classification(conn, email_id):
    row = conn.execute(
        "SELECT classification FROM tracking_emails WHERE email_id = ?", (email_id,)
    ).fetchone()
    return row[0] if row else None


def test_confirmation_loses_only_the_inbox_label(tracking_env):
    conn, install, _ = tracking_env
    gmail = install(_mailbox())
    run_tracking()
    assert gmail.labels(CONFIRMATION) == ["UNREAD", "CATEGORY_UPDATES"]


@pytest.mark.parametrize("message_id", NOT_ARCHIVED)
def test_non_confirmation_stays_in_the_inbox(tracking_env, message_id):
    conn, install, _ = tracking_env
    gmail = install(_mailbox())
    run_tracking()
    assert gmail.labels(message_id) == [INBOX, "UNREAD"]


def test_follow_up_in_a_confirmation_thread_keeps_the_thread_in_the_inbox(tracking_env):
    conn, install, _ = tracking_env
    gmail = install(_mailbox())
    run_tracking()
    thread_in_inbox = [m for m in (CONFIRMATION, FOLLOW_UP) if INBOX in gmail.labels(m)]
    assert thread_in_inbox == [FOLLOW_UP]


def test_run_reports_the_archived_count(tracking_env):
    conn, install, _ = tracking_env
    install(_mailbox())
    assert run_tracking()["archived"] == 1


def test_dry_run_archives_nothing(tracking_env):
    conn, install, _ = tracking_env
    gmail = install(_mailbox())
    run_tracking(dry_run=True)
    assert "modify_email" not in gmail.calls()


@pytest.fixture
def backlog(tracking_env):
    """A confirmation stored by a run made before archiving existed, still in the inbox."""
    conn, install, job_url = tracking_env
    gmail = install({"messages": [_message(BACKLOG, "We received your application", 400)]})
    conn.execute(
        "INSERT INTO tracking_emails (email_id, job_url, subject, received_at, classification) "
        "VALUES (?, ?, 'We received your application', ?, 'confirmation')",
        (BACKLOG, job_url, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return conn, gmail


def test_backlog_confirmation_is_archived(backlog):
    conn, gmail = backlog
    run_tracking()
    assert gmail.labels(BACKLOG) == ["UNREAD"]


def test_backlog_confirmation_is_recorded_as_archived(backlog):
    conn, gmail = backlog
    run_tracking()
    assert _archived_at(conn, BACKLOG) is not None


def test_archived_confirmation_is_not_archived_again(backlog):
    conn, gmail = backlog
    run_tracking()
    gmail.clear_calls()
    second = run_tracking()
    assert ("modify_email" in gmail.calls(), second["archived"]) == (False, 0)


@pytest.fixture
def failing_archive(tracking_env):
    conn, install, _ = tracking_env
    gmail = install(_mailbox())
    gmail.fail_modify(CONFIRMATION, "Requested entity was not found.")
    return conn, gmail


def test_failed_archive_is_counted(failing_archive):
    conn, gmail = failing_archive
    result = run_tracking()
    assert (result["archived"], result["archive_failed"]) == (0, 1)


def test_failed_archive_does_not_fail_the_run(failing_archive):
    conn, gmail = failing_archive
    assert run_tracking()["errors"] == 0


def test_failed_archive_is_reported_with_its_reason(failing_archive, capsys):
    conn, gmail = failing_archive
    run_tracking()
    out = capsys.readouterr().out
    assert CONFIRMATION in out and "Requested entity was not found." in out


def test_failed_archive_keeps_the_stored_classification(failing_archive):
    conn, gmail = failing_archive
    run_tracking()
    assert (_classification(conn, CONFIRMATION), _archived_at(conn, CONFIRMATION)) == ("confirmation", None)


def test_failed_archive_is_retried_next_run(failing_archive):
    conn, gmail = failing_archive
    run_tracking()
    gmail.fail_modify(None)
    run_tracking()
    assert (gmail.labels(CONFIRMATION), _archived_at(conn, CONFIRMATION) is not None) == (
        ["UNREAD", "CATEGORY_UPDATES"], True)


class _RecordingSession:
    """Stands in for the Gmail MCP session; records each call and answers as the real server does."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments))
        text = f"Email {arguments['messageId']} labels updated successfully"
        return type("Result", (), {"content": [type("Text", (), {"text": text})()]})()


def test_archive_message_only_removes_the_inbox_label():
    session = _RecordingSession()
    asyncio.run(gmail_client.archive_message(session, CONFIRMATION))
    assert session.calls == [("modify_email", {"messageId": CONFIRMATION, "removeLabelIds": [INBOX]})]


@pytest.mark.parametrize("extra", [{"addLabelIds": ["TRASH"]}, {"labelIds": ["SPAM"]},
                                   {"removeLabelIds": ["UNREAD"]}, {"tool_name": "delete_email"}])
def test_archive_message_takes_no_labels_or_tool(extra):
    session = _RecordingSession()
    with pytest.raises(TypeError):
        asyncio.run(gmail_client.archive_message(session, CONFIRMATION, **extra))
    assert session.calls == []


@pytest.mark.parametrize("message_id", ["", "19d0a1b2c3d4e5f6 OR in:anywhere", "../labels", "INBOX"])
def test_archive_message_refuses_a_malformed_message_id(message_id):
    session = _RecordingSession()
    with pytest.raises(ValueError):
        asyncio.run(gmail_client.archive_message(session, message_id))
    assert session.calls == []


def test_read_tool_path_still_refuses_modify_email():
    from applypilot.gmail_mcp import GmailToolNotAllowed

    session = _RecordingSession()
    with pytest.raises(GmailToolNotAllowed):
        asyncio.run(gmail_client._call_tool_raw(
            session, "modify_email", {"messageId": CONFIRMATION, "removeLabelIds": [INBOX]}))
    assert session.calls == []


def test_confirmations_stored_before_the_archive_column_are_pending(tmp_path):
    import sqlite3

    from applypilot.database import confirmations_to_archive, init_db

    db_file = tmp_path / "old.db"
    old = sqlite3.connect(db_file)
    old.execute(
        "CREATE TABLE tracking_emails (email_id TEXT PRIMARY KEY, thread_id TEXT, "
        "job_url TEXT NOT NULL, sender TEXT, sender_name TEXT, subject TEXT, received_at TEXT, "
        "snippet TEXT, body_text TEXT, classification TEXT, extracted_data TEXT, classified_at TEXT)"
    )
    old.executemany(
        "INSERT INTO tracking_emails (email_id, job_url, classification) VALUES (?, 'manual://x', ?)",
        [(BACKLOG, "confirmation"), (FOLLOW_UP, "follow_up")],
    )
    old.commit()
    old.close()

    assert confirmations_to_archive(init_db(db_file)) == [BACKLOG]
