"""Behavior of the HITL pause: banner placement, Done signal, resume context."""
from __future__ import annotations

import hashlib
import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from applypilot.apply import hitl, human_review, launcher
from applypilot.database import get_connection

AGENT_TAB_URL = "https://boards.greenhouse.io/acme/jobs/1/step3"
APPLICATION_URL = "https://boards.greenhouse.io/acme/jobs/1"


class _StubCDP:
    """Chrome's DevTools HTTP endpoint, serving a fixed tab list."""

    def __init__(self, pages: list[dict]):
        self.pages = pages
        self.requests: list[str] = []
        stub = self

        class _Handler(BaseHTTPRequestHandler):
            def _reply(self):
                stub.requests.append(self.path)
                body = json.dumps(stub.pages if self.path == "/json" else {}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            do_GET = _reply
            do_PUT = _reply

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def banner_calls(monkeypatch):
    """Record banner injections instead of driving Chrome through Node."""
    calls: list[dict] = []

    def _record(port, job, server_port=0):
        calls.append(job)
        return True

    monkeypatch.setattr(human_review, "_inject_banner", _record)
    monkeypatch.setattr(hitl, "bring_to_foreground", lambda: None)
    return calls


def _page(tab_id: str, url: str) -> dict:
    return {"id": tab_id, "type": "page", "url": url}


def test_banner_keeps_the_agents_working_tab(banner_calls):
    cdp = _StubCDP([_page("agent", AGENT_TAB_URL), _page("blank", "about:blank")])
    try:
        hitl._inject_banner_for_worker(0, cdp.port, {"url": APPLICATION_URL},
                                       "captcha", 7380, navigate_url=APPLICATION_URL)
    finally:
        cdp.close()

    assert not [p for p in cdp.requests if p.startswith(("/json/new", "/json/close"))]
    assert "/json/activate/agent" in cdp.requests
    assert len(banner_calls) == 1


def test_banner_opens_the_job_when_no_page_is_loaded(banner_calls):
    cdp = _StubCDP([_page("blank", "about:blank")])
    try:
        hitl._inject_banner_for_worker(0, cdp.port, {"url": APPLICATION_URL},
                                       "captcha", 7380, navigate_url=APPLICATION_URL)
    finally:
        cdp.close()

    assert f"/json/new?{APPLICATION_URL}" in cdp.requests


# Binds HITL_LISTEN_BASE_PORT + this id (7475): run this file under the ports lock.
HITL_TEST_WORKER_ID = 95
ACTION_LOG_DELAY_S = 1.0
STATUS_POLL_S = 0.05


def _auth() -> dict:
    from applypilot.apply.chrome import WORKER_API_TOKEN_HEADER, get_or_create_worker_api_token
    return {WORKER_API_TOKEN_HEADER: get_or_create_worker_api_token()}


def _post(port: int, path: str, payload: dict | None = None) -> None:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload or {}).encode(),
        headers={"Content-Type": "application/json", **_auth()},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=2):
        pass


def _status(port: int) -> str:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/status", headers=_auth())
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.load(r)["status"]


@pytest.fixture
def paused_worker(tmp_db, seed_job, banner_calls, monkeypatch):
    """A worker with a parked job, its always-on server, and a recorded agent relaunch."""
    conn = tmp_db()
    job = seed_job(conn, apply_status="in_progress",
                   agent_id=f"worker-{HITL_TEST_WORKER_ID}")
    cdp = _StubCDP([_page("agent", AGENT_TAB_URL)])

    monkeypatch.setattr(human_review, "_start_done_watcher", lambda *a: None)
    monkeypatch.setattr(hitl, "_send_desktop_notification", lambda *a: None)
    stdin_r, stdin_w = os.pipe()
    monkeypatch.setattr(sys, "stdin", os.fdopen(stdin_r))

    relaunches: list[dict] = []

    def _agent(job, port, worker_id, model, dry_run, skip_tab_reset, extra_context):
        relaunches.append({"extra_context": extra_context})
        return "applied", 1000, []

    monkeypatch.setattr(launcher, "run_job", _agent)

    with launcher._worker_state_lock:
        launcher._worker_state[HITL_TEST_WORKER_ID] = {"status": "applying", "job": job}
    server_port = launcher._start_worker_listener(HITL_TEST_WORKER_ID)

    yield {"job": job, "cdp_port": cdp.port, "server_port": server_port,
           "relaunches": relaunches, "stdin_w": stdin_w}

    launcher._stop_worker_listener(HITL_TEST_WORKER_ID)
    cdp.close()
    # Unblock the stdin-fallback reader so it releases its lock.
    os.write(stdin_w, b"ignored\n")
    os.close(stdin_w)


def _run_hitl(paused, **kwargs):
    return hitl._run_hitl(
        HITL_TEST_WORKER_ID, paused["cdp_port"], paused["job"], "captcha",
        "Solve the CAPTCHA.", AGENT_TAB_URL, 5000, **kwargs)


def _user_clicks_done(paused, action_log, instructions: str | None = None) -> threading.Thread:
    """Click Done in the banner, then let content.js post its log a moment later.

    ``action_log`` is None (no post) or a callable building the payload when
    the user clicks, so its events carry timestamps from inside the pause.
    ``instructions`` is what the user typed into the banner before clicking.
    """
    port = paused["server_port"]
    job_hash = hashlib.sha256(paused["job"]["url"].encode()).hexdigest()[:12]

    def _user():
        while _status(port) != "waiting_human":
            time.sleep(STATUS_POLL_S)
        _post(port, f"/api/done/{job_hash}", {"instructions": instructions})
        if action_log is not None:
            time.sleep(ACTION_LOG_DELAY_S)
            _post(port, f"/api/action-log/{job_hash}", action_log())

    thread = threading.Thread(target=_user, daemon=True)
    thread.start()
    return thread


