"""The deployed extension reaches the worker API from a public job page.

Chrome's Local Network Access check stops a public page, and a content script
running in it, from fetching the loopback worker server. Chromium's
--ip-address-space-overrides switch makes a local test server count as a
public site, so these tests reproduce a real job board offline.

Runs Chrome for Testing with the extension as setup_worker_profile deploys
it (skipped when the binary is missing). The worker listener, the database
and the banner helpers are the real ones.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.request
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from websocket import WebSocketTimeoutException

from test_dry_run_gate import CFT_BIN, CHROME_START_TIMEOUT_S, _Cdp, _free_port

WORKER_ID = 94
JOB_PATH = "/jobs/4242"
JOB_PAGE = (b"<html><head><title>Software Engineer job - Apply</title></head>"
            b"<body><form><input name=email value=me@example.com></form></body></html>")
WAIT_S = 15.0
POLL_S = 0.1
EXTENSION_SETTLE_S = 2.0
LAUNCH_ATTEMPTS = 3
CUSTOM_INSTRUCTIONS = "Skip the cover letter field and submit"
BANNER_BUTTON_JS = ("Array.from(document.querySelectorAll('#__ap_banner_root button'))"
                    ".find(b => b.textContent.includes('{label}'))")

pytestmark = pytest.mark.skipif(not CFT_BIN.exists(),
                                reason=f"Chrome for Testing not installed at {CFT_BIN}")

PILL_JS = "document.getElementById('applypilot-capture-pill')"
SYNTHETIC_CLICK_SETTLE_S = 2.0


def _wait_for(check, what: str):
    deadline = time.time() + WAIT_S
    while time.time() < deadline:
        try:
            value = check()
        except RuntimeError:
            value = None  # no execution context while a page is committing
        if value:
            return value
        time.sleep(POLL_S)
    raise AssertionError(f"timed out waiting for {what}")


class _JobPage(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(JOB_PAGE)))
        self.end_headers()
        self.wfile.write(JOB_PAGE)

    def log_message(self, *args):
        pass


@pytest.fixture
def public_site():
    """A job page Chrome treats as a public internet site."""
    server = HTTPServer(("127.0.0.1", 0), _JobPage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


@pytest.fixture
def listener(tmp_db, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import launcher

    conn = tmp_db()
    monkeypatch.setattr(config, "CHROME_WORKER_DIR", tmp_path / "chrome-workers")
    port = launcher._start_worker_listener(WORKER_ID)
    yield {"port": port, "conn": conn, "state": launcher._worker_state[WORKER_ID]}
    launcher._stop_worker_listener(WORKER_ID)
    with launcher._worker_state_lock:
        launcher._worker_state.pop(WORKER_ID, None)


def _launch_chrome(tmp_path, site_port: int, extension_dir=None, cdp_port: int | None = None,
                   start_url: str = "about:blank") -> tuple[subprocess.Popen, int]:
    cdp_port = cdp_port or _free_port()
    cmd = [str(CFT_BIN), "--headless=new", f"--user-data-dir={tmp_path / 'profile'}",
           f"--remote-debugging-port={cdp_port}", "--remote-allow-origins=http://localhost",
           "--no-first-run", "--no-default-browser-check", "--deny-permission-prompts",
           f"--ip-address-space-overrides=127.0.0.1:{site_port}=public"]
    if extension_dir is not None:
        cmd.append(f"--load-extension={extension_dir}")
    proc = subprocess.Popen(cmd + [start_url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + CHROME_START_TIMEOUT_S
    while True:
        try:
            urllib.request.urlopen(f"http://localhost:{cdp_port}/json/version", timeout=1)
            return proc, cdp_port
        except OSError:
            if time.time() > deadline:
                proc.kill()
                raise
            time.sleep(POLL_S)


def _open_job_page(cdp: _Cdp, site_port: int) -> str:
    """Load the job page in the startup tab, the tab the extension tracks as the worker's."""
    target = _wait_for(lambda: cdp.page_targets(), "the startup tab")[0]
    session = cdp.attach(target)
    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{site_port}{JOB_PATH}"}, session)
    _wait_for(lambda: cdp.evaluate(session, "location.pathname === '/jobs/4242'"
                                            " && document.readyState === 'complete'"),
              "the job page")
    return session


def _stop_chrome(cdp: _Cdp, proc: subprocess.Popen) -> None:
    cdp.close()
    proc.kill()
    proc.wait()


