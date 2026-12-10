"""An expired Gmail login fails tracking with one line naming the fix, and each run records login health for the dashboard."""

import json

import pytest

from applypilot.dashboard.logins import record_login
from applypilot.tracking import run_tracking
from applypilot.tracking.gmail_client import REPO_ROOT, GmailToolError, login_expired
from test_tracking_run import SEARCH_REPLY, FakeGmailServer

EXPIRED_REPLY = "Error: invalid_grant"
QUOTA_REPLY = "Error: Quota exceeded for quota metric 'Queries'"
REAUTH_COMMAND = f"cd {REPO_ROOT} && .venv/bin/python scripts/gmail_oauth.py"


def _login_file(tmp_path, service):
    return tmp_path / "web_data" / "logins" / f"{service}.json"


def _recorded(tmp_path, service):
    return json.loads(_login_file(tmp_path, service).read_text(encoding="utf-8"))


def test_invalid_grant_reply_is_an_expired_login():
    assert login_expired(GmailToolError(f"search_emails: {EXPIRED_REPLY}"))


def test_invalid_grant_inside_an_exception_group_is_an_expired_login():
    group = ExceptionGroup("unhandled errors in a TaskGroup", [RuntimeError("invalid_grant: Token has been expired or revoked.")])
    assert login_expired(group)


def test_other_gmail_errors_are_not_an_expired_login():
    assert not login_expired(GmailToolError(f"search_emails: {QUOTA_REPLY}"))
    assert not login_expired(ExceptionGroup("unhandled errors in a TaskGroup", [TimeoutError()]))


def test_expired_login_fails_the_run_with_one_line_naming_the_command(monkeypatch, tmp_db, capsys):
    tmp_db()
    FakeGmailServer(EXPIRED_REPLY, EXPIRED_REPLY).install(monkeypatch)
    result = run_tracking()
    lines = [line for line in capsys.readouterr().out.splitlines() if "gmail_oauth.py" in line]
    assert result["errors"] == 1
    assert len(lines) == 1
    assert "Gmail login expired" in lines[0] and REAUTH_COMMAND in lines[0]


def test_expired_login_is_recorded_for_the_dashboard(monkeypatch, tmp_db, tmp_path):
    tmp_db()
    FakeGmailServer(EXPIRED_REPLY, EXPIRED_REPLY).install(monkeypatch)
    run_tracking()
    assert _recorded(tmp_path, "gmail")["status"] == "expired"


def test_other_gmail_error_keeps_its_own_text_and_records_nothing(monkeypatch, tmp_db, tmp_path, capsys):
    tmp_db()
    FakeGmailServer(QUOTA_REPLY, QUOTA_REPLY).install(monkeypatch)
    result = run_tracking()
    out = capsys.readouterr().out
    assert result["errors"] == 1
    assert "Quota exceeded" in out and "login expired" not in out
    assert not _login_file(tmp_path, "gmail").exists()


def test_successful_fetch_records_the_login_as_ok(monkeypatch, tmp_db, tmp_path):
    tmp_db()
    rejection_only = SEARCH_REPLY.split("\n\n")[0]
    FakeGmailServer(rejection_only, EXPIRED_REPLY).install(monkeypatch)
    run_tracking(dry_run=True)
    assert _recorded(tmp_path, "gmail")["status"] == "ok"


def test_record_login_writes_status_and_utc_time(tmp_path):
    record_login("sheets", ok=False, data_dir=tmp_path)
    recorded = json.loads((tmp_path / "logins" / "sheets.json").read_text(encoding="utf-8"))
    assert recorded["status"] == "expired"
    assert recorded["at"].endswith("+00:00")


def test_record_login_refuses_an_unknown_service(tmp_path):
    with pytest.raises(ValueError):
        record_login("calendar", ok=True, data_dir=tmp_path)
