"""The temporary HITL listener (used when the per-worker server is down) only answers our own clients.

The listener runs for real on a free port; requests go over real HTTP.
"""
from __future__ import annotations

import http.client
import socket
import threading

import pytest

JOB_HASH = "abc123def456"
PAGE_ORIGIN = "https://boards.greenhouse.io"
WORKER_ID = 0
TOKEN_HEADER = "X-ApplyPilot-Token"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fallback_listener(monkeypatch, tmp_path):
    from applypilot import config
    from applypilot.apply import chrome, hitl, launcher

    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setattr(launcher, "_worker_state", {})
    monkeypatch.setattr(hitl, "HITL_LISTEN_BASE_PORT", _free_port() - WORKER_ID)
    done = threading.Event()
    port = hitl._start_hitl_listener(WORKER_ID, done, JOB_HASH)
    yield port, done, chrome.get_or_create_worker_api_token()
    hitl._stop_hitl_listener(WORKER_ID)


def _request(port: int, method: str, host: str, origin: str | None = None,
             token: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": host}
    if origin:
        headers["Origin"] = origin
    if token:
        headers[TOKEN_HEADER] = token
    conn.request(method, f"/api/done/{JOB_HASH}", headers=headers)
    resp = conn.getresponse()
    resp.read()
    conn.close()
    return resp


def test_done_from_the_done_watcher_resumes_the_worker(fallback_listener):
    port, done, token = fallback_listener

    resp = _request(port, "POST", f"localhost:{port}", token=token)

    assert resp.status == 200
    assert done.is_set()


def test_done_without_the_token_is_refused(fallback_listener):
    port, done, _ = fallback_listener

    resp = _request(port, "POST", f"localhost:{port}", token="wrong-token")

    assert resp.status == 401
    assert not done.is_set()


def test_done_from_a_web_page_is_refused_even_with_the_token(fallback_listener):
    port, done, token = fallback_listener

    resp = _request(port, "POST", f"localhost:{port}", origin=PAGE_ORIGIN, token=token)

    assert resp.status == 403
    assert not done.is_set()
    assert resp.getheader("Access-Control-Allow-Origin") is None


def test_done_with_a_foreign_host_header_is_refused(fallback_listener):
    port, done, token = fallback_listener

    resp = _request(port, "POST", f"attacker.example:{port}", token=token)

    assert resp.status == 403
    assert not done.is_set()


def test_preflight_from_a_web_page_is_not_approved(fallback_listener):
    port, _, _ = fallback_listener

    resp = _request(port, "OPTIONS", f"localhost:{port}", origin=PAGE_ORIGIN)

    assert resp.status != 200
    assert resp.getheader("Access-Control-Allow-Origin") is None
