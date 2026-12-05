"""The apply worker loop separates account faults, dry runs, skips and stops from job failures.

The claude CLI subprocess, Chrome and the CDP dry-run gate are the external
boundaries and are faked; the launcher, orchestrator, dashboard and DB run
for real.
"""
from __future__ import annotations

import json
import threading

import pytest
import yaml

LOOP_TIMEOUT_S = 10
STOP_AFTER_S = 0.3
FAST_WAIT_POLL_S = 0.05

# Shapes of the `result` message claude CLI 2.1.336 prints under
# --output-format stream-json (read from its bundled result schema).
USAGE_LIMIT_RESULT = {
    "type": "result", "subtype": "success", "is_error": True,
    "api_error_status": 429, "num_turns": 1,
    "result": "You've hit your limit · resets 3pm",
}
AUTH_FAILED_RESULT = {
    "type": "result", "subtype": "success", "is_error": True,
    "api_error_status": 401, "num_turns": 0,
    "result": "Invalid API key · Please run /login",
}
STARTUP_FAILED_RESULT = {
    "type": "result", "subtype": "error_during_execution", "is_error": True,
    "num_turns": 0, "errors": ["Session expired. Please run /login to sign in again."],
}
MAX_TURNS_RESULT = {
    "type": "result", "subtype": "error_max_turns", "is_error": True,
    "num_turns": 40, "errors": ["Reached maximum number of turns (40)"],
}
PAGE_TOO_BIG_RESULT = {
    "type": "result", "subtype": "success", "is_error": True,
    "api_error_status": 400, "api_error": "prompt_too_long", "num_turns": 12,
    "result": "Prompt is too long",
}
CLI_EXIT_ERROR = 1
KILLED_BY_SIGTERM = -15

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


def _text(text: str) -> str:
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "text", "text": text},
    ]}}) + "\n"


def _result(message: dict) -> str:
    return json.dumps(message) + "\n"


class _FakeStdin:
    def write(self, _data: str) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeClaude:
    """Stands in for one `claude -p` run: its stream-json lines and exit code."""

    pid = 999_999

    def __init__(self, lines: list[str], returncode: int = 0):
        self.lines = lines
        self.stdin = _FakeStdin()
        self.stdout = iter(lines)
        self.returncode = returncode

    def wait(self, timeout=None) -> int:
        return self.returncode

    def poll(self) -> int:
        return self.returncode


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


def _applied() -> _FakeClaude:
    return _FakeClaude([_text("Submitted.\nRESULT:APPLIED")])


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
    monkeypatch.setattr(result_handlers, "_MANUAL_LOG", tmp_path / "manual_actions.md")

    monkeypatch.setattr(chrome, "DryRunGate", _FakeDryRunGate)
    monkeypatch.setattr(chrome, "_get_real_user_agent", lambda: "Mozilla/5.0 test")
    monkeypatch.setattr(launcher, "_reset_browser_tabs", lambda port: None)
    monkeypatch.setattr(launcher, "_activate_agent_tab", lambda port, timeout=20.0: None)
    monkeypatch.setattr(launcher, "_refresh_gmail_token", lambda: False)
    monkeypatch.setattr(orchestrator, "probe_existing_chrome", lambda port, profile_dir: None)
    monkeypatch.setattr(orchestrator, "launch_chrome", lambda *a, **kw: _FakeChrome())
    monkeypatch.setattr(orchestrator, "cleanup_worker", lambda worker_id, proc: None)
    monkeypatch.setattr(orchestrator, "_WAIT_POLL_SECONDS", FAST_WAIT_POLL_S)

    monkeypatch.setattr(dashboard, "_events", [])
    dashboard.init_worker(0)

    def make_job(**overrides) -> dict:
        fields = {"tailored_resume_path": str(resume_txt),
                  "cover_letter_path": None, "state": "ready_to_apply"}
        fields.update(overrides)
        return seed_job(conn, **fields)

    def set_agent_runs(*runs: _FakeClaude) -> None:
        """Each `claude` launch gets the next run; launches past the last reuse it."""
        queue = list(runs)

        def popen(*_a, **_kw):
            run = queue.pop(0) if len(queue) > 1 else queue[0]
            return _FakeClaude(run.lines, run.returncode)

        monkeypatch.setattr(launcher.subprocess, "Popen", popen)

    def row(url: str):
        return conn.execute(
            "SELECT apply_status, apply_attempts, apply_error, agent_id, state "
            "FROM jobs WHERE url = ?", (url,),
        ).fetchone()

    yield {
        "conn": conn,
        "make_job": make_job,
        "set_agent_runs": set_agent_runs,
        "row": row,
    }

    launcher._stop_event.clear()
    launcher._skipped_this_run.clear()