def test_resumed_agent_gets_action_log_posted_after_done(paused_worker):
    def action_log():
        return {"events": [{"type": "click", "t": time.time() * 1000, "text": "Submit-XYZ"}],
                "snapshots": {}}
    _user_clicks_done(paused_worker, action_log)

    assert _run_hitl(paused_worker) == ("applied", 1000, [])

    extra = paused_worker["relaunches"][0]["extra_context"]
    assert "USER ACTIONS DURING PAUSE" in extra
    assert "Submit-XYZ" in extra


def _job_row(paused):
    # _run_hitl closes this thread's cached connection, so open a fresh one.
    return tuple(get_connection().execute(
        "SELECT apply_status, state, needs_human_reason, agent_id FROM jobs WHERE url = ?",
        (paused["job"]["url"],),
    ).fetchone())


def test_no_hitl_toggle_parks_the_job_and_returns_none(paused_worker):
    _post(paused_worker["server_port"], "/api/no-hitl", {"enabled": True})

    assert _run_hitl(paused_worker) is None

    assert _job_row(paused_worker) == ("needs_human", "needs_human", "captcha", None)
    assert paused_worker["relaunches"] == []


def test_done_relocks_the_job_to_the_resuming_worker(paused_worker):
    _user_clicks_done(paused_worker, None)
    _run_hitl(paused_worker)

    assert _job_row(paused_worker) == (
        "in_progress", "applying", None, f"worker-{HITL_TEST_WORKER_ID}")


def test_resumes_without_context_when_no_action_log_arrives(paused_worker, monkeypatch):
    monkeypatch.setattr(hitl, "ACTION_LOG_WAIT_S", 0.2)
    _user_clicks_done(paused_worker, None)

    assert _run_hitl(paused_worker) == ("applied", 1000, [])
    assert paused_worker["relaunches"] == [{"extra_context": None}]


def test_instructions_typed_in_the_banner_reach_the_resumed_agent(paused_worker, monkeypatch):
    monkeypatch.setattr(hitl, "ACTION_LOG_WAIT_S", 0.2)
    _user_clicks_done(paused_worker, None, instructions="Use the Detroit address")

    _run_hitl(paused_worker)

    assert "Use the Detroit address" in paused_worker["relaunches"][0]["extra_context"]


def test_banner_instructions_come_before_the_action_log(paused_worker):
    def action_log():
        return {"events": [{"type": "click", "t": time.time() * 1000, "text": "Submit-XYZ"}],
                "snapshots": {}}
    _user_clicks_done(paused_worker, action_log, instructions="Skip the cover letter")

    _run_hitl(paused_worker)

    extra = paused_worker["relaunches"][0]["extra_context"]
    assert extra.index("Skip the cover letter") < extra.index("Submit-XYZ")


def test_banner_instructions_are_used_once(paused_worker, monkeypatch):
    monkeypatch.setattr(hitl, "ACTION_LOG_WAIT_S", 0.2)
    _user_clicks_done(paused_worker, None, instructions="Use the Detroit address")
    _run_hitl(paused_worker)

    _user_clicks_done(paused_worker, None)
    _run_hitl(paused_worker)

    assert paused_worker["relaunches"][1] == {"extra_context": None}


def test_a_second_done_for_the_same_pause_does_not_leave_instructions_behind(paused_worker, monkeypatch):
    # The CDP watcher and the extension relay both report Done for one click.
    monkeypatch.setattr(hitl, "ACTION_LOG_WAIT_S", 0.2)
    job_hash = hashlib.sha256(paused_worker["job"]["url"].encode()).hexdigest()[:12]
    _user_clicks_done(paused_worker, None, instructions="Use the Detroit address")
    _run_hitl(paused_worker)
    _post(paused_worker["server_port"], f"/api/done/{job_hash}",
          {"instructions": "Use the Detroit address"})

    _user_clicks_done(paused_worker, None)
    _run_hitl(paused_worker)

    assert paused_worker["relaunches"][1] == {"extra_context": None}


STDIN_RELEASE_WAIT_S = 3.0


def test_banner_done_frees_the_terminal_fallback_for_the_next_pause(paused_worker):
    _user_clicks_done(paused_worker, None)
    _run_hitl(paused_worker)

    assert hitl._stdin_fallback_lock.acquire(timeout=STDIN_RELEASE_WAIT_S)
    hitl._stdin_fallback_lock.release()


def test_terminal_line_typed_after_the_pause_is_left_for_the_next_reader(paused_worker):
    _user_clicks_done(paused_worker, None)
    _run_hitl(paused_worker)
    assert hitl._stdin_fallback_lock.acquire(timeout=STDIN_RELEASE_WAIT_S)
    hitl._stdin_fallback_lock.release()

    os.write(paused_worker["stdin_w"], b"done\n")

    readable, _, _ = select.select([sys.stdin], [], [], STDIN_RELEASE_WAIT_S)
    assert readable
    assert sys.stdin.readline() == "done\n"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to parse the banner script")
def test_banner_script_parses_when_text_has_newlines(tmp_path):
    script = tmp_path / "banner.js"
    script.write_text(human_review._build_banner_js(
        "abc123", "Engineer\nII", "Acme\r\nCorp", 9,
        "Human action required: x\n\nAgent detail: the form froze"))

    result = subprocess.run(["node", "--check", str(script)],
                            capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
