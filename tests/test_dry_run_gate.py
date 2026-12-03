"""The --dry-run submit gate must block submits in every tab, including ones opened later.

Runs against a real headless Chrome for Testing (skipped when the binary is
missing). Chrome is launched with the same --remote-allow-origins value as
chrome.launch_chrome. The claude CLI subprocess is faked by an agent that
opens its own tab over CDP and clicks Submit, the way Playwright MCP does.
"""
from __future__ import annotations

import json
import socket
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
import yaml

CFT_BIN = Path.home() / ".applypilot" / "chrome-for-testing" / "chrome-linux64" / "chrome"
PRODUCTION_ALLOW_ORIGINS = "--remote-allow-origins=http://localhost"
CHROME_START_TIMEOUT_S = 15.0
CDP_TIMEOUT_S = 10.0
PAGE_LOAD_TIMEOUT_S = 10.0
SUBMIT_SETTLE_S = 0.5

UNSUBMITTED_TITLE = "form"
SUBMITTED_TITLE = "submitted"
FORM_HTML = (
    f"<title>{UNSUBMITTED_TITLE}</title>"
    f"<form onsubmit=\"document.title='{SUBMITTED_TITLE}';return false\">"
    "<button type=submit>Submit application</button></form>"
)
FORM_URL = "data:text/html," + urllib.parse.quote(FORM_HTML)
CLICK_SUBMIT_JS = "document.querySelector('button').click()"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Cdp:
    """Minimal browser-level CDP client standing in for Playwright MCP."""

    def __init__(self, port: int):
        import websocket

        info = json.loads(urllib.request.urlopen(
            f"http://localhost:{port}/json/version", timeout=CDP_TIMEOUT_S).read())
        self._ws = websocket.create_connection(
            info["webSocketDebuggerUrl"], timeout=CDP_TIMEOUT_S, suppress_origin=True)
        self._id = 0

    def call(self, method: str, params: dict | None = None, session: str | None = None) -> dict:
        self._id += 1
        msg = {"id": self._id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self._ws.send(json.dumps(msg))
        while True:
            resp = json.loads(self._ws.recv())
            if resp.get("id") == self._id:
                if "error" in resp:
                    raise RuntimeError(f"{method}: {resp['error']}")
                return resp["result"]

    def attach(self, target_id: str) -> str:
        return self.call("Target.attachToTarget",
                         {"targetId": target_id, "flatten": True})["sessionId"]

    def evaluate(self, session: str, expression: str):
        return self.call("Runtime.evaluate", {"expression": expression},
                         session)["result"].get("value")

    def page_targets(self) -> list[str]:
        return [t["targetId"] for t in self.call("Target.getTargets")["targetInfos"]
                if t["type"] == "page"]

    def close(self) -> None:
        self._ws.close()


def _wait_for_form(cdp: _Cdp, session: str) -> None:
    deadline = time.time() + PAGE_LOAD_TIMEOUT_S
    while time.time() < deadline:
        try:
            if cdp.evaluate(session, "!!document.querySelector('form') && document.readyState") == "complete":
                return
        except RuntimeError:
            pass  # no execution context while the page is still committing
        time.sleep(0.1)
    raise AssertionError("form page did not load")


def _title_after_clicking_submit(cdp: _Cdp, target_id: str) -> str:
    session = cdp.attach(target_id)
    _wait_for_form(cdp, session)
    cdp.evaluate(session, CLICK_SUBMIT_JS)
    time.sleep(SUBMIT_SETTLE_S)
    return cdp.evaluate(session, "document.title")


def _open_form_tab(cdp: _Cdp) -> str:
    return cdp.call("Target.createTarget", {"url": FORM_URL})["targetId"]


@pytest.fixture
def chrome_port(tmp_path):
    if not CFT_BIN.exists():
        pytest.skip(f"Chrome for Testing not installed at {CFT_BIN}")
    port = _free_port()
    proc = subprocess.Popen(
        [str(CFT_BIN), "--headless=new", f"--user-data-dir={tmp_path / 'profile'}",
         f"--remote-debugging-port={port}", PRODUCTION_ALLOW_ORIGINS,
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + CHROME_START_TIMEOUT_S
        while True:
            try:
                urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=1)
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.1)
        yield port
    finally:
        proc.kill()
        proc.wait()


@pytest.fixture
def cdp(chrome_port):
    client = _Cdp(chrome_port)
    yield client
    client.close()


def test_submit_goes_through_without_the_gate(cdp):
    assert _title_after_clicking_submit(cdp, _open_form_tab(cdp)) == SUBMITTED_TITLE


def test_gate_blocks_submit_in_a_tab_opened_after_it_started(chrome_port, cdp):
    from applypilot.apply.chrome import DryRunGate

    with DryRunGate(chrome_port):
        title = _title_after_clicking_submit(cdp, _open_form_tab(cdp))

    assert title == UNSUBMITTED_TITLE


def test_gate_blocks_submit_in_an_existing_tab_after_it_navigates(chrome_port, cdp):
    from applypilot.apply.chrome import DryRunGate

    existing = cdp.page_targets()[0]
    with DryRunGate(chrome_port):
        cdp.call("Page.navigate", {"url": FORM_URL}, cdp.attach(existing))
        title = _title_after_clicking_submit(cdp, existing)

    assert title == UNSUBMITTED_TITLE


def test_gate_blocks_submit_in_a_popup_the_page_opens(chrome_port, cdp):
    from applypilot.apply.chrome import DryRunGate

    opener = cdp.page_targets()[0]
    with DryRunGate(chrome_port):
        before = set(cdp.page_targets())
        cdp.call("Runtime.evaluate", {
            # Fill the popup's DOM directly: document.write would call
            # document.open, which erases every listener, the gate's included.
            "expression": ("const d = window.open('about:blank').document;"
                           f"d.documentElement.innerHTML = {json.dumps(FORM_HTML)}"),
            "userGesture": True,
        }, cdp.attach(opener))
        (popup,) = set(cdp.page_targets()) - before
        title = _title_after_clicking_submit(cdp, popup)

    assert title == UNSUBMITTED_TITLE


def test_submits_go_through_again_after_the_gate_closes(chrome_port, cdp):
    from applypilot.apply.chrome import DryRunGate

    with DryRunGate(chrome_port):
        pass

    assert _title_after_clicking_submit(cdp, _open_form_tab(cdp)) == SUBMITTED_TITLE


def test_gate_start_raises_when_chrome_is_unreachable():
    from applypilot.apply.chrome import DryRunGate, DryRunGateError

    with pytest.raises(DryRunGateError):
        DryRunGate(_free_port()).start()


_PROFILE = {
    "personal": {
        "full_name": "Test User", "preferred_name": "Test", "email": "test@example.com",
        "phone": "555-000-0000", "address": "1 Main St", "city": "Seattle",
        "province_state": "WA", "country": "USA", "postal_code": "98101",
    },
    "work_authorization": {"legally_authorized": True, "needs_sponsorship": False,
                           "citizenships": ["United States"]},
    "availability": {"earliest_start_date": "Immediately"},
    "compensation": {"salary_expectation": "150000", "salary_currency": "USD"},
    "experience": {"years_of_experience_total": "1", "current_job_title": "Software Engineer"},
    "eeo_voluntary": {}, "skills_boundary": {}, "resume_facts": {},
    "site_credentials": {}, "files": {},
}
_SEARCH = {"location": {"primary": "Seattle", "accept_patterns": ["Seattle"]}}
_DRY_RUN_OK = json.dumps({"type": "assistant", "message": {"content": [
    {"type": "text", "text": "RESULT:DRY_RUN_OK"}]}}) + "\n"


class _FakeStdin:
    def write(self, _data: str) -> None:
        pass

    def close(self) -> None:
        pass


class _AgentThatClicksSubmit:
    """Stands in for `claude -p`: opens its own tab and clicks Submit, like a model ignoring the prompt."""

    pid = 999_999
    returncode = 0
    titles: list[str] = []

    def __init__(self, port: int):
        cdp = _Cdp(port)
        try:
            self.titles.append(_title_after_clicking_submit(cdp, _open_form_tab(cdp)))
        finally:
            cdp.close()
        self.stdin = _FakeStdin()
        self.stdout = iter([_DRY_RUN_OK])

    def wait(self, timeout=None) -> int:
        return 0

    def poll(self) -> int:
        return 0


def _fake_claude(monkeypatch, port: int) -> None:
    from applypilot.apply import launcher

    real_popen = launcher.subprocess.Popen

    def popen(cmd, *args, **kwargs):
        if cmd[0] == "claude":
            return _AgentThatClicksSubmit(port)
        return real_popen(cmd, *args, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "Popen", popen)


@pytest.fixture
def run_job_env(tmp_db, seed_job, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import launcher
    from applypilot.apply.dashboard import init_worker

    conn = tmp_db()
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(_PROFILE), encoding="utf-8")
    search_path = tmp_path / "searches.yaml"
    search_path.write_text(yaml.safe_dump(_SEARCH), encoding="utf-8")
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
    init_worker(0)
    return seed_job(conn, tailored_resume_path=str(resume_txt),
                    cover_letter_path=None, state="ready_to_apply")


def test_dry_run_blocks_submit_in_the_tab_the_agent_opens(run_job_env, chrome_port, monkeypatch):
    from applypilot.apply import launcher

    _AgentThatClicksSubmit.titles = []
    _fake_claude(monkeypatch, chrome_port)

    result, _, _ = launcher.run_job(run_job_env, port=chrome_port, dry_run=True)

    assert result == launcher.DRY_RUN_RESULT
    assert _AgentThatClicksSubmit.titles == [UNSUBMITTED_TITLE]


def test_dry_run_raises_instead_of_running_unguarded_when_gate_cannot_start(
        run_job_env, monkeypatch):
    from applypilot.apply import launcher
    from applypilot.apply.chrome import DryRunGateError

    monkeypatch.setattr(launcher, "_reset_browser_tabs", lambda port: None)
    _fake_claude(monkeypatch, _free_port())

    with pytest.raises(DryRunGateError):
        launcher.run_job(run_job_env, port=_free_port(), dry_run=True)