def _run_worker(limit: int = 1, target_url: str | None = None, dry_run: bool = False,
                no_hitl: bool = True, continuous: bool = False) -> tuple[int, int]:
    """Run the worker loop in a thread; a loop that does not end is stopped and fails the test."""
    from applypilot.apply.launcher import _stop_event
    from applypilot.apply.orchestrator import _worker_loop_body

    outcome: list = []
    errors: list = []

    def body() -> None:
        try:
            outcome.append(_worker_loop_body(
                worker_id=0, limit=limit, target_url=target_url,
                min_score=0, max_score=None, max_age_days=None, headless=True,
                model="sonnet", dry_run=dry_run, fresh_sessions=False,
                applied=0, failed=0, continuous=continuous, jobs_done=0, empty_polls=0,
                port=9222, total_workers=1, no_hitl=no_hitl,
            ))
        except BaseException as exc:  # surfaced to the test below
            errors.append(exc)

    worker = threading.Thread(target=body, daemon=True)
    worker.start()
    worker.join(LOOP_TIMEOUT_S)
    if worker.is_alive():
        _stop_event.set()
        worker.join(LOOP_TIMEOUT_S)
        pytest.fail("worker loop did not end on its own")
    if errors:
        raise errors[0]
    return outcome[0]


# --- apply-core-1: a claude CLI fault is not a job failure -------------------

@pytest.mark.parametrize("message", [USAGE_LIMIT_RESULT, AUTH_FAILED_RESULT, STARTUP_FAILED_RESULT],
                         ids=["usage_limit", "auth_failed", "startup_failed"])
def test_cli_fault_leaves_every_queued_job_unattempted(apply_env, message):
    urls = [apply_env["make_job"](company=f"co{i}",
                                  application_url=f"https://jobs.example{i}.com/{i}")["url"]
            for i in range(3)]
    apply_env["set_agent_runs"](_FakeClaude([_result(message)], returncode=CLI_EXIT_ERROR))

    _run_worker(limit=3)

    rows = [apply_env["row"](url) for url in urls]
    assert [(r["apply_status"], r["apply_attempts"], r["state"]) for r in rows] == [
        (None, 0, "ready_to_apply")] * 3


def test_cli_fault_stops_the_run(apply_env):
    from applypilot.apply.launcher import _stop_event

    apply_env["make_job"]()
    apply_env["set_agent_runs"](_FakeClaude([_result(USAGE_LIMIT_RESULT)],
                                            returncode=CLI_EXIT_ERROR))

    _run_worker(limit=3)

    assert _stop_event.is_set()


def test_cli_exit_with_no_output_leaves_the_job_unattempted(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude(["Error: claude crashed\n"], returncode=CLI_EXIT_ERROR))

    _run_worker(target_url=url)

    assert apply_env["row"](url)["apply_attempts"] == 0


def test_claude_binary_that_cannot_start_leaves_the_job_unattempted(apply_env, monkeypatch):
    from applypilot.apply import launcher

    url = apply_env["make_job"]()["url"]

    def missing_binary(*_a, **_kw):
        raise FileNotFoundError(2, "No such file or directory", "claude")

    monkeypatch.setattr(launcher.subprocess, "Popen", missing_binary)

    _run_worker(target_url=url)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["apply_attempts"]) == (None, 0)


