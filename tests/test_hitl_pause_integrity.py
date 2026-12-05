"""A HITL pause stays the paused worker's, and its resume leaves the worker in a sane state."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

import pytest

from applypilot.apply import hitl as hitl_module
from applypilot.apply import launcher
from applypilot.database import get_connection
from test_hitl_behavior import (  # noqa: F401  (fixtures)
    HITL_TEST_WORKER_ID,
    STATUS_POLL_S,
    _auth,
    _run_hitl,
    _status,
    banner_calls,
    paused_worker,
)

OTHER_WORKER = "worker-1"
WAIT_S = 10.0


@pytest.fixture
def paused(paused_worker):  # noqa: F811
    """The paused worker, with its job published the way the orchestrator does."""
    with launcher._worker_state_lock:
        launcher._worker_state[HITL_TEST_WORKER_ID]["job"] = paused_worker["job"]
    return paused_worker


def _job_hash(job: dict) -> str:
    return hashlib.sha256(job["url"].encode()).hexdigest()[:12]


def _wait_until_waiting(paused) -> None:
    deadline = time.time() + WAIT_S
    while _status(paused["server_port"]) != "waiting_human":
        assert time.time() < deadline, "the pause never started"
        time.sleep(STATUS_POLL_S)


def _post_raw(port: int, path: str, payload: dict) -> int:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **_auth()}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _row(url: str) -> tuple:
    return tuple(get_connection().execute(
        "SELECT apply_status, state, agent_id FROM jobs WHERE url = ?", (url,)).fetchone())


def test_resume_does_not_run_the_agent_when_another_worker_took_the_job(paused):
    job = paused["job"]

    def _user():
        _wait_until_waiting(paused)
        conn = get_connection()
        conn.execute("UPDATE jobs SET apply_status = 'in_progress', agent_id = ? WHERE url = ?",
                     (OTHER_WORKER, job["url"]))
        conn.commit()
        _post_raw(paused["server_port"], f"/api/done/{_job_hash(job)}", {})

    threading.Thread(target=_user, daemon=True).start()

    assert _run_hitl(paused) is None
    assert paused["relaunches"] == []
    assert _row(job["url"])[0::2] == ("in_progress", OTHER_WORKER)


def test_popup_reset_of_a_job_a_worker_is_paused_on_is_refused(paused):
    job = paused["job"]
    result: dict = {}

    def _user():
        _wait_until_waiting(paused)
        result["status"] = _post_raw(paused["server_port"], "/api/jobs/mark",
                                     {"url": job["url"], "action": "reset"})
        result["row"] = _row(job["url"])
        _post_raw(paused["server_port"], f"/api/done/{_job_hash(job)}", {})

    threading.Thread(target=_user, daemon=True).start()
    _run_hitl(paused)

    assert result["status"] == 409
    assert result["row"] == ("needs_human", "needs_human", None)


@pytest.fixture
def status_seen_by_resumed_agent(paused, monkeypatch):
    """The worker status the popup reads while the resumed agent runs."""
    seen: list[str] = []

    def _agent(job, port, worker_id, model, dry_run, skip_tab_reset, extra_context):
        seen.append(_status(paused["server_port"]))
        return "applied", 1000, []

    monkeypatch.setattr(launcher, "run_job", _agent)
    monkeypatch.setattr(hitl_module, "ACTION_LOG_WAIT_S", 0.2)
    return seen


def test_worker_shows_applying_while_the_agent_resumes_after_banner_done(
        paused, status_seen_by_resumed_agent):
    def _user():
        _wait_until_waiting(paused)
        _post_raw(paused["server_port"], f"/api/done/{_job_hash(paused['job'])}", {})

    threading.Thread(target=_user, daemon=True).start()
    _run_hitl(paused)

    assert status_seen_by_resumed_agent == ["applying"]


def test_worker_shows_applying_while_the_agent_resumes_after_terminal_done(
        paused, status_seen_by_resumed_agent):
    def _user():
        _wait_until_waiting(paused)
        os.write(paused["stdin_w"], b"done\n")

    threading.Thread(target=_user, daemon=True).start()
    _run_hitl(paused)

    assert status_seen_by_resumed_agent == ["applying"]


TERMINAL_SETTLE_S = 1.5
SCREENING_QUESTIONS = [{"question": "Years of Python?"}, {"question": "Middle initial?"}]


def _pause_in_background(paused) -> dict:
    outcome: dict = {}
    thread = threading.Thread(target=lambda: outcome.update(result=_run_hitl(paused)),
                              daemon=True)
    thread.start()
    _wait_until_waiting(paused)
    outcome["thread"] = thread
    return outcome


def _end_pause(paused, outcome: dict) -> None:
    _post_raw(paused["server_port"], f"/api/done/{_job_hash(paused['job'])}", {})
    outcome["thread"].join(WAIT_S)


def test_bare_enter_in_the_terminal_does_not_end_the_pause(paused):
    outcome = _pause_in_background(paused)

    os.write(paused["stdin_w"], b"\n")
    time.sleep(TERMINAL_SETTLE_S)

    assert _status(paused["server_port"]) == "waiting_human"
    _end_pause(paused, outcome)


def test_terminal_done_after_a_stray_enter_still_ends_the_pause(paused, monkeypatch):
    monkeypatch.setattr(hitl_module, "ACTION_LOG_WAIT_S", 0.2)
    outcome = _pause_in_background(paused)

    os.write(paused["stdin_w"], b"\n")
    time.sleep(TERMINAL_SETTLE_S)
    os.write(paused["stdin_w"], b"done\n")
    outcome["thread"].join(WAIT_S)

    assert outcome["result"] == ("applied", 1000, [])


def test_screening_answers_typed_during_another_workers_pause_reach_the_qa_prompt(paused):
    import io

    from rich.console import Console

    from applypilot.apply.orchestrator import _prompt_user_for_qa

    outcome = _pause_in_background(paused)
    answers: dict = {}
    qa = threading.Thread(target=lambda: answers.update(got=_prompt_user_for_qa(
        Console(file=io.StringIO()), 1, SCREENING_QUESTIONS)), daemon=True)
    qa.start()

    os.write(paused["stdin_w"], b"3\n")
    time.sleep(TERMINAL_SETTLE_S)
    os.write(paused["stdin_w"], b"d\n")
    qa.join(WAIT_S)
    time.sleep(TERMINAL_SETTLE_S)

    assert answers["got"] == ["3", "d"]
    assert _status(paused["server_port"]) == "waiting_human"
    _end_pause(paused, outcome)


class _FakeChrome:
    """A Chrome process handle: ``exit_code`` None means it is still running."""

    def __init__(self, pid: int, exit_code: int | None):
        self.pid = pid
        self.exit_code = exit_code

    def poll(self):
        return self.exit_code


CRASHED_PID, RELAUNCHED_PID = 1001, 1002
CRASH_CHECK_WAIT_S = 12.0  # the pause checks Chrome every 5 s


def test_second_pause_keeps_the_chrome_relaunched_during_the_first(paused, monkeypatch):
    from applypilot.apply import chrome

    monkeypatch.setattr(hitl_module, "ACTION_LOG_WAIT_S", 0.2)
    launches: list[int] = []

    def _launch_chrome(worker_id, **kwargs):
        launches.append(worker_id)
        return _FakeChrome(RELAUNCHED_PID, None)

    monkeypatch.setattr(hitl_module, "launch_chrome", _launch_chrome)
    crashed = _FakeChrome(CRASHED_PID, -9)

    def _done_after(check) -> None:
        def _user():
            _wait_until_waiting(paused)
            deadline = time.time() + CRASH_CHECK_WAIT_S
            while not check() and time.time() < deadline:
                time.sleep(STATUS_POLL_S)
            _post_raw(paused["server_port"], f"/api/done/{_job_hash(paused['job'])}", {})
        threading.Thread(target=_user, daemon=True).start()

    try:
        _done_after(lambda: launches)
        _run_hitl(paused, chrome_proc=crashed)
        _done_after(lambda: len(launches) > 1)
        _run_hitl(paused, chrome_proc=crashed)

        assert len(launches) == 1
    finally:
        with chrome._chrome_lock:
            chrome._chrome_procs.pop(HITL_TEST_WORKER_ID, None)


def test_banner_opens_the_job_when_only_the_worker_homepage_is_loaded(banner_calls):  # noqa: F811
    from applypilot.apply.chrome import HITL_LISTEN_BASE_PORT
    from test_hitl_behavior import APPLICATION_URL, _page, _StubCDP

    homepage = f"http://localhost:{HITL_LISTEN_BASE_PORT + HITL_TEST_WORKER_ID}/"
    cdp = _StubCDP([_page("home", homepage)])
    try:
        hitl_module._inject_banner_for_worker(HITL_TEST_WORKER_ID, cdp.port,
                                              {"url": APPLICATION_URL}, "captcha",
                                              navigate_url=APPLICATION_URL)
    finally:
        cdp.close()

    assert f"/json/new?{APPLICATION_URL}" in cdp.requests
