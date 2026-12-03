"""The temporary HITL listener (used when the per-worker server is down) only answers this machine.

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


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fallback_listener(monkeypatch):
    from applypilot.apply import hitl, launcher

    monkeypatch.setattr(launcher, "_worker_state", {})
    monkeypatch.setattr(hitl, "HITL_LISTEN_BASE_PORT", _free_port() - WORKER_ID)
    done = threading.Event()
    port = hitl._start_hitl_listener(WORKER_ID, done, JOB_HASH)
    yield port, done
    hitl._stop_hitl_listener(WORKER_ID)


def _request(port: int, method: str, host: str, origin: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": host}
    if origin:
        headers["Origin"] = origin
    conn.request(method, f"/api/done/{JOB_HASH}", headers=headers)
    resp = conn.getresponse()
    resp.read()
    conn.close()
    return resp


def test_done_from_the_banner_resumes_the_worker(fallback_listener):
    port, done = fallback_listener

    resp = _request(port, "POST", f"localhost:{port}", origin=PAGE_ORIGIN)

    assert resp.status == 200
    assert done.is_set()


def test_done_with_a_foreign_host_header_is_refused(fallback_listener):
    port, done = fallback_listener

    resp = _request(port, "POST", f"attacker.example:{port}", origin=PAGE_ORIGIN)

    assert resp.status == 403
    assert not done.is_set()


def test_preflight_with_a_foreign_host_header_is_refused(fallback_listener):
    port, _ = fallback_listener

    resp = _request(port, "OPTIONS", f"attacker.example:{port}", origin=PAGE_ORIGIN)

    assert resp.status == 403


def test_done_response_does_not_grant_every_origin(fallback_listener):
    port, _ = fallback_listener

    resp = _request(port, "POST", f"localhost:{port}", origin=PAGE_ORIGIN)

    assert resp.getheader("Access-Control-Allow-Origin") == PAGE_ORIGIN


def test_preflight_does_not_grant_every_origin(fallback_listener):
    port, _ = fallback_listener

    resp = _request(port, "OPTIONS", f"localhost:{port}", origin=PAGE_ORIGIN)

    assert resp.getheader("Access-Control-Allow-Origin") == PAGE_ORIGIN