def test_agent_out_of_turns_counts_as_a_job_failure(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude(
        [_text("Filling the form."), _result(MAX_TURNS_RESULT)], returncode=CLI_EXIT_ERROR))

    _run_worker(target_url=url)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["apply_attempts"]) == ("failed", 1)


def test_page_too_big_for_the_model_counts_as_a_job_failure(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude(
        [_text("Reading the form."), _result(PAGE_TOO_BIG_RESULT)], returncode=CLI_EXIT_ERROR))

    _run_worker(target_url=url)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["apply_attempts"]) == ("failed", 1)


def test_run_continues_after_a_page_too_big_for_the_model(apply_env):
    urls = [apply_env["make_job"](company=f"co{i}",
                                  application_url=f"https://jobs.example{i}.com/{i}")["url"]
            for i in range(2)]
    apply_env["set_agent_runs"](
        _FakeClaude([_result(PAGE_TOO_BIG_RESULT)], returncode=CLI_EXIT_ERROR), _applied())

    _run_worker(limit=2)

    assert "applied" in [apply_env["row"](url)["apply_status"] for url in urls]


def test_agent_ending_without_result_line_counts_as_a_job_failure(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude([
        _text("Filled every field."),
        _result({"type": "result", "subtype": "success", "is_error": False,
                 "num_turns": 30, "result": "Filled every field."}),
    ]))

    _run_worker(target_url=url)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["apply_attempts"], row["apply_error"]) == (
        "failed", 1, "no_result_line")


def test_result_line_before_a_cli_error_is_honored(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude(
        [_text("Submitted.\nRESULT:APPLIED"), _result(USAGE_LIMIT_RESULT)],
        returncode=CLI_EXIT_ERROR))

    _run_worker(target_url=url)

    assert apply_env["row"](url)["apply_status"] == "applied"


def test_submission_described_before_a_cli_error_is_recorded_as_applied(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude(
        [_text("Clicked Submit. The page says: Thank you for applying!"),
         _result(USAGE_LIMIT_RESULT)],
        returncode=CLI_EXIT_ERROR))

    _run_worker(target_url=url)

    assert apply_env["row"](url)["apply_status"] == "applied"


# --- apply-core-2: a dry run never writes job state --------------------------

@pytest.mark.parametrize("agent_text", [
    "Submit did nothing.\nRESULT:FAILED:form_interaction_error",
    "RESULT:FAILED:captcha",
    "RESULT:EXPIRED",
    "RESULT:FAILED:login_required",
    "SCREENING_Q:Cumulative GPA|text|\n"
    "RESULT:NEEDS_HUMAN:screening_questions:https://boards.greenhouse.io/acme/jobs/1",
    "RESULT:NEEDS_HUMAN:otp_required:https://boards.greenhouse.io/acme/jobs/1",
    "Filled the form.",
], ids=["permanent_failure", "hitl_auto_route", "expired", "login_required",
        "screening_questions", "needs_human", "no_result_line"])
def test_dry_run_leaves_the_job_as_it_started(apply_env, agent_text):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text(agent_text)]))

    _run_worker(target_url=url, dry_run=True)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["apply_attempts"], row["agent_id"], row["state"]) == (
        None, 0, None, "ready_to_apply")


def test_dry_run_failure_is_not_counted_as_failed(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text("RESULT:FAILED:form_interaction_error")]))

    assert _run_worker(target_url=url, dry_run=True) == (0, 0)


def test_dry_run_reports_what_the_agent_found(apply_env):
    from applypilot.apply.dashboard import _events

    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text("RESULT:FAILED:form_interaction_error")]))

    _run_worker(target_url=url, dry_run=True)

    assert any("dry run" in event.lower() and "form_interaction_error" in event
               for event in _events)


# --- apply-core-3: a job skipped with Ctrl+C is not offered again ------------

def _killed() -> _FakeClaude:
    return _FakeClaude([_text("Opening the form.")], returncode=KILLED_BY_SIGTERM)