def _extension_answers(cdp: _Cdp, ext_id: str) -> bool:
    """Whether the extension's service worker runs script.

    About one headless launch in forty leaves the worker listed as a target
    that never answers, and extension pages then never load. The cause is
    inside Chrome and unknown; these tests are about the relay, so the fixture
    relaunches and warns instead of failing on it.
    """
    workers = [t for t in cdp.call("Target.getTargets")["targetInfos"]
               if t["type"] == "service_worker" and ext_id in t["url"]]
    if not workers:
        return False
    try:
        cdp.evaluate(cdp.attach(workers[0]["targetId"]), "1")
    except WebSocketTimeoutException:
        return False
    return True


@pytest.fixture
def worker_browser(listener, public_site, tmp_path):
    """Worker Chrome with the deployed extension, showing the public job page."""
    from applypilot import config
    from applypilot.apply import chrome

    chrome.setup_worker_profile(WORKER_ID)
    extension_dir = config.CHROME_WORKER_DIR / "extensions" / f"worker-{WORKER_ID}"
    for attempt in range(LAUNCH_ATTEMPTS):
        profile_parent = tmp_path / f"launch-{attempt}"
        profile_parent.mkdir()
        proc, cdp_port = _launch_chrome(profile_parent, public_site, extension_dir)
        cdp = _Cdp(cdp_port)
        try:
            time.sleep(EXTENSION_SETTLE_S)  # the service worker seeds its tab set at startup
            session = _open_job_page(cdp, public_site)
            alive = _extension_answers(cdp, chrome._applypilot_ext_id())
        except BaseException:
            _stop_chrome(cdp, proc)
            raise
        if alive:
            break
        _stop_chrome(cdp, proc)
        warnings.warn("the extension service worker never answered after launch; Chrome was relaunched")
    else:
        pytest.fail(f"the extension service worker never answered in {LAUNCH_ATTEMPTS} launches")
    try:
        yield {**listener, "cdp": cdp, "session": session, "cdp_port": cdp_port,
               "job_url": f"http://127.0.0.1:{public_site}{JOB_PATH}"}
    finally:
        _stop_chrome(cdp, proc)


@pytest.fixture
def plain_browser(listener, public_site, tmp_path):
    """Worker Chrome without the extension, showing the public job page."""
    proc, cdp_port = _launch_chrome(tmp_path, public_site)
    cdp = _Cdp(cdp_port)
    try:
        session = _open_job_page(cdp, public_site)
        yield {**listener, "cdp": cdp, "session": session, "cdp_port": cdp_port,
               "job_url": f"http://127.0.0.1:{public_site}{JOB_PATH}"}
    finally:
        cdp.close()
        proc.kill()
        proc.wait()


def _pause(browser, label: str) -> tuple[threading.Event, str]:
    """Start a HITL pause on the job, paint the banner and click one of its buttons."""
    from applypilot.apply.human_review import _inject_banner, _job_hash

    event = threading.Event()
    browser["state"]["hitl_event"] = event
    job = {"url": browser["job_url"], "title": "Software Engineer", "site": "acme",
           "fit_score": 9, "needs_human_instructions": "Solve the captcha."}
    assert _inject_banner(browser["cdp_port"], job)
    cdp, session = browser["cdp"], browser["session"]
    button = BANNER_BUTTON_JS.format(label=label)
    _wait_for(lambda: cdp.evaluate(session, f"!!({button})"), "the banner")
    if label == "Submit Instructions":
        cdp.evaluate(session, f"{BANNER_BUTTON_JS.format(label='Other')}.click()")
        cdp.evaluate(session, f"document.querySelector('#__ap_other_panel textarea').value"
                              f" = {CUSTOM_INSTRUCTIONS!r}")
    cdp.evaluate(session, f"{button}.click()")
    return event, _job_hash(browser["job_url"])


def test_public_page_cannot_fetch_the_worker_api(plain_browser):
    cdp, session = plain_browser["cdp"], plain_browser["session"]
    result = cdp.call("Runtime.evaluate", {
        "expression": f"fetch('http://localhost:{plain_browser['port']}/api/status')"
                      ".then(r => 'reached').catch(e => 'blocked')",
        "awaitPromise": True}, session)["result"]["value"]

    assert result == "blocked"


def _job_row(browser):
    return browser["conn"].execute(
        "SELECT 1 FROM jobs WHERE url = ?", (browser["job_url"],)).fetchone()


def _wait_for_pill(cdp: _Cdp, session: str) -> None:
    _wait_for(lambda: cdp.evaluate(session, f"!!{PILL_JS}"), "the Add to ApplyPilot pill")


