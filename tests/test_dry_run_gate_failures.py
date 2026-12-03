"""A dry run whose submit gate breaks must stop instead of continuing unguarded.

Chrome's DevTools endpoint is replaced by a minimal in-process CDP server so
a gate install failure or a dropped connection can be produced on demand.
The claude CLI is replaced by a real idle subprocess so run_job's process
handling runs for real.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import threading
import time

import pytest

from test_dry_run_gate import _PROFILE, _SEARCH

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_OP_TEXT = 0x1
_OP_CLOSE = 0x8
_REPLY_WAIT_S = 5.0
_RUN_JOB_DEADLINE_S = 20.0
_IDLE_AGENT = ["sh", "-c", "cat >/dev/null; sleep 60"]
_FAILING_METHOD = "Page.addScriptToEvaluateOnNewDocument"


class _FakeChrome:
    """Answers /json/version and one browser websocket like Chrome's DevTools."""

    def __init__(self):
        self._server = socket.socket()
        self._server.bind(("127.0.0.1", 0))
        self._server.listen()
        self.port = self._server.getsockname()[1]
        self._ws: socket.socket | None = None
        self._send_lock = threading.Lock()
        self.connected = threading.Event()
        self.failing_sessions: set[str] = set()
        self.received: list[dict] = []
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self) -> None:
        while True:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        request = b""
        while b"\r\n\r\n" not in request:
            request += conn.recv(4096)
        head = request.decode().split("\r\n")
        path = head[0].split(" ")[1]
        headers = dict(line.split(": ", 1) for line in head[1:] if ": " in line)
        if path == "/json/version":
            body = json.dumps({"webSocketDebuggerUrl":
                               f"ws://127.0.0.1:{self.port}/devtools/browser/fake"}).encode()
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            conn.close()
            return
        accept = base64.b64encode(hashlib.sha1(
            (headers["Sec-WebSocket-Key"] + _WS_GUID).encode()).digest()).decode()
        conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self._ws = conn
        self.connected.set()
        while True:
            msg = self._recv_frame(conn)
            if msg is None:
                return
            self._handle(json.loads(msg))

    @staticmethod
    def _recv_exact(conn: socket.socket, n: int) -> bytes | None:
        data = b""
        while len(data) < n:
            chunk = conn.recv(n - len(data))
            if not chunk:
                return None
            data += chunk
        return data

    def _recv_frame(self, conn: socket.socket) -> str | None:
        try:
            head = self._recv_exact(conn, 2)
        except OSError:
            return None
        if head is None:
            return None
        if head[0] & 0x0F == _OP_CLOSE:
            with self._send_lock:
                conn.sendall(struct.pack(">BB", 0x80 | _OP_CLOSE, 0))
            conn.close()
            return None
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._recv_exact(conn, 2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._recv_exact(conn, 8))[0]
        mask = self._recv_exact(conn, 4)
        payload = self._recv_exact(conn, length)
        return bytes(b ^ mask[i % 4] for i, b in enumerate(payload)).decode()

    def send(self, msg: dict) -> None:
        data = json.dumps(msg).encode()
        if len(data) < 126:
            header = struct.pack(">BB", 0x80 | _OP_TEXT, len(data))
        else:
            header = struct.pack(">BBQ", 0x80 | _OP_TEXT, 127, len(data))
        with self._send_lock:
            self._ws.sendall(header + data)

    def _handle(self, msg: dict) -> None:
        self.received.append(msg)
        reply = {"id": msg["id"]}
        if "sessionId" in msg:
            reply["sessionId"] = msg["sessionId"]
        if msg["method"] == _FAILING_METHOD and msg.get("sessionId") in self.failing_sessions:
            reply["error"] = {"code": -32000, "message": "install refused"}
        else:
            reply["result"] = {}
        self.send(reply)

    def open_tab(self, session_id: str, fail_install: bool = False) -> None:
        """Announce a new tab paused for the debugger, as Chrome does under autoAttach."""
        if fail_install:
            self.failing_sessions.add(session_id)
        self.send({"method": "Target.attachedToTarget", "params": {
            "sessionId": session_id, "waitingForDebugger": True,
            "targetInfo": {"targetId": session_id, "type": "page",
                           "url": "https://jobs.example.com/apply"}}})

    def drop_connection(self) -> None:
        self._ws.shutdown(socket.SHUT_RDWR)
        self._ws.close()

    def resumed(self, session_id: str) -> bool:
        return any(m["method"] == "Runtime.runIfWaitingForDebugger"
                   and m.get("sessionId") == session_id for m in self.received)

    def close(self) -> None:
        self._server.close()
        if self._ws is not None:
            self._ws.close()


