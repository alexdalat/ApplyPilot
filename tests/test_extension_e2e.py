"""End-to-end test: real CfT + extension + launcher HTTP server.

Exercises the complete action-log flow:
  1. Start the always-on per-worker HTTP server (real port).
  2. Launch CfT 148 with our extension via patchright, headed.
  3. Have the SW POST {events, snapshots} via /api/action-log/{hash}.
  4. Assert the launcher's _action_log_cache holds it.
  5. Assert _format_action_log renders a non-empty USER ACTIONS block.

Skipped automatically if CfT or patchright isn't installed (CI / dev
environments without the runtime substrate), or on Linux when there is no
display for the headed browser.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))


CFT_BIN = Path.home() / ".applypilot" / "chrome-for-testing" / "chrome-linux64" / "chrome"
EXT_DIR = Path(__file__).parent.parent / "src" / "applypilot" / "apply" / "extension"
TEST_WORKER_ID = 92  # avoid collision with realistic deployments (≤5)

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("linux")
    and not os.environ.get("DISPLAY")
    and not os.environ.get("WAYLAND_DISPLAY"),
    reason="no display for headed CfT",
)


@pytest.fixture(scope="module")
def cft_available():
    if not CFT_BIN.exists():
        pytest.skip(f"CfT binary not at {CFT_BIN} — run scripts/install_cft.py")
    try:
        import patchright  # noqa: F401
    except ImportError:
        pytest.skip("patchright not installed")


@pytest.fixture
def worker_server(tmp_path, monkeypatch):
    """Start the always-on per-worker HTTP server on TEST_WORKER_ID's port."""
    from applypilot import config
    from applypilot.apply import launcher

    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setattr(config, "CHROME_WORKER_DIR", tmp_path / "chrome-workers")

    with launcher._worker_state_lock:
        launcher._worker_state[TEST_WORKER_ID] = {
            "status": "idle",
            "job": {},
            "history": [],
        }
    port = launcher._start_worker_listener(TEST_WORKER_ID)
    time.sleep(0.1)
    yield port
    launcher._stop_worker_listener(TEST_WORKER_ID)
    with launcher._worker_state_lock:
        launcher._worker_state.pop(TEST_WORKER_ID, None)