def _click_like_a_user(cdp: _Cdp, session: str, element_js: str) -> None:
    centre = json.loads(cdp.evaluate(session, (
        "JSON.stringify((r => ({x: r.x + r.width / 2, y: r.y + r.height / 2}))"
        f"({element_js}.getBoundingClientRect()))")))
    for kind in ("mousePressed", "mouseReleased"):
        cdp.call("Input.dispatchMouseEvent",
                 {"type": kind, "button": "left", "clickCount": 1, **centre}, session)


def test_pill_on_a_public_job_page_adds_the_job(worker_browser):
    cdp, session = worker_browser["cdp"], worker_browser["session"]
    _wait_for_pill(cdp, session)

    _click_like_a_user(cdp, session, PILL_JS)

    _wait_for(lambda: _job_row(worker_browser), "the job row")


def test_page_script_clicking_the_pill_adds_nothing(worker_browser):
    cdp, session = worker_browser["cdp"], worker_browser["session"]
    _wait_for_pill(cdp, session)

    cdp.evaluate(session, f"{PILL_JS}.click()")

    time.sleep(SYNTHETIC_CLICK_SETTLE_S)
    assert _job_row(worker_browser) is None


def test_banner_done_on_a_public_page_resumes_the_pause(worker_browser):
    event, _ = _pause(worker_browser, "Done")

    assert event.wait(WAIT_S)


def test_banner_done_delivers_the_action_log_to_the_resume(worker_browser):
    from applypilot.apply import hitl

    _, job_hash = _pause(worker_browser, "Done")

    log = _wait_for(lambda: hitl._await_action_log(job_hash), "the action log")
    assert any(e["type"] == "click" and "Done" in e["text"] for e in log["events"])
    assert log["snapshots"][worker_browser["job_url"]]["email"] == "me@example.com"


def test_custom_instructions_from_the_banner_reach_the_worker(worker_browser):
    event, _ = _pause(worker_browser, "Submit Instructions")

    assert event.wait(WAIT_S)
    assert worker_browser["state"]["handback_instructions"] == CUSTOM_INSTRUCTIONS


def test_done_watcher_resumes_the_pause_without_the_extension(plain_browser):
    from applypilot.apply.human_review import _start_done_watcher, _job_hash

    watcher = _start_done_watcher(plain_browser["cdp_port"], plain_browser["port"],
                                  _job_hash(plain_browser["job_url"]))
    try:
        event, _ = _pause(plain_browser, "Submit Instructions")

        assert event.wait(WAIT_S)
        assert plain_browser["state"]["handback_instructions"] == CUSTOM_INSTRUCTIONS
    finally:
        watcher.kill()
        watcher.wait()


def _open_extension_page(cdp: _Cdp, ext_id: str, page: str) -> str:
    target = cdp.call("Target.createTarget",
                      {"url": f"chrome-extension://{ext_id}/{page}"})["targetId"]
    session = cdp.attach(target)
    _wait_for(lambda: cdp.evaluate(session, "document.readyState === 'complete'"), page)
    return session


def test_popup_reads_worker_status(worker_browser):
    from applypilot.apply import chrome

    cdp = worker_browser["cdp"]
    session = _open_extension_page(cdp, chrome._applypilot_ext_id(), "popup.html")
    _wait_for(lambda: cdp.evaluate(session, "typeof apiCall === 'function'"), "popup.js")

    worker_id = cdp.call("Runtime.evaluate", {
        "expression": f"apiCall({WORKER_ID}, '/api/status').then(r => r.json())"
                      ".then(d => d.workerId)",
        "awaitPromise": True}, session)["result"]["value"]

    assert worker_id == WORKER_ID


def test_job_page_cannot_read_the_extension_config(worker_browser):
    from applypilot.apply import chrome

    cdp, session = worker_browser["cdp"], worker_browser["session"]
    result = cdp.call("Runtime.evaluate", {
        "expression": f"fetch('chrome-extension://{chrome._applypilot_ext_id()}/config.js')"
                      ".then(r => r.text()).catch(e => 'blocked')",
        "awaitPromise": True}, session)["result"]["value"]

    assert result == "blocked"


