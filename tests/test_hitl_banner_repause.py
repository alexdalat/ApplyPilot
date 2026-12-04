"""A second HITL pause in the same document starts unsignalled, with a live banner.

Runs the real banner script in headless Chrome for Testing (skipped when the
binary is missing).
"""

import time
import urllib.parse

import pytest

from applypilot.apply.human_review import _build_banner_js
from test_dry_run_gate import PAGE_LOAD_TIMEOUT_S, _Cdp, chrome_port  # noqa: F401  (fixture)

JOB_HASH = "abc123def456"
# The banner POSTs Done here; nothing listens, and the script ignores the failure.
UNUSED_PORT = 9
PAGE_URL = "data:text/html," + urllib.parse.quote("<title>job</title><p>application form</p>")
BANNER_WAIT_S = 5.0
DONE_BUTTON_JS = (
    "Array.from(document.querySelectorAll('#__ap_banner_root button'))"
    ".find(b => b.textContent.includes('Done'))"
)


def _wait_for_document(cdp, session) -> None:
    deadline = time.time() + PAGE_LOAD_TIMEOUT_S
    while time.time() < deadline:
        try:
            if cdp.evaluate(session, "document.readyState") == "complete":
                return
        except RuntimeError:
            pass  # no execution context while the page is still committing
        time.sleep(0.1)
    raise AssertionError("page did not load")


@pytest.fixture
def page(chrome_port):  # noqa: F811
    cdp = _Cdp(chrome_port)
    target = cdp.call("Target.createTarget", {"url": PAGE_URL})["targetId"]
    session = cdp.attach(target)
    _wait_for_document(cdp, session)
    try:
        yield cdp, session
    finally:
        cdp.close()


def _show_banner(cdp, session) -> None:
    cdp.evaluate(session, _build_banner_js(JOB_HASH, "Engineer", "Acme", 9, "Solve the captcha.", UNUSED_PORT))
    deadline = time.time() + BANNER_WAIT_S
    while time.time() < deadline:
        if cdp.evaluate(session, f"!!({DONE_BUTTON_JS})"):
            return
        time.sleep(0.1)
    raise AssertionError("banner did not render")


def _done_signals(cdp, session) -> list:
    return [
        cdp.evaluate(session, "window.__ap_hitl_done || null"),
        cdp.evaluate(session, "document.documentElement.dataset.apHitlDone || null"),
    ]


def test_clicking_done_signals_the_pause_as_resolved(page):
    cdp, session = page
    _show_banner(cdp, session)

    cdp.evaluate(session, f"{DONE_BUTTON_JS}.click()")

    assert _done_signals(cdp, session) == [JOB_HASH, JOB_HASH]


def test_second_pause_in_the_same_document_starts_unsignalled(page):
    cdp, session = page
    _show_banner(cdp, session)
    cdp.evaluate(session, f"{DONE_BUTTON_JS}.click()")

    _show_banner(cdp, session)

    assert _done_signals(cdp, session) == [None, None]


def test_second_pause_shows_a_banner_whose_done_button_works(page):
    cdp, session = page
    _show_banner(cdp, session)
    cdp.evaluate(session, f"{DONE_BUTTON_JS}.click()")

    _show_banner(cdp, session)

    assert cdp.evaluate(session, f"{DONE_BUTTON_JS}.disabled") is False
    assert cdp.evaluate(session, "document.querySelectorAll('#__ap_banner_root').length") == 1
    cdp.evaluate(session, f"{DONE_BUTTON_JS}.click()")
    assert _done_signals(cdp, session) == [JOB_HASH, JOB_HASH]