def test_extension_loads_in_cft(cft_available):
    """The custom extension must load on Chrome for Testing."""
    import tempfile

    from patchright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as td:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=td,
                executable_path=str(CFT_BIN),
                headless=False,
                args=[
                    f"--load-extension={EXT_DIR}",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
            try:
                # The SW target must register within a few seconds.
                deadline = time.time() + 5.0
                sw = None
                while time.time() < deadline:
                    if ctx.service_workers:
                        sw = ctx.service_workers[0]
                        break
                    time.sleep(0.1)
                assert sw is not None, "extension service worker did not register"
            finally:
                ctx.close()


def test_stealth_overrides_apply_in_main_world(cft_available):
    """chrome.scripting injection lands navigator.webdriver === undefined etc.

    Reads via SW-side chrome.scripting.executeScript with world: 'MAIN' —
    patchright's page.evaluate runs in ISOLATED world by design and can't
    see MAIN-world overrides.
    """
    import tempfile

    from patchright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as td:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=td,
                executable_path=str(CFT_BIN),
                headless=False,
                args=[
                    f"--load-extension={EXT_DIR}",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
            try:
                page = ctx.new_page()
                page.goto("https://example.com", timeout=10_000)
                time.sleep(2)
                sw = ctx.service_workers[0]
                # Read multiple stealth markers via MAIN-world execute.
                results = sw.evaluate(
                    """
                    async () => {
                      const tabs = await chrome.tabs.query({active: true});
                      const r = await chrome.scripting.executeScript({
                        target: {tabId: tabs[0].id},
                        world: 'MAIN',
                        func: () => ({
                          stealthMarker: window.__ap_stealth_loaded === true,
                          webdriverUndefined: navigator.webdriver === undefined,
                          pluginsLength: navigator.plugins.length,
                          // Modern fingerprinters check the type, not just length
                          pluginsIsArray: navigator.plugins instanceof PluginArray,
                          firstIsPlugin: navigator.plugins.length > 0
                            && navigator.plugins[0] instanceof Plugin,
                          mimeTypesIsArray: navigator.mimeTypes instanceof MimeTypeArray,
                          mimeTypesNonEmpty: navigator.mimeTypes.length > 0,
                          chromeRuntime: !!(window.chrome && window.chrome.runtime),
                          languages: navigator.languages.length,
                        }),
                      });
                      return r[0].result;
                    }
                    """
                )
                assert results["stealthMarker"] is True, \
                    f"stealth.js not loaded in MAIN world; got {results}"
                assert results["webdriverUndefined"] is True
                assert results["pluginsLength"] >= 1
                assert results["pluginsIsArray"] is True, \
                    "navigator.plugins must pass `instanceof PluginArray`"
                assert results["firstIsPlugin"] is True, \
                    "individual plugin entries must pass `instanceof Plugin`"
                assert results["mimeTypesIsArray"] is True
                assert results["mimeTypesNonEmpty"] is True
                assert results["chromeRuntime"] is True
                assert results["languages"] >= 1
            finally:
                ctx.close()


def test_action_log_round_trip_via_extension(cft_available, worker_server):
    """Full flow: SW posts {events, snapshots} → launcher caches it → format renders.

    Loads the extension as setup_worker_profile deploys it, since only that
    copy carries the worker API token.
    """
    import tempfile

    from applypilot import config
    from applypilot.apply import chrome, launcher
    from patchright.sync_api import sync_playwright

    port = worker_server  # 7380 + 92 = 7472
    job_hash = "e2eabc12cdef"

    with launcher._action_log_cache_lock:
        launcher._action_log_cache.clear()

    chrome.setup_worker_profile(TEST_WORKER_ID)
    deployed_ext = config.CHROME_WORKER_DIR / "extensions" / f"worker-{TEST_WORKER_ID}"

    with tempfile.TemporaryDirectory() as td:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=td,
                executable_path=str(CFT_BIN),
                headless=False,
                args=[
                    f"--load-extension={deployed_ext}",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
            try:
                ext_origin = f"chrome-extension://{chrome._applypilot_ext_id()}/"
                deadline = time.time() + 5.0
                sws = []
                while not sws and time.time() < deadline:
                    sws = [w for w in ctx.service_workers if w.url.startswith(ext_origin)]
                    time.sleep(0.1)

                # Use the SW to POST /api/action-log/{hash} via fetch.
                # (Skipping content.js's banner-click polling since simulating
                # window.__ap_hitl_done in MAIN world here would require an
                # extra hop that doesn't add coverage.)
                sw = sws[0]
                # Pass the payload as a JS arg so we don't have to worry
                # about Python repr → JS literal translation (None vs null).
                payload = {
                    "events": [
                        {"type": "click", "t": 1000, "text": "Sign in"},
                        {"type": "submit", "t": 5000, "fields": [{"name": "x", "value": "y"}]},
                    ],
                    "snapshots": {"https://example.com": {"email": "test@example.com"}},
                }
                sw.evaluate(
                    """
                    async (args) => {
                      const url = 'http://localhost:' + args.port + '/api/action-log/' + args.hash;
                      await fetch(url, {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json',
                                  'X-ApplyPilot-Token': WORKER_CONFIG.apiToken},
                        body: JSON.stringify(args.payload),
                      });
                    }
                    """,
                    {"port": port, "hash": job_hash, "payload": payload},
                )
                time.sleep(0.5)
            finally:
                ctx.close()

    # After Chrome shut down, the launcher's cache should still hold the entry.
    with launcher._action_log_cache_lock:
        cached = launcher._action_log_cache.pop(job_hash, None)
    assert cached is not None, "launcher did not receive the SW's POST"
    assert cached["snapshots"]["https://example.com"]["email"] == "test@example.com"

    rendered = launcher._format_action_log(cached)
    assert rendered is not None
    assert "USER ACTIONS DURING PAUSE" in rendered
    assert "Sign in" in rendered
