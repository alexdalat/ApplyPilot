"""run_job and the worker loop survive odd job data, hung agents and infra faults.

The claude CLI subprocess and Chrome are the external boundaries and are
faked (or replaced by a real sleeping child process); the launcher,
orchestrator, dashboard and DB run for real.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time

import pytest
import yaml
from rich.console import Console

SLASHED_SITE = "HN: Vohuman / Agentastic"
SESSION_CAP_SECONDS = 1
HUNG_AGENT_SECONDS = 30

_PROFILE = {
    "personal": {
        "full_name": "Test User",
        "preferred_name": "Test",
        "email": "test@example.com",
        "phone": "555-000-0000",
        "address": "1 Main St",
        "city": "Seattle",
        "province_state": "WA",
        "country": "USA",
        "postal_code": "98101",
    },
    "work_authorization": {
        "legally_authorized": True,
        "needs_sponsorship": False,
        "citizenships": ["United States"],
    },
    "availability": {"earliest_start_date": "Immediately"},
    "compensation": {"salary_expectation": "150000", "salary_currency": "USD"},
    "experience": {
        "years_of_experience_total": "1",
        "current_job_title": "Software Engineer",
    },
    "eeo_voluntary": {},
    "skills_boundary": {},
    "resume_facts": {},
    "site_credentials": {},
    "files": {},
}

_SEARCH = {"location": {"primary": "Seattle", "accept_patterns": ["Seattle"]}}


def _stream(*texts: str) -> list[str]:
    """stream-json lines the claude CLI prints for assistant text blocks."""
    return [
        json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": text},
        ]}}) + "\n"
        for text in texts
    ]


class _FakeStdin:
    def write(self, _data: str) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeClaude:
    """Stands in for the `claude -p` subprocess."""

    pid = 999_999
    returncode = 0

    def __init__(self, lines: list[str]):
        self.stdin = _FakeStdin()
        self.stdout = iter(lines)

    def wait(self, timeout=None) -> int:
        return 0

    def poll(self) -> int:
        return 0


class _FakeChrome:
    pid = 999_998


@pytest.fixture
def apply_env(tmp_db, seed_job, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import (
        chrome, dashboard, launcher, orchestrator, result_handlers, successful_paths,
    )

    conn = tmp_db()

    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(_PROFILE), encoding="utf-8")
    search_path = tmp_path / "searches.yaml"
    search_path.write_text(yaml.safe_dump(_SEARCH), encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    resume_pdf_dir = tmp_path / "resumes"
    resume_pdf_dir.mkdir()
    tailored_dir = tmp_path / "tailored_resumes"
    tailored_dir.mkdir()
    resume_txt = tailored_dir / "Test_User_SWE_abc.txt"
    resume_txt.write_text("Test User\nSoftware Engineer", encoding="utf-8")
    (resume_pdf_dir / "Test_User_SWE_abc.pdf").write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(config, "PROFILE_PATH", profile_path)
    monkeypatch.setattr(config, "SEARCH_CONFIG_PATH", search_path)
    monkeypatch.setattr(config, "LOG_DIR", log_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", resume_pdf_dir)
    monkeypatch.setattr(config, "APPLY_WORKER_DIR", tmp_path / "apply-workers")
    monkeypatch.setattr(config, "CHROME_WORKER_DIR", tmp_path / "chrome-workers")
    monkeypatch.setattr(config, "SESSIONS_DIR", tmp_path / "chrome-sessions")
    monkeypatch.setattr(successful_paths, "PATHS_DIR", tmp_path / "successful_paths")
    monkeypatch.setattr(result_handlers, "_FAILED_LOG", log_dir / "failed_actions.log")

    monkeypatch.setattr(chrome, "_get_real_user_agent", lambda: "Mozilla/5.0 test")
    monkeypatch.setattr(launcher, "_reset_browser_tabs", lambda port: None)
    monkeypatch.setattr(launcher, "_activate_agent_tab", lambda port, timeout=20.0: None)
    monkeypatch.setattr(launcher, "_refresh_gmail_token", lambda: False)
    monkeypatch.setattr(orchestrator, "probe_existing_chrome", lambda port, profile_dir: None)
    monkeypatch.setattr(orchestrator, "launch_chrome", lambda *a, **kw: _FakeChrome())
    monkeypatch.setattr(orchestrator, "cleanup_worker", lambda worker_id, proc: None)

    monkeypatch.setattr(dashboard, "_events", [])
    dashboard.init_worker(0)

    def make_job(**overrides) -> dict:
        fields = {"tailored_resume_path": str(resume_txt),
                  "cover_letter_path": None, "state": "ready_to_apply"}
        fields.update(overrides)
        return seed_job(conn, **fields)

    def set_agent_output(*texts: str) -> None:
        lines = _stream(*texts)
        monkeypatch.setattr(launcher.subprocess, "Popen",
                            lambda *a, **kw: _FakeClaude(lines))

    yield {
        "conn": conn,
        "log_dir": log_dir,
        "make_job": make_job,
        "set_agent_output": set_agent_output,
    }

    launcher._stop_event.clear()


def _run_worker(job_url: str) -> tuple[int, int]:
    from applypilot.apply.orchestrator import _worker_loop_body
    return _worker_loop_body(
        worker_id=0, limit=1, target_url=job_url,
        min_score=0, max_score=None, max_age_days=None, headless=True,
        model="sonnet", dry_run=False, fresh_sessions=False,
        applied=0, failed=0, continuous=False, jobs_done=0, empty_polls=0,
        port=9222, total_workers=1, no_hitl=True,
    )


def _render_events() -> str:
    from applypilot.apply.dashboard import render_full
    console = Console(file=io.StringIO(), width=200, color_system=None)
    console.print(render_full())
    return console.file.getvalue()


# --- launcher-4: per-job log filename ---------------------------------------

def test_applied_job_with_slash_in_site_is_reported_applied(apply_env):
    from applypilot.apply.launcher import run_job

    job = apply_env["make_job"](site=SLASHED_SITE)
    apply_env["set_agent_output"]("Submitted.\nRESULT:APPLIED")

    status, _, _ = run_job(job, port=9222, worker_id=0)

    assert status == "applied"


def test_job_log_for_slash_site_is_written_directly_in_log_dir(apply_env):
    from applypilot.apply.launcher import run_job

    job = apply_env["make_job"](site=SLASHED_SITE)
    apply_env["set_agent_output"]("Submitted.\nRESULT:APPLIED")

    run_job(job, port=9222, worker_id=0)

    logs = list(apply_env["log_dir"].glob("claude_*.txt"))
    assert len(logs) == 1
    assert "RESULT:APPLIED" in logs[0].read_text(encoding="utf-8")


# --- launcher-5: wall-clock cap on one agent session ------------------------

def test_hung_agent_session_is_killed_and_reported_as_timeout(apply_env, monkeypatch):
    from applypilot import config
    from applypilot.apply import launcher

    real_popen = subprocess.Popen
    hung_cmd = [sys.executable, "-c", f"import time; time.sleep({HUNG_AGENT_SECONDS})"]
    monkeypatch.setattr(launcher.subprocess, "Popen",
                        lambda cmd, **kw: real_popen(hung_cmd, **kw))
    monkeypatch.setitem(config.DEFAULTS, "apply_session_timeout", SESSION_CAP_SECONDS)
    job = apply_env["make_job"]()

    started = time.monotonic()
    status, _, _ = launcher.run_job(job, port=9222, worker_id=0)

    assert status == "failed:timeout"
    assert time.monotonic() - started < HUNG_AGENT_SECONDS / 2


def test_timed_out_job_stays_retryable(apply_env, monkeypatch):
    from applypilot import config
    from applypilot.apply import launcher

    real_popen = subprocess.Popen
    hung_cmd = [sys.executable, "-c", f"import time; time.sleep({HUNG_AGENT_SECONDS})"]
    monkeypatch.setattr(launcher.subprocess, "Popen",
                        lambda cmd, **kw: real_popen(hung_cmd, **kw))
    monkeypatch.setitem(config.DEFAULTS, "apply_session_timeout", SESSION_CAP_SECONDS)
    url = apply_env["make_job"]()["url"]

    _run_worker(url)

    row = apply_env["conn"].execute(
        "SELECT apply_attempts, apply_error FROM jobs WHERE url = ?", (url,)
    ).fetchone()
    assert (row["apply_attempts"], row["apply_error"]) == (1, "timeout")


# --- chrome-prompt-6: untrusted text in dashboard events --------------------

def test_event_with_stray_closing_tag_renders_literally(apply_env):
    from applypilot.apply.dashboard import add_event

    add_event("[W0] FAILED (12s): upload blocked [/api/upload]")

    assert "upload blocked [/api/upload]" in _render_events()


def test_event_keeps_lowercase_bracketed_word_in_title(apply_env):
    from applypilot.apply.dashboard import add_event

    add_event("[W0] Starting: Engineer [remote] @ acme")

    assert "Engineer [remote] @ acme" in _render_events()


def test_event_marked_as_markup_is_styled_not_printed_raw(apply_env):
    from applypilot.apply.dashboard import add_event

    add_event("[bold magenta]All 2 active worker(s) waiting[/bold magenta]", markup=True)

    rendered = _render_events()
    assert "All 2 active worker(s) waiting" in rendered
    assert "[bold magenta]" not in rendered


def test_worker_row_shows_title_and_last_action_literally(apply_env):
    from applypilot.apply.dashboard import update_state

    update_state(0, job_title="Engineer [/x]", company="acme",
                 last_action="FAILED: blocked [/api]")

    rendered = _render_events()
    assert "Engineer [/x] @ acme" in rendered
    assert "FAILED: blocked [/api]" in rendered


def test_agent_failure_reason_with_markup_does_not_break_dashboard(apply_env):
    from applypilot.apply.launcher import run_job

    job = apply_env["make_job"]()
    apply_env["set_agent_output"]("RESULT:FAILED:blocked [/api/upload]")

    run_job(job, port=9222, worker_id=0)

    assert "FAILED" in _render_events()


# --- orchestrator-hitl-5: infra faults must not kill the job ----------------

@pytest.mark.parametrize("result", ["failed:browser_unavailable", "failed:page_error"])
def test_transient_infra_failures_are_not_permanent(result):
    from applypilot.apply.result_handlers import _is_permanent_failure

    assert _is_permanent_failure(result) is False


def test_credit_exhaustion_returns_running_job_to_the_queue_untouched(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_output"]("Error: Credit balance is too low")

    _run_worker(url)

    row = apply_env["conn"].execute(
        "SELECT apply_attempts, apply_status, state FROM jobs WHERE url = ?", (url,)
    ).fetchone()
    assert (row["apply_attempts"], row["apply_status"], row["state"]) == (0, None, "ready_to_apply")


def test_credit_exhaustion_stops_the_run(apply_env):
    from applypilot.apply.launcher import _stop_event

    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_output"]("Error: Credit balance is too low")

    _run_worker(url)

    assert _stop_event.is_set()


def test_browser_unavailable_spends_one_attempt(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_output"]("RESULT:FAILED:browser_unavailable")

    _run_worker(url)

    row = apply_env["conn"].execute(
        "SELECT apply_attempts FROM jobs WHERE url = ?", (url,)
    ).fetchone()
    assert row["apply_attempts"] == 1


def test_browser_unavailable_on_last_try_reaches_the_attempt_cap(apply_env):
    from applypilot import config

    cap = config.DEFAULTS["max_apply_attempts"]
    url = apply_env["make_job"](apply_attempts=cap - 1)["url"]
    apply_env["set_agent_output"]("RESULT:FAILED:browser_unavailable")

    _run_worker(url)

    row = apply_env["conn"].execute(
        "SELECT apply_attempts FROM jobs WHERE url = ?", (url,)
    ).fetchone()
    assert row["apply_attempts"] == cap
