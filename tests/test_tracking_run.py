"""run_tracking against a fake Gmail MCP server (the stdio subprocess boundary)."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import mcp
import pytest

from applypilot.tracking import gmail_client, run_tracking

EXPIRED_TOKEN_REPLY = "Error: invalid_grant"
REJECTION_ID = "19c9c2fc461f421f"
CONFIRM_ID = "19c9c1ecbca9ceb5"
SEARCH_REPLY = (
    f"ID: {REJECTION_ID}\n"
    "Subject: Unfortunately, we will not be moving forward with your application\n"
    "From: Barco Recruiting <no-reply@us.greenhouse-mail.io>\n"
    "Date: Thu, 26 Feb 2026 23:01:41 +0000 (UTC)\n"
    "\n"
    f"ID: {CONFIRM_ID}\n"
    "Subject: Thank you for your application to Barco\n"
    "From: Barco Recruiting <no-reply@us.greenhouse-mail.io>\n"
    "Date: Thu, 26 Feb 2026 22:15:03 +0000 (UTC)\n"
)


class FakeGmailServer:
    """Replies to MCP tool calls the way the pinned server does, by tool name."""

    def __init__(self, search_reply: str, read_reply: str):
        self.search_reply = search_reply
        self.read_reply = read_reply

    def install(self, monkeypatch):
        server = self

        class Session:
            def __init__(self, read, write):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def initialize(self):
                return None

            async def call_tool(self, name, arguments):
                text = {"search_emails": server.search_reply, "read_email": server.read_reply}[name]
                return SimpleNamespace(content=[SimpleNamespace(text=text)])

        @asynccontextmanager
        async def streams():
            yield (None, None)

        async def create_client():
            return streams()

        monkeypatch.setattr(mcp, "ClientSession", Session)
        monkeypatch.setattr(gmail_client, "_create_mcp_client", create_client)


@pytest.fixture
def db_with_old_application(tmp_db, seed_job):
    conn = tmp_db()
    applied_at = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    job = seed_job(conn, apply_status="applied", applied_at=applied_at)
    return conn, job["url"]


def _tracking_status(conn, url):
    return conn.execute("SELECT tracking_status FROM jobs WHERE url = ?", (url,)).fetchone()[0]


def _stored_email_count(conn):
    return conn.execute("SELECT COUNT(*) FROM tracking_emails").fetchone()[0]


def test_search_error_reply_fails_the_run(monkeypatch, db_with_old_application):
    conn, _ = db_with_old_application
    FakeGmailServer(EXPIRED_TOKEN_REPLY, EXPIRED_TOKEN_REPLY).install(monkeypatch)
    assert run_tracking()["errors"] == 1


def test_search_error_reply_does_not_ghost_applied_jobs(monkeypatch, db_with_old_application):
    conn, url = db_with_old_application
    FakeGmailServer(EXPIRED_TOKEN_REPLY, EXPIRED_TOKEN_REPLY).install(monkeypatch)
    run_tracking()
    assert _tracking_status(conn, url) is None


def test_body_read_error_fails_the_run(monkeypatch, db_with_old_application):
    conn, _ = db_with_old_application
    FakeGmailServer(SEARCH_REPLY, EXPIRED_TOKEN_REPLY).install(monkeypatch)
    assert run_tracking()["errors"] == 1


def test_body_read_error_stores_no_emails(monkeypatch, db_with_old_application):
    conn, _ = db_with_old_application
    FakeGmailServer(SEARCH_REPLY, EXPIRED_TOKEN_REPLY).install(monkeypatch)
    run_tracking()
    assert _stored_email_count(conn) == 0


def test_body_read_error_does_not_ghost_applied_jobs(monkeypatch, db_with_old_application):
    conn, url = db_with_old_application
    FakeGmailServer(SEARCH_REPLY, EXPIRED_TOKEN_REPLY).install(monkeypatch)
    run_tracking()
    assert _tracking_status(conn, url) is None
