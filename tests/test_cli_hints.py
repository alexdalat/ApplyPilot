import re

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from applypilot import cli, config

_APP_DIR_PATHS = (
    "ENV_PATH", "TAILORED_DIR", "RESUME_PDF_DIR", "COVER_LETTER_DIR", "TRACKING_DIR",
    "LOG_DIR", "CHROME_WORKER_DIR", "APPLY_WORKER_DIR", "SESSIONS_DIR", "FILES_DIR",
)
_WIDE = 400
_HINT = re.compile(r"applypilot ([a-z][\w-]*)((?: --[\w-]+)*)")


@pytest.fixture
def status_output(tmp_db, seed_job, tmp_path, monkeypatch):
    for name in _APP_DIR_PATHS:
        monkeypatch.setattr(config, name, tmp_path / getattr(config, name).name)
    monkeypatch.setattr(cli, "console", Console(width=_WIDE))
    conn = tmp_db()
    seed_job(conn, apply_category="needs_human", apply_status="needs_human")
    seed_job(conn, apply_category="blocked_technical", apply_status="failed", fit_score=10)

    result = CliRunner().invoke(cli.app, ["status"])
    assert result.exit_code == 0, result.output
    return result.output


def test_status_hints_name_existing_commands_and_options(status_output):
    commands = typer.main.get_command(cli.app).commands
    hints = _HINT.findall(status_output)
    assert hints, status_output

    for name, flags in hints:
        assert name in commands, f"status suggests unknown command `applypilot {name}`"
        options = {opt for param in commands[name].params for opt in param.opts}
        for flag in flags.split():
            assert flag in options, f"status suggests unknown option `applypilot {name} {flag}`"


def test_status_tells_how_to_retry_blocked_technical(status_output):
    assert "applypilot apply --reset-category blocked_technical" in status_output