def test_skipped_job_is_passed_over_for_the_next_one(apply_env):
    first = apply_env["make_job"](fit_score=9, company="first",
                                  application_url="https://first.example.com/1")["url"]
    second = apply_env["make_job"](fit_score=8, company="second",
                                   application_url="https://second.example.com/2")["url"]
    apply_env["set_agent_runs"](_killed(), _applied())

    _run_worker(limit=1)

    assert (apply_env["row"](first)["apply_status"], apply_env["row"](second)["apply_status"]) == (
        None, "applied")


def test_skipped_job_keeps_its_attempts(apply_env):
    url = apply_env["make_job"](fit_score=9)["url"]
    apply_env["set_agent_runs"](_killed(), _applied())

    _run_worker(limit=1)

    assert apply_env["row"](url)["apply_attempts"] == 0


def test_skipping_the_url_target_ends_the_worker(apply_env):
    url = apply_env["make_job"]()["url"]
    apply_env["set_agent_runs"](_killed(), _applied())

    assert _run_worker(target_url=url) == (0, 0)
    assert apply_env["row"](url)["apply_status"] is None


def test_first_ctrl_c_skips_the_job():
    from applypilot.apply.orchestrator import is_stop_press

    assert not is_stop_press(last_press=None, now=5.0)


def test_second_ctrl_c_right_after_the_first_stops_the_run():
    from applypilot.apply.orchestrator import is_stop_press

    assert is_stop_press(last_press=100.0, now=101.0)


def test_ctrl_c_long_after_an_earlier_skip_skips_again():
    from applypilot.apply.orchestrator import is_stop_press

    assert not is_stop_press(last_press=100.0, now=1300.0)


# --- apply-core-4: stopping during a wait releases the job lock ----------------

GREENHOUSE_A = "https://boards.greenhouse.io/acme/jobs/1"
GREENHOUSE_B = "https://boards.greenhouse.io/other/jobs/2"
SCREENING_TEXT = (
    "SCREENING_Q:Cumulative GPA|text|\n"
    f"RESULT:NEEDS_HUMAN:screening_questions:{GREENHOUSE_A}"
)


@pytest.fixture
def user_took_over(monkeypatch):
    from applypilot.apply import launcher

    takeover = threading.Event()
    takeover.set()
    monkeypatch.setitem(launcher._takeover_events, 0, takeover)
    monkeypatch.setitem(launcher._handback_events, 0, threading.Event())


@pytest.fixture
def drained_qa_queue():
    from applypilot.apply import launcher

    yield
    while not launcher._qa_queue.empty():
        launcher._qa_queue.get_nowait()


def _stop_soon() -> None:
    from applypilot.apply.launcher import _stop_event

    threading.Timer(STOP_AFTER_S, _stop_event.set).start()


def test_stop_during_takeover_wait_releases_the_job(apply_env, user_took_over):
    url = apply_env["make_job"](company="acme", application_url=GREENHOUSE_A)["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text("Opening the form.")]))
    _stop_soon()

    _run_worker(limit=1)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["agent_id"]) == (None, None)