@pytest.fixture
def fake_chrome():
    chrome = _FakeChrome()
    yield chrome
    chrome.close()


def _wait_for(predicate, timeout: float = _REPLY_WAIT_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_tab_whose_gate_cannot_be_installed_is_left_paused(fake_chrome):
    from applypilot.apply.chrome import DryRunGate

    gate = DryRunGate(fake_chrome.port).start()
    try:
        fake_chrome.open_tab("good")
        fake_chrome.open_tab("bad", fail_install=True)

        assert _wait_for(lambda: fake_chrome.resumed("good"))
        assert _wait_for(lambda: gate.failure is not None)
        assert not fake_chrome.resumed("bad")
    finally:
        gate.close()


def test_gate_failure_names_the_tab_it_could_not_gate(fake_chrome):
    from applypilot.apply.chrome import DryRunGate

    gate = DryRunGate(fake_chrome.port).start()
    try:
        fake_chrome.open_tab("bad", fail_install=True)

        assert _wait_for(lambda: gate.failure is not None)
        assert "jobs.example.com/apply" in gate.failure
    finally:
        gate.close()


def test_gate_reports_a_dropped_chrome_connection(fake_chrome):
    from applypilot.apply.chrome import DryRunGate

    gate = DryRunGate(fake_chrome.port).start()
    try:
        fake_chrome.drop_connection()

        assert _wait_for(lambda: gate.failure is not None)
    finally:
        gate.close()


def test_closing_the_gate_is_not_reported_as_a_failure(fake_chrome):
    from applypilot.apply.chrome import DryRunGate

    gate = DryRunGate(fake_chrome.port).start()
    gate.close()

    assert not _wait_for(lambda: gate.failure is not None, timeout=0.5)


@pytest.fixture
def run_job_env(tmp_db, seed_job, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import launcher
    from applypilot.apply.dashboard import init_worker

    conn = tmp_db()
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(_PROFILE), encoding="utf-8")
    search_path = tmp_path / "searches.yaml"
    search_path.write_text(json.dumps(_SEARCH), encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    resume_txt = tmp_path / "Test_User_SWE_abc.txt"
    resume_txt.write_text("Test User\nSoftware Engineer", encoding="utf-8")
    resume_pdf_dir = tmp_path / "resumes"
    resume_pdf_dir.mkdir()
    (resume_pdf_dir / "Test_User_SWE_abc.pdf").write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(config, "PROFILE_PATH", profile_path)
    monkeypatch.setattr(config, "SEARCH_CONFIG_PATH", search_path)
    monkeypatch.setattr(config, "LOG_DIR", log_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", resume_pdf_dir)
    monkeypatch.setattr(config, "APPLY_WORKER_DIR", tmp_path / "apply-workers")
    monkeypatch.setattr(launcher, "_refresh_gmail_token", lambda: False)
    monkeypatch.setattr(launcher, "_activate_agent_tab", lambda port, timeout=20.0: None)
    monkeypatch.setattr(launcher, "_reset_browser_tabs", lambda port: None)
    init_worker(0)
    return seed_job(conn, tailored_resume_path=str(resume_txt),
                    cover_letter_path=None, state="ready_to_apply")


def _idle_agent(monkeypatch, on_start) -> list[subprocess.Popen]:
    """Replace `claude` with a real process that never finishes; run ``on_start`` once it is up."""
    from applypilot.apply import launcher

    real_popen = launcher.subprocess.Popen
    started: list[subprocess.Popen] = []

    def popen(cmd, *args, **kwargs):
        if cmd[0] == "claude":
            proc = real_popen(_IDLE_AGENT, *args, **kwargs)
            started.append(proc)
            on_start()
            return proc
        return real_popen(cmd, *args, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    return started


def _run_job_in_thread(job, port):
    from applypilot.apply import launcher

    outcome: list = []
    worker = threading.Thread(
        target=lambda: outcome.append(launcher.run_job(job, port=port, dry_run=True)),
        daemon=True)
    worker.start()
    worker.join(_RUN_JOB_DEADLINE_S)
    return outcome


def _cleanup(agents: list[subprocess.Popen]) -> None:
    for proc in agents:
        if proc.poll() is None:
            os.killpg(proc.pid, 9)
            proc.wait()


def test_dry_run_ends_when_a_new_tab_cannot_be_gated(run_job_env, fake_chrome, monkeypatch):
    from applypilot.apply.launcher import DRY_RUN_GATE_FAILED

    agents = _idle_agent(monkeypatch, lambda: fake_chrome.open_tab("bad", fail_install=True))
    try:
        outcome = _run_job_in_thread(run_job_env, fake_chrome.port)

        assert outcome, "run_job kept the agent running after the gate failed"
        assert outcome[0][0] == f"failed:{DRY_RUN_GATE_FAILED}"
        assert agents[0].poll() is not None
    finally:
        _cleanup(agents)


def test_dry_run_ends_when_the_gate_loses_chrome(run_job_env, fake_chrome, monkeypatch):
    from applypilot.apply.launcher import DRY_RUN_GATE_FAILED

    agents = _idle_agent(monkeypatch, fake_chrome.drop_connection)
    try:
        outcome = _run_job_in_thread(run_job_env, fake_chrome.port)

        assert outcome, "run_job kept the agent running after the gate failed"
        assert outcome[0][0] == f"failed:{DRY_RUN_GATE_FAILED}"
        assert agents[0].poll() is not None
    finally:
        _cleanup(agents)


class _NoChrome:
    pid = 999_998


@pytest.fixture
def worker_env(run_job_env, tmp_db, seed_job, monkeypatch):
    from applypilot.apply import dashboard, launcher, orchestrator

    monkeypatch.setattr(orchestrator, "probe_existing_chrome", lambda port, profile_dir: None)
    monkeypatch.setattr(orchestrator, "launch_chrome", lambda *a, **kw: _NoChrome())
    monkeypatch.setattr(orchestrator, "cleanup_worker", lambda worker_id, proc: None)
    monkeypatch.setattr(dashboard, "_events", [])
    second = seed_job(tmp_db(), tailored_resume_path=run_job_env["tailored_resume_path"],
                      cover_letter_path=None, state="ready_to_apply",
                      application_url="https://jobs.lever.co/globex/2", company="globex")
    yield run_job_env, second
    launcher._stop_event.clear()


def _run_dry_worker(port: int, continuous: bool) -> list:
    from applypilot.apply.orchestrator import _worker_loop_body

    outcome: list = []
    worker = threading.Thread(target=lambda: outcome.append(_worker_loop_body(
        worker_id=0, limit=0 if continuous else 2, target_url=None,
        min_score=0, max_score=None, max_age_days=0, headless=True,
        model="sonnet", dry_run=True, fresh_sessions=False,
        applied=0, failed=0, continuous=continuous, jobs_done=0, empty_polls=0,
        port=port, total_workers=1, no_hitl=True,
    )), daemon=True)
    worker.start()
    worker.join(_RUN_JOB_DEADLINE_S)
    return outcome


def _attempted_jobs():
    from applypilot.database import get_connection

    return get_connection().execute(
        "SELECT apply_status, apply_attempts FROM jobs WHERE last_attempted_at IS NOT NULL"
    ).fetchall()


def test_gate_failure_mid_dry_run_returns_the_job_to_the_queue(worker_env, fake_chrome, monkeypatch):
    agents = _idle_agent(monkeypatch, fake_chrome.drop_connection)
    try:
        assert _run_dry_worker(fake_chrome.port, continuous=False)
    finally:
        _cleanup(agents)

    assert [tuple(r) for r in _attempted_jobs()] == [(None, 0)]


def test_gate_failure_mid_dry_run_stops_the_worker_before_the_next_job(worker_env, fake_chrome, monkeypatch):
    agents = _idle_agent(monkeypatch, fake_chrome.drop_connection)
    try:
        assert _run_dry_worker(fake_chrome.port, continuous=False)
    finally:
        _cleanup(agents)

    assert len(_attempted_jobs()) == 1


def _unreachable_cdp_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run_continuous_dry_worker_until_it_stops(port: int) -> list:
    from applypilot.apply import launcher

    outcome = _run_dry_worker(port, continuous=True)
    if not outcome:
        launcher._stop_event.set()
    return outcome


def test_continuous_dry_run_stops_when_the_gate_cannot_start(worker_env):
    outcome = _run_continuous_dry_worker_until_it_stops(_unreachable_cdp_port())

    assert outcome, "worker kept retrying a dry run whose gate cannot start"


def test_dry_run_whose_gate_cannot_start_leaves_the_job_untouched(worker_env):
    _run_continuous_dry_worker_until_it_stops(_unreachable_cdp_port())

    assert [tuple(r) for r in _attempted_jobs()] == [(None, 0)]
