import pytest

from applypilot.tracking import gmail_client

VENV_OAUTH_COMMAND = ".venv/bin/python scripts/gmail_oauth.py"


@pytest.fixture
def mcp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(gmail_client, "GMAIL_MCP_DIR", tmp_path)
    monkeypatch.setattr(gmail_client, "OAUTH_KEYS_PATH", tmp_path / "gcp-oauth.keys.json")
    return tmp_path


def test_missing_oauth_keys_hint_runs_the_script_with_the_project_venv(mcp_dir):
    ok, message = gmail_client.check_gmail_setup()

    assert not ok
    assert VENV_OAUTH_COMMAND in message
    assert "python3 scripts/gmail_oauth.py" not in message


def test_missing_token_hint_runs_the_script_with_the_project_venv(mcp_dir):
    (mcp_dir / "gcp-oauth.keys.json").write_text("{}", encoding="utf-8")

    ok, message = gmail_client.check_gmail_setup()

    assert not ok
    assert VENV_OAUTH_COMMAND in message
    assert "python3 scripts/gmail_oauth.py" not in message
