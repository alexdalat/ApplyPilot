"""Behavior of the HITL pause: banner placement, Done signal, resume context."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from applypilot.apply import hitl, human_review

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
