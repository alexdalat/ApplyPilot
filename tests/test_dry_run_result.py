"""`applypilot apply --dry-run` must never record the job as applied.

The claude CLI subprocess, Chrome and CDP are the external boundaries and are
faked; the launcher, orchestrator, DB and successful-path memo run for real.
"""
from __future__ import annotations

import json
import threading

import pytest
import yaml

ATS_SLUG = "greenhouse"
QA_LINE = "QA:Are you legally authorized to work in the US?|Yes|radio"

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
    """stream-json lines the claude CLI prints: one tool call, then the texts."""
    lines = [json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__playwright__browser_navigate",
         "input": {"url": "https://boards.greenhouse.io/acme/jobs/1"}},
    ]}})]
    for text in texts:
        lines.append(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": text},
        ]}}))
    return [line + "\n" for line in lines]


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


class _FakeDryRunGate:
    """Stands in for the CDP submit gate, which needs a real Chrome."""

    def __init__(self, port: int):
        self.failed = threading.Event()
        self.failure = None

    def start(self) -> "_FakeDryRunGate":
        return self

    def close(self) -> None:
        pass


@pytest.fixture
def apply_env(tmp_db, seed_job, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import chrome, launcher, orchestrator, successful_paths
    from applypilot.apply.dashboard import init_worker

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
    paths_dir = tmp_path / "successful_paths"

    monkeypatch.setattr(config, "PROFILE_PATH", profile_path)
    monkeypatch.setattr(config, "SEARCH_CONFIG_PATH", search_path)
    monkeypatch.setattr(config, "LOG_DIR", log_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", resume_pdf_dir)
    monkeypatch.setattr(config, "APPLY_WORKER_DIR", tmp_path / "apply-workers")
    monkeypatch.setattr(config, "CHROME_WORKER_DIR", tmp_path / "chrome-workers")
    monkeypatch.setattr(config, "SESSIONS_DIR", tmp_path / "chrome-sessions")
    monkeypatch.setattr(successful_paths, "PATHS_DIR", paths_dir)

    monkeypatch.setattr(chrome, "DryRunGate", _FakeDryRunGate)
    monkeypatch.setattr(chrome, "_get_real_user_agent", lambda: "Mozilla/5.0 test")
    monkeypatch.setattr(launcher, "_reset_browser_tabs", lambda port: None)
    monkeypatch.setattr(launcher, "_activate_agent_tab", lambda port, timeout=20.0: None)
    monkeypatch.setattr(launcher, "_refresh_gmail_token", lambda: False)
    monkeypatch.setattr(orchestrator, "probe_existing_chrome", lambda port, profile_dir: None)
    monkeypatch.setattr(orchestrator, "launch_chrome", lambda *a, **kw: _FakeChrome())
    monkeypatch.setattr(orchestrator, "cleanup_worker", lambda worker_id, proc: None)

    job = seed_job(conn, tailored_resume_path=str(resume_txt),
                   cover_letter_path=None, state="ready_to_apply")
    init_worker(0)

    def set_agent_output(*texts: str) -> None:
        lines = _stream(*texts)
        monkeypatch.setattr(launcher.subprocess, "Popen",
                            lambda *a, **kw: _FakeClaude(lines))

    return {
        "conn": conn,
        "job": job,
        "memo": paths_dir / f"{ATS_SLUG}.json",
        "set_agent_output": set_agent_output,
    }


def _run_worker(job_url: str, dry_run: bool) -> tuple[int, int]:
    from applypilot.apply.orchestrator import _worker_loop_body
    return _worker_loop_body(
        worker_id=0, limit=1, target_url=job_url,
        min_score=0, max_score=None, max_age_days=None, headless=True,
        model="sonnet", dry_run=dry_run, fresh_sessions=False,
        applied=0, failed=0, continuous=False, jobs_done=0, empty_polls=0,
        port=9222, total_workers=1, no_hitl=True,
    )


def _job_row(conn, url: str):
    return conn.execute(
        "SELECT apply_status, applied_at, state FROM jobs WHERE url = ?", (url,)
    ).fetchone()


def _qa_outcomes(conn, url: str) -> list[str]:
    rows = conn.execute(
        "SELECT outcome FROM qa_knowledge WHERE job_url = ?", (url,)
    ).fetchall()
    return [r["outcome"] for r in rows]


def test_dry_run_prompt_asks_for_dry_run_result_line(apply_env):
    from applypilot.apply.prompt import build_prompt

    prompt = build_prompt(job=apply_env["job"], tailored_resume="resume",
                          dry_run=True)

    assert "RESULT:DRY_RUN_OK" in prompt


def test_dry_run_ok_leaves_job_unapplied_and_ready(apply_env):
    url = apply_env["job"]["url"]
    apply_env["set_agent_output"]("Form filled, not submitted.\nRESULT:DRY_RUN_OK")

    _run_worker(url, dry_run=True)

    row = _job_row(apply_env["conn"], url)
    assert row["apply_status"] is None
    assert row["applied_at"] is None
    assert row["state"] == "ready_to_apply"


def test_dry_run_does_not_count_toward_applied_or_failed(apply_env):
    apply_env["set_agent_output"]("RESULT:DRY_RUN_OK")

    assert _run_worker(apply_env["job"]["url"], dry_run=True) == (0, 0)


def test_dry_run_job_can_still_be_acquired_for_a_real_apply(apply_env):
    from applypilot.apply.launcher import acquire_job

    url = apply_env["job"]["url"]
    apply_env["set_agent_output"]("RESULT:APPLIED (dry run)")
    _run_worker(url, dry_run=True)

    acquired = acquire_job(target_url=url, worker_id=0)

    assert acquired is not None
    assert acquired["url"] == url


def test_dry_run_with_literal_applied_line_is_not_recorded_as_applied(apply_env):
    url = apply_env["job"]["url"]
    apply_env["set_agent_output"]("RESULT:APPLIED (dry run, not submitted)")

    _run_worker(url, dry_run=True)

    row = _job_row(apply_env["conn"], url)
    assert row["apply_status"] is None
    assert row["state"] == "ready_to_apply"


def test_dry_run_with_inferred_submission_is_not_recorded_as_applied(apply_env):
    url = apply_env["job"]["url"]
    apply_env["set_agent_output"]("Thank you for applying! Everything looks good.")

    _run_worker(url, dry_run=True)

    row = _job_row(apply_env["conn"], url)
    assert row["apply_status"] is None
    assert row["state"] == "ready_to_apply"


def test_dry_run_returns_dry_run_result_for_literal_applied_line(apply_env):
    from applypilot.apply.launcher import DRY_RUN_RESULT, run_job

    apply_env["set_agent_output"]("RESULT:APPLIED (dry run)")

    status, _, _ = run_job(apply_env["job"], port=9222, worker_id=0, dry_run=True)

    assert status == DRY_RUN_RESULT


def test_dry_run_does_not_write_successful_path_memo(apply_env):
    from applypilot.apply.launcher import run_job

    apply_env["set_agent_output"]("RESULT:APPLIED (dry run)")

    run_job(apply_env["job"], port=9222, worker_id=0, dry_run=True)

    assert not apply_env["memo"].exists()


def test_dry_run_leaves_qa_outcomes_unknown(apply_env):
    from applypilot.apply.launcher import run_job

    url = apply_env["job"]["url"]
    apply_env["set_agent_output"](QA_LINE, "RESULT:APPLIED (dry run)")

    run_job(apply_env["job"], port=9222, worker_id=0, dry_run=True)

    assert _qa_outcomes(apply_env["conn"], url) == ["unknown"]


def test_real_apply_is_recorded_as_applied_with_memo_and_accepted_qa(apply_env):
    url = apply_env["job"]["url"]
    apply_env["set_agent_output"](QA_LINE, "RESULT:APPLIED")

    assert _run_worker(url, dry_run=False) == (1, 0)

    row = _job_row(apply_env["conn"], url)
    assert row["apply_status"] == "applied"
    assert row["state"] == "applied"
    assert apply_env["memo"].exists()
    assert _qa_outcomes(apply_env["conn"], url) == ["accepted"]
