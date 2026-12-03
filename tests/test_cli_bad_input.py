import pytest
from rich.console import Console
from typer.testing import CliRunner

from applypilot import cli, config

_APP_DIR_PATHS = (
    "ENV_PATH", "TAILORED_DIR", "RESUME_PDF_DIR", "COVER_LETTER_DIR", "TRACKING_DIR",
    "LOG_DIR", "CHROME_WORKER_DIR", "APPLY_WORKER_DIR", "SESSIONS_DIR", "FILES_DIR",
)
_WIDE = 400


@pytest.fixture
def invoke(tmp_db, tmp_path, monkeypatch):
    for name in _APP_DIR_PATHS:
        monkeypatch.setattr(config, name, tmp_path / getattr(config, name).name)
    monkeypatch.setattr(cli, "console", Console(width=_WIDE))
    tmp_db()
    return lambda *args: CliRunner().invoke(cli.app, list(args))


def test_reset_category_of_submitted_work_reports_error_and_exits_nonzero(invoke):
    result = invoke("apply", "--reset-category", "applied")

    assert result.exit_code != 0
    assert "Cannot reset category 'applied'" in result.output


def test_clear_session_with_invalid_slug_reports_error_and_exits_nonzero(invoke):
    result = invoke("apply", "--clear-session", "../escape")

    assert result.exit_code != 0
    assert "invalid ATS session slug: '../escape'" in result.output
