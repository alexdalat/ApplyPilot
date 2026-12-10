"""Gmail failures name their cause, and the fetch limit counts only new emails (decision #93)."""

import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from applypilot.database import store_tracking_email
from applypilot.tracking import gmail_client, run_tracking
from applypilot.tracking.gmail_client import GmailToolError
from test_tracking_attribution import NOW, READ_REPLY, FakeLLM, _rfc, _search_reply, _verdict
from test_tracking_run import FakeGmailServer

FAKE_SERVER = Path(__file__).parent / "fixtures" / "gmail" / "fake_server.py"
EXPIRED_TOKEN_REPLY = "Error: invalid_grant (Token has been expired or revoked.)"


@pytest.fixture
def stdio_gmail_answering(monkeypatch):
    """Point the Gmail client at a real stdio MCP server that answers every call with `reply`."""
    def install(reply: str):
        env = {**os.environ, "FAKE_GMAIL_REPLY": reply}
        monkeypatch.setattr(gmail_client, "server_parameters",
                            lambda: StdioServerParameters(command=sys.executable, args=[str(FAKE_SERVER)], env=env))
    return install


def test_search_error_inside_the_mcp_session_is_raised_as_the_gmail_error(stdio_gmail_answering):
    stdio_gmail_answering(EXPIRED_TOKEN_REPLY)
    with pytest.raises(GmailToolError, match="invalid_grant"):
        asyncio.run(gmail_client.search_application_emails(days=14))


def test_body_read_error_inside_the_mcp_session_is_raised_as_the_gmail_error(stdio_gmail_answering):
    stdio_gmail_answering(EXPIRED_TOKEN_REPLY)
    with pytest.raises(GmailToolError, match="invalid_grant"):
        asyncio.run(gmail_client.read_email_bodies(["19c9c2fc461f421f"]))


def test_failed_run_prints_the_gmail_error_and_how_to_reauthorize(tmp_db, stdio_gmail_answering, capsys):
    tmp_db()
    stdio_gmail_answering(EXPIRED_TOKEN_REPLY)
    run_tracking()
    out = capsys.readouterr().out
    assert "invalid_grant" in out and "gmail_oauth.py" in out


def test_limit_counts_only_emails_not_yet_tracked(monkeypatch, tmp_db):
    conn = tmp_db()
    tracked_at = NOW - timedelta(hours=1)
    tracked = [(f"old{i}", f"Old reply {i}", "Acme <no-reply@acme.com>", _rfc(tracked_at)) for i in range(3)]
    for email_id, subject, _, _ in tracked:
        store_tracking_email({"email_id": email_id, "job_url": "noise://", "subject": subject,
                              "received_at": tracked_at.isoformat(), "classification": "noise"}, conn)
    new = [("new1", "Update one", "Acme <no-reply@acme.com>", _rfc(NOW - timedelta(days=2))),
           ("new2", "Update two", "Acme <no-reply@acme.com>", _rfc(NOW - timedelta(days=2)))]
    FakeGmailServer(_search_reply(*tracked, *new), READ_REPLY).install(monkeypatch)
    FakeLLM(monkeypatch, {"Update one": _verdict("noise"), "Update two": _verdict("noise")})
    run_tracking(limit=2)
    stored = {r[0] for r in conn.execute("SELECT email_id FROM tracking_emails").fetchall()}
    assert {"new1", "new2"} <= stored
