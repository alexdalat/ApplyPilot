"""run_tracking against a fake Gmail MCP server (the stdio subprocess boundary)."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import mcp
import pytest

from applypilot.database import create_stub_job, get_in_flight_by_company
from applypilot.tracking import gmail_client, run_tracking
from applypilot.tracking.dates import normalize_stored_dates

EXPIRED_TOKEN_REPLY = "Error: invalid_grant"
CAP_WINDOW_DAYS = 30
RFC_DATE = "Mon, 23 Nov 2026 10:00:00 -0800 (PST)"
RFC_DATE_AS_ISO = "2026-11-23T18:00:00+00:00"
ISO_DATE = "2026-11-20T09:30:00+00:00"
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
                if name == "search_emails" and not text.startswith("Error:"):
                    # Gmail answers at most maxResults messages, newest first.
                    text = "\n\n".join(text.strip().split("\n\n")[:arguments["maxResults"]])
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


def _rfc2822(dt: datetime) -> str:
    return format_datetime(dt.astimezone(timezone.utc))


def test_stub_from_old_email_is_outside_the_company_cap_window(tmp_db):
    conn = tmp_db()
    sent = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=60)
    text = (
        f"ID: {CONFIRM_ID}\nSubject: Thank you for applying to Barco\n"
        f"From: Barco Recruiting <no-reply@us.greenhouse-mail.io>\nDate: {_rfc2822(sent)}\n"
    )
    email = gmail_client._normalize_email(gmail_client._parse_search_results(text)[0])
    create_stub_job(email, "confirmation", conn)

    cutoff = (datetime.now(timezone.utc) - timedelta(days=CAP_WINDOW_DAYS)).isoformat()
    in_window = [ts for stamps in get_in_flight_by_company(conn).values() for ts in stamps if ts > cutoff]
    assert in_window == []


@pytest.fixture
def db_with_rfc_dates(tmp_db, seed_job):
    conn = tmp_db()
    stub = seed_job(conn, url="manual://us.greenhouse-mail.io/abc123", site="manual",
                    apply_status="applied", applied_at=RFC_DATE, last_email_at=RFC_DATE)
    conn.execute(
        "INSERT INTO tracking_emails (email_id, job_url, subject, received_at, classification) "
        "VALUES (?, ?, ?, ?, ?)",
        (CONFIRM_ID, stub["url"], "Thank you for applying to Barco", RFC_DATE, "confirmation"),
    )
    conn.execute(
        "INSERT INTO tracking_emails (email_id, job_url, subject, received_at, classification) "
        "VALUES (?, ?, ?, ?, ?)",
        (REJECTION_ID, stub["url"], "Update on your application", ISO_DATE, "rejection"),
    )
    conn.commit()
    return conn, stub["url"]


def _stored_dates(conn, url):
    job = conn.execute("SELECT applied_at, last_email_at FROM jobs WHERE url = ?", (url,)).fetchone()
    emails = conn.execute("SELECT email_id, received_at FROM tracking_emails ORDER BY email_id").fetchall()
    return {"applied_at": job[0], "last_email_at": job[1], **{e[0]: e[1] for e in emails}}


def test_stored_rfc_dates_are_rewritten_as_utc_iso(db_with_rfc_dates):
    conn, url = db_with_rfc_dates
    normalize_stored_dates(conn)
    assert _stored_dates(conn, url) == {
        "applied_at": RFC_DATE_AS_ISO,
        "last_email_at": RFC_DATE_AS_ISO,
        CONFIRM_ID: RFC_DATE_AS_ISO,
        REJECTION_ID: ISO_DATE,
    }


def test_stored_date_normalization_is_idempotent(db_with_rfc_dates):
    conn, url = db_with_rfc_dates
    normalize_stored_dates(conn)
    first = _stored_dates(conn, url)
    normalize_stored_dates(conn)
    assert _stored_dates(conn, url) == first


def test_run_normalizes_stored_dates_first(monkeypatch, db_with_rfc_dates):
    conn, url = db_with_rfc_dates
    FakeGmailServer("", "").install(monkeypatch)
    run_tracking()
    assert _stored_dates(conn, url)[CONFIRM_ID] == RFC_DATE_AS_ISO