def test_stop_during_takeover_wait_frees_the_ats_lane(apply_env, user_took_over):
    from applypilot.apply import launcher

    paused = apply_env["make_job"](company="acme", fit_score=9, application_url=GREENHOUSE_A)["url"]
    other = apply_env["make_job"](company="other", fit_score=8, application_url=GREENHOUSE_B)["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text("Opening the form.")]))
    _stop_soon()
    _run_worker(limit=1)
    launcher._stop_event.clear()

    next_job = launcher.acquire_job(min_score=0, worker_id=1, exclude_urls=(paused,))

    assert next_job is not None and next_job["url"] == other


def test_stop_during_screening_question_wait_releases_the_job(apply_env, drained_qa_queue):
    url = apply_env["make_job"](company="acme", application_url=GREENHOUSE_A)["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text(SCREENING_TEXT)]))
    _stop_soon()

    _run_worker(limit=1, no_hitl=False)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["agent_id"]) == (None, None)


# --- apply-core-6: --url wins over resuming an interrupted job -----------------

LEFTOVER_CHROME_PID = 4321


@pytest.fixture
def leftover_chrome_with_interrupted_job(apply_env, monkeypatch):
    """Chrome from a killed run still answers on the worker port, holding job B."""
    from datetime import datetime, timezone

    from applypilot.apply import orchestrator

    monkeypatch.setattr(orchestrator, "probe_existing_chrome",
                        lambda port, profile_dir: LEFTOVER_CHROME_PID)
    return apply_env["make_job"](
        company="interrupted", application_url="https://interrupted.example.com/b",
        apply_status="in_progress", agent_id="worker-0",
        last_attempted_at=datetime.now(timezone.utc).isoformat(),
    )["url"]


def test_url_target_is_applied_instead_of_the_interrupted_job(
        apply_env, leftover_chrome_with_interrupted_job):
    target = apply_env["make_job"](company="target",
                                   application_url="https://target.example.com/x")["url"]
    apply_env["set_agent_runs"](_applied())

    _run_worker(target_url=target)

    assert apply_env["row"](target)["apply_status"] == "applied"


def test_interrupted_job_is_returned_to_the_queue_when_url_is_given(
        apply_env, leftover_chrome_with_interrupted_job):
    target = apply_env["make_job"](company="target",
                                   application_url="https://target.example.com/x")["url"]
    apply_env["set_agent_runs"](_applied())

    _run_worker(target_url=target)

    row = apply_env["row"](leftover_chrome_with_interrupted_job)
    assert (row["apply_status"], row["agent_id"]) == (None, None)


# --- web-config-cli-1: --limit is a hard cap; only --continuous keeps polling ---

@pytest.mark.parametrize("limit, workers, expected", [
    (2, 5, [1, 1]),
    (1, 5, [1]),
    (7, 3, [3, 2, 2]),
    (3, 3, [1, 1, 1]),
    (0, 3, [0, 0, 0]),
])
def test_limit_is_split_without_uncapped_workers(limit, workers, expected):
    from applypilot.apply.orchestrator import split_limit

    assert split_limit(limit, workers) == expected


def _two_open_jobs(apply_env) -> list[str]:
    return [apply_env["make_job"](company=f"co{i}",
                                  application_url=f"https://jobs.example{i}.com/{i}")["url"]
            for i in range(2)]


def test_worker_without_limit_drains_the_queue_and_exits(apply_env):
    _two_open_jobs(apply_env)
    apply_env["set_agent_runs"](_applied())

    assert _run_worker(limit=0, continuous=False) == (2, 0)


def test_continuous_worker_stops_at_its_limit(apply_env):
    urls = _two_open_jobs(apply_env)
    apply_env["set_agent_runs"](_applied())

    _run_worker(limit=1, continuous=True)

    assert sorted(apply_env["row"](url)["apply_status"] or "" for url in urls) == ["", "applied"]


# --- HITL-7: the popup no-hitl toggle also covers screening questions ----------

@pytest.fixture
def popup_no_hitl_on(monkeypatch):
    from applypilot.apply import launcher

    monkeypatch.setitem(launcher._worker_state, 0, {"no_hitl": True})


def test_screening_questions_park_the_job_when_popup_no_hitl_is_on(
        apply_env, popup_no_hitl_on, drained_qa_queue):
    url = apply_env["make_job"](company="acme", application_url=GREENHOUSE_A)["url"]
    apply_env["set_agent_runs"](_FakeClaude([_text(SCREENING_TEXT)]))

    _run_worker(limit=1, no_hitl=False)

    assert apply_env["row"](url)["apply_status"] == "needs_human"


def test_screening_questions_are_not_asked_in_the_terminal_when_popup_no_hitl_is_on(
        apply_env, popup_no_hitl_on, drained_qa_queue):
    from applypilot.apply.launcher import _qa_queue

    apply_env["make_job"](company="acme", application_url=GREENHOUSE_A)
    apply_env["set_agent_runs"](_FakeClaude([_text(SCREENING_TEXT)]))

    _run_worker(limit=1, no_hitl=False)

    assert _qa_queue.empty()