def test_popup_of_the_undeployed_extension_says_it_has_no_token(listener, public_site, tmp_path):
    import json
    from pathlib import Path

    from applypilot.apply import chrome

    source_dir = Path(chrome.__file__).parent / "extension"
    source_key = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))["key"]
    proc, cdp_port = _launch_chrome(tmp_path, public_site, source_dir)
    cdp = _Cdp(cdp_port)
    try:
        session = _open_extension_page(cdp, chrome._compute_extension_id(source_key), "popup.html")

        text = _wait_for(lambda: cdp.evaluate(
            session, "document.getElementById('worker-list').textContent"), "the worker list")
        assert "No API token" in text
    finally:
        cdp.close()
        proc.kill()
        proc.wait()


OTHER_PAGE_PATH = "/jobs/4242/login"
BANNER_SETTLE_S = 2.0


def _paused_job(browser) -> dict:
    return {"url": browser["job_url"], "title": "Software Engineer", "site": "acme",
            "fit_score": 9, "needs_human_instructions": "Log in, then click Done."}


@pytest.fixture
def banner_pause(plain_browser):
    """A HITL pause with the banner painted and its done watcher running."""
    from applypilot.apply.human_review import (
        _banner_js_for, _inject_banner, _job_hash, _start_done_watcher)

    event = threading.Event()
    plain_browser["state"]["hitl_event"] = event
    job = _paused_job(plain_browser)
    assert _inject_banner(plain_browser["cdp_port"], job)
    watcher = _start_done_watcher(plain_browser["cdp_port"], plain_browser["port"],
                                  _job_hash(job["url"]), _banner_js_for(job))
    try:
        yield {**plain_browser, "event": event, "watcher": watcher}
    finally:
        watcher.kill()
        watcher.wait()


def _go_to(browser, path: str) -> None:
    cdp, session = browser["cdp"], browser["session"]
    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{_site_port(browser)}{path}"}, session)
    _wait_for(lambda: cdp.evaluate(session, f"location.pathname === {path!r}"
                                            " && document.readyState === 'complete'"), path)


def _site_port(browser) -> int:
    return int(browser["job_url"].split(":")[2].split("/")[0])


def _banner_done_button(browser):
    cdp, session = browser["cdp"], browser["session"]
    return _wait_for(lambda: cdp.evaluate(session, f"!!({BANNER_BUTTON_JS.format(label='Done')})"),
                     "the banner")


def test_banner_survives_the_users_navigation_and_its_done_resumes_the_pause(banner_pause):
    _go_to(banner_pause, OTHER_PAGE_PATH)

    _banner_done_button(banner_pause)
    cdp, session = banner_pause["cdp"], banner_pause["session"]
    cdp.evaluate(session, f"{BANNER_BUTTON_JS.format(label='Done')}.click()")

    assert banner_pause["event"].wait(WAIT_S)


def test_banner_survives_a_reload(banner_pause):
    cdp, session = banner_pause["cdp"], banner_pause["session"]
    cdp.call("Page.reload", {}, session)
    time.sleep(BANNER_SETTLE_S)

    assert _banner_done_button(banner_pause)


def test_banner_is_gone_after_the_pause_ends(banner_pause):
    cdp, session = banner_pause["cdp"], banner_pause["session"]
    _banner_done_button(banner_pause)
    cdp.evaluate(session, f"{BANNER_BUTTON_JS.format(label='Done')}.click()")
    assert banner_pause["event"].wait(WAIT_S)
    banner_pause["watcher"].wait(WAIT_S)

    _go_to(banner_pause, OTHER_PAGE_PATH)
    time.sleep(BANNER_SETTLE_S)

    assert cdp.evaluate(session, "!!document.getElementById('__ap_banner_root')") is False


def test_banner_is_gone_after_a_pause_ended_elsewhere(banner_pause):
    # Done from the extension, the popup or the terminal: _stop_hitl_listener kills the watcher.
    cdp, session = banner_pause["cdp"], banner_pause["session"]
    _banner_done_button(banner_pause)
    banner_pause["watcher"].kill()
    banner_pause["watcher"].wait()

    _go_to(banner_pause, OTHER_PAGE_PATH)
    time.sleep(BANNER_SETTLE_S)

    assert cdp.evaluate(session, "!!document.getElementById('__ap_banner_root')") is False


RELAUNCH_WAIT_S = 30.0


def test_pause_survives_a_chrome_relaunch_with_the_job_reopened_and_done_working(
        listener, public_site, tmp_path, monkeypatch):
    from applypilot.apply import chrome, hitl, launcher

    job_url = f"http://127.0.0.1:{public_site}{JOB_PATH}"
    conn = listener["conn"]
    conn.execute("INSERT INTO jobs (url, title, site, fit_score, apply_status, agent_id)"
                 " VALUES (?, 'Software Engineer', 'acme', 9, 'in_progress', ?)",
                 (job_url, f"worker-{WORKER_ID}"))
    conn.commit()
    job = {"url": job_url, "title": "Software Engineer", "site": "acme", "fit_score": 9}
    homepage = f"http://localhost:{listener['port']}/"
    browsers: list[subprocess.Popen] = []

    def _relaunch(worker_id, port, **kwargs):
        proc, _ = _launch_chrome(tmp_path, public_site, cdp_port=port, start_url=homepage)
        browsers.append(proc)
        return proc

    monkeypatch.setattr(hitl, "launch_chrome", _relaunch)
    monkeypatch.setattr(hitl, "bring_to_foreground", lambda: None)
    monkeypatch.setattr(hitl, "_send_desktop_notification", lambda *a: None)
    monkeypatch.setattr(hitl, "ACTION_LOG_WAIT_S", 0.2)
    monkeypatch.setattr(launcher, "run_job", lambda job, **kw: ("applied", 1000, []))

    first, cdp_port = _launch_chrome(tmp_path, public_site, start_url=job_url)
    browsers.append(first)
    outcome: dict = {}
    pause = threading.Thread(target=lambda: outcome.update(result=hitl._run_hitl(
        WORKER_ID, cdp_port, job, "login_required", "Log in, then click Done.", job_url, 0,
        chrome_proc=first)), daemon=True)
    try:
        pause.start()
        _wait_for(lambda: listener["state"]["status"] == "waiting_human", "the pause")
        first.kill()
        first.wait()

        def _job_tab_with_banner():
            if len(browsers) < 2:
                return None
            cdp = _Cdp(cdp_port)
            for target in cdp.call("Target.getTargets")["targetInfos"]:
                if target["type"] == "page" and target["url"] == job_url:
                    session = cdp.attach(target["targetId"])
                    if cdp.evaluate(session, f"!!({BANNER_BUTTON_JS.format(label='Done')})"):
                        return cdp, session
            cdp.close()
            return None

        deadline = time.time() + RELAUNCH_WAIT_S
        found = None
        while found is None and time.time() < deadline:
            try:
                found = _job_tab_with_banner()
            except (OSError, RuntimeError):
                found = None
            time.sleep(POLL_S)
        assert found, "no job tab with the banner after the relaunch"
        cdp, session = found
        cdp.evaluate(session, f"{BANNER_BUTTON_JS.format(label='Done')}.click()")
        cdp.close()
        pause.join(WAIT_S)

        assert outcome.get("result") == ("applied", 1000, [])
    finally:
        hitl._stop_hitl_listener(WORKER_ID)
        for proc in browsers:
            proc.kill()
            proc.wait()
        with chrome._chrome_lock:
            chrome._chrome_procs.pop(WORKER_ID, None)


def _launch_worker_browser(listener, site_port: int, tmp_path) -> tuple[subprocess.Popen, dict]:
    from applypilot import config

    extension_dir = config.CHROME_WORKER_DIR / "extensions" / f"worker-{WORKER_ID}"
    proc, cdp_port = _launch_chrome(tmp_path, site_port, extension_dir)
    cdp = _Cdp(cdp_port)
    time.sleep(EXTENSION_SETTLE_S)
    session = _open_job_page(cdp, site_port)
    return proc, {**listener, "cdp": cdp, "session": session, "cdp_port": cdp_port,
                  "job_url": f"http://127.0.0.1:{site_port}{JOB_PATH}"}


def _close_browser(proc: subprocess.Popen, browser: dict) -> None:
    browser["cdp"].close()
    proc.kill()
    proc.wait()


def test_banner_done_and_action_log_work_after_chrome_restarts_on_the_profile(
        listener, public_site, tmp_path):
    from applypilot.apply import chrome, hitl

    chrome.setup_worker_profile(WORKER_ID)
    proc, browser = _launch_worker_browser(listener, public_site, tmp_path)
    _close_browser(proc, browser)
    chrome.setup_worker_profile(WORKER_ID)

    proc, browser = _launch_worker_browser(listener, public_site, tmp_path)
    try:
        event, job_hash = _pause(browser, "Done")

        assert event.wait(WAIT_S)
        log = _wait_for(lambda: hitl._await_action_log(job_hash), "the action log")
        assert log["snapshots"][browser["job_url"]]["email"] == "me@example.com"
    finally:
        _close_browser(proc, browser)
