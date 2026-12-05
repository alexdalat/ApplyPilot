"""HITL banner injection helpers (CDP-side).

Used by the in-pipeline HITL flow in launcher._run_hitl. The standalone
`applypilot human-review` server (formerly the rest of this file) was
deleted in plan 5 — its only remaining caller was the launcher-restart
path, which is now covered by `_run_hitl`'s own pause-survival logic.

Public surface (still imported by launcher.py):
- `_inject_banner(port, job)` — paint banner via CDP.
- `_navigate_chrome(port, url, home_port)` — show the working tab, or open url if none.
- `_start_done_watcher(cdp_port, server_port, hash, banner_js)` — keeps the
  banner on new documents and polls window.__ap_hitl_done, POSTing
  /api/done/{hash} on click.
- Internal helpers: `_job_hash`, `_cdp_list_targets`, `_build_banner_js`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys

logger = logging.getLogger(__name__)


def _job_hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def _cdp_list_targets(port: int) -> list[dict]:
    """List CDP targets (tabs). Returns [] if Chrome isn't running."""
    import urllib.request
    try:
        data = urllib.request.urlopen(
            f"http://localhost:{port}/json", timeout=3
        ).read()
        return json.loads(data)
    except Exception:
        return []


# @playwright/test is not installed for Node on worker hosts; the Python
# playwright package is a declared dependency, so both CDP helpers run on it.
# This paints the open pages only: an init script lives as long as the CDP
# session that added it, so the done watcher, which lasts the whole pause,
# keeps the banner on new documents.
_INJECT_BANNER_SCRIPT = """
import sys
from playwright.sync_api import sync_playwright
banner_js = sys.stdin.read()
with sync_playwright() as p:
    ctx = p.chromium.connect_over_cdp(sys.argv[1]).contexts[0]
    for page in ctx.pages:
        try:
            page.evaluate(banner_js)
        except Exception:
            pass
"""
_INJECT_BANNER_TIMEOUT_S = 30


def _inject_banner(port: int, job: dict) -> bool:
    """Inject the HITL banner overlay into every open page over CDP.

    Returns True on success, False if injection failed.
    """
    js = _banner_js_for(job)
    try:
        result = subprocess.run(
            [sys.executable, "-c", _INJECT_BANNER_SCRIPT, f"http://localhost:{port}"],
            input=js,
            timeout=_INJECT_BANNER_TIMEOUT_S,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            logger.warning("Banner injection failed: %s", result.stderr[-200:])
            return False
        return True
    except Exception as e:
        logger.warning("Banner injection error: %s", e)
        return False


def _banner_js_for(job: dict) -> str:
    """The banner script for ``job``, whose ``needs_human_instructions`` it shows."""
    h = _job_hash(job["url"])
    title = (job.get("title") or "Unknown Position").replace("\\", "\\\\").replace("'", "\\'")
    company = (job.get("site") or job.get("company") or "").replace("\\", "\\\\").replace("'", "\\'")
    score = job.get("fit_score", "?")
    instructions = (
        (job.get("needs_human_instructions") or "Complete the required action on this page.")
        .replace("\\", "\\\\").replace("'", "\\'")
    )

    return _build_banner_js(h, title, company, score, instructions)


def _escape_line_breaks(text: str) -> str:
    """A raw line break inside a quoted JS string literal is a SyntaxError."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


def _build_banner_js(hash_: str, title: str, company: str,
                     score: int | str, instructions: str) -> str:
    """Build the JavaScript banner overlay that persists across navigations.

    Features:
    - "Continue ▶" button: resume agent without human action
    - "Done ✓" button: human completed an action, resume agent
    - "Other ✏" button: opens a text box for custom instructions to the agent
    - "▼ Details" collapsible: full instructions text
    - "−" collapse button: shrinks banner to a floating pill (top-left)
    """
    # Instructions summary (first sentence for inline display)
    first_period = instructions.find(". ")
    if 0 < first_period < 80:
        instructions_summary = instructions[:first_period + 1]
    else:
        instructions_summary = instructions[:80] + ("..." if len(instructions) > 80 else "")
    instructions_summary_js = _escape_line_breaks(
        instructions_summary.replace("\\", "\\\\").replace("'", "\\'"))
    instructions_full_js = _escape_line_breaks(
        instructions.replace("\\", "\\\\").replace("'", "\\'"))
    title = _escape_line_breaks(title)
    company = _escape_line_breaks(company)

    return f"""
(function() {{
  // Every pause starts unsignalled. On a single-page ATS the document outlives
  // a pause, so an earlier pause of this job can have left its Done flag and a
  // spent banner here; left alone, the new pause would resolve itself at once.
  window.__ap_hitl_done = null;
  window.__ap_hitl_instructions = null;
  delete document.documentElement.dataset.apHitlDone;
  delete document.documentElement.dataset.apHitlInstructions;
  ['__ap_banner_root', '__ap_pill'].forEach(function(id) {{
    var stale = document.getElementById(id);
    if (stale) stale.remove();
  }});
  var HASH = '{hash_}';
  var STORAGE_KEY = '__ap_banner_collapsed_' + HASH;

  // A public job page cannot reach the loopback worker API (Chrome's Local
  // Network Access check), so the page only raises flags. content.js reads
  // the DOM attributes (it cannot see window globals) and relays Done
  // through the extension; the CDP done watcher reads the window globals.
  function _signalDone(customInstructions) {{
    if (customInstructions) {{
      window.__ap_hitl_instructions = customInstructions;
      document.documentElement.dataset.apHitlInstructions = customInstructions;
    }}
    window.__ap_hitl_done = HASH;
    document.documentElement.dataset.apHitlDone = HASH;
  }}

  function _disableAllBtns() {{
    var btns = document.querySelectorAll('#__ap_banner_root button:not(#__ap_collapse_btn)');
    btns.forEach(function(b) {{ b.disabled = true; }});
  }}

  function _showCollapsed() {{
    var root = document.getElementById('__ap_banner_root');
    if (root) root.style.display = 'none';
    document.body.style.removeProperty('padding-top');

    var pill = document.getElementById('__ap_pill');
    if (!pill) {{
      pill = document.createElement('div');
      pill.id = '__ap_pill';
      pill.title = 'ApplyPilot HITL — click to expand';
      pill.innerHTML = '&#9872; AP';
      pill.style.cssText = [
        'position:fixed', 'top:8px', 'left:8px', 'z-index:2147483647',
        'background:#7c3aed', 'color:#fff',
        'font-family:system-ui,sans-serif', 'font-size:13px', 'font-weight:700',
        'padding:5px 10px', 'border-radius:20px',
        'box-shadow:0 2px 8px rgba(0,0,0,0.5)',
        'cursor:pointer', 'user-select:none',
        'display:flex', 'align-items:center', 'gap:5px'
      ].join(';');
      pill.onclick = function() {{ _showExpanded(); }};
      document.body.appendChild(pill);
    }} else {{
      pill.style.display = 'flex';
    }}
    try {{ localStorage.setItem(STORAGE_KEY, '1'); }} catch(e) {{}}
  }}

  function _showExpanded() {{
    var pill = document.getElementById('__ap_pill');
    if (pill) pill.style.display = 'none';
    var root = document.getElementById('__ap_banner_root');
    if (root) {{
      root.style.display = 'block';
      document.body.style.paddingTop = '90px';
    }}
    try {{ localStorage.removeItem(STORAGE_KEY); }} catch(e) {{}}
  }}

  function _injectBanner() {{
    if (document.getElementById('__ap_banner_root')) return;

    var root = document.createElement('div');
    root.id = '__ap_banner_root';
    root.style.cssText = [
      'position:fixed', 'top:0', 'left:0', 'right:0', 'z-index:2147483647',
      'background:linear-gradient(90deg,#7c3aed,#4f46e5)',
      'color:#fff', 'font-family:system-ui,sans-serif', 'font-size:14px',
      'padding:10px 16px 8px', 'box-shadow:0 2px 8px rgba(0,0,0,0.4)',
      'user-select:none'
    ].join(';');

    // ── Top row ──────────────────────────────────────────────────────────────
    var topRow = document.createElement('div');
    topRow.style.cssText = 'display:flex;align-items:center;gap:10px';

    var info = document.createElement('div');
    info.style.cssText = 'flex:1;overflow:hidden;min-width:0';
    info.innerHTML = '<strong>&#9872; ApplyPilot HITL</strong>'
      + ' &mdash; <em>{title}</em> @ {company} (score:{score}/10)'
      + '<br><span style="font-size:11px;opacity:0.85">{instructions_summary_js}</span>';

    function _makeBtn(label, bg, fg, title) {{
      var b = document.createElement('button');
      b.innerHTML = label;
      if (title) b.title = title;
      b.style.cssText = [
        'background:' + bg, 'color:' + fg,
        'border:none', 'border-radius:6px',
        'padding:6px 12px', 'font-size:12px', 'font-weight:700',
        'cursor:pointer', 'white-space:nowrap', 'flex-shrink:0',
        'line-height:1.2'
      ].join(';');
      return b;
    }}

    var btnContinue = _makeBtn('Continue &#9654;', '#22c55e', '#000',
      'Resume agent from current page — no human action needed');
    var btnDone = _makeBtn('Done &#10003;', '#fff', '#4f46e5',
      'I completed the required action — hand back to agent');
    var btnOther = _makeBtn('Other &#9998;', 'rgba(255,255,255,0.15)', '#fff',
      'Enter custom instructions for the agent');
    var btnCollapse = _makeBtn('&#8722;', 'rgba(0,0,0,0.2)', '#fff',
      'Minimize banner');
    btnCollapse.id = '__ap_collapse_btn';
    btnCollapse.style.borderRadius = '50%';
    btnCollapse.style.padding = '4px 8px';
    btnCollapse.style.fontSize = '14px';

    btnContinue.onclick = function() {{
      if (btnContinue.disabled) return;
      _disableAllBtns();
      btnContinue.innerHTML = 'Resuming...';
      _signalDone(null);
    }};

    btnDone.onclick = function() {{
      if (btnDone.disabled) return;
      _disableAllBtns();
      btnDone.innerHTML = 'Notifying...';
      btnDone.style.background = '#22c55e';
      btnDone.style.color = '#000';
      _signalDone(null);
    }};

    btnOther.onclick = function() {{
      var panel = document.getElementById('__ap_other_panel');
      if (panel) {{
        panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
      }}
    }};

    btnCollapse.onclick = function() {{ _showCollapsed(); }};

    topRow.appendChild(info);
    topRow.appendChild(btnContinue);
    topRow.appendChild(btnDone);
    topRow.appendChild(btnOther);
    topRow.appendChild(btnCollapse);
    root.appendChild(topRow);

    // ── "Other" panel (hidden by default) ────────────────────────────────────
    var otherPanel = document.createElement('div');
    otherPanel.id = '__ap_other_panel';
    otherPanel.style.cssText = 'display:none;margin-top:8px';

    var textarea = document.createElement('textarea');
    textarea.placeholder = 'Enter instructions for the agent (e.g. "Skip the cover letter field and submit")';
    textarea.rows = 3;
    textarea.style.cssText = [
      'width:100%', 'box-sizing:border-box',
      'background:rgba(0,0,0,0.3)', 'color:#fff',
      'border:1px solid rgba(255,255,255,0.3)', 'border-radius:5px',
      'padding:7px 10px', 'font-size:12px', 'font-family:system-ui,sans-serif',
      'resize:vertical', 'outline:none'
    ].join(';');

    var otherBtnRow = document.createElement('div');
    otherBtnRow.style.cssText = 'display:flex;gap:8px;margin-top:6px;justify-content:flex-end';

    var btnCancel = _makeBtn('Cancel', 'rgba(255,255,255,0.1)', '#fff', '');
    var btnSubmit = _makeBtn('Submit Instructions &#8594;', '#22c55e', '#000', 'Send custom instructions and resume agent');

    btnCancel.onclick = function() {{
      otherPanel.style.display = 'none';
      textarea.value = '';
    }};

    btnSubmit.onclick = function() {{
      var txt = textarea.value.trim();
      if (!txt) {{ textarea.focus(); return; }}
      _disableAllBtns();
      btnSubmit.innerHTML = 'Sending...';
      _signalDone(txt);
    }};

    otherBtnRow.appendChild(btnCancel);
    otherBtnRow.appendChild(btnSubmit);
    otherPanel.appendChild(textarea);
    otherPanel.appendChild(otherBtnRow);
    root.appendChild(otherPanel);

    // ── Details collapsible ───────────────────────────────────────────────────
    var details = document.createElement('details');
    details.style.cssText = 'font-size:11px;margin-top:5px;cursor:pointer;opacity:0.85';
    var summary = document.createElement('summary');
    summary.style.cssText = 'list-style:none;outline:none';
    summary.innerHTML = '&#9660; Details';
    var detailBody = document.createElement('div');
    detailBody.style.cssText = [
      'margin-top:5px', 'padding:7px 10px',
      'background:rgba(0,0,0,0.25)', 'border-radius:5px',
      'white-space:pre-wrap', 'line-height:1.5', 'font-size:11px', 'opacity:1'
    ].join(';');
    detailBody.textContent = '{instructions_full_js}'.replace(/\\\\n/g, '\\n');
    details.appendChild(summary);
    details.appendChild(detailBody);
    root.appendChild(details);

    // ── Insert into DOM ───────────────────────────────────────────────────────
    function _tryInsert() {{
      if (document.body) {{
        document.body.style.paddingTop = '90px';
        document.body.insertBefore(root, document.body.firstChild);
        // Restore collapsed state across navigations
        try {{
          if (localStorage.getItem(STORAGE_KEY)) {{ _showCollapsed(); }}
        }} catch(e) {{}}
      }} else {{
        setTimeout(_tryInsert, 100);
      }}
    }}
    _tryInsert();
  }}

  if (document.readyState === 'loading') {{
    document.addEventListener('DOMContentLoaded', _injectBanner);
  }} else {{
    _injectBanner();
  }}
}})();
"""


# The token travels in the environment: argv is visible to every local user.
_WATCHER_TOKEN_ENV = "APPLYPILOT_WORKER_API_TOKEN"
_DONE_WATCHER_SCRIPT = """
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

cdp_url, server_port, job_hash, token_header, token_env = sys.argv[1:6]
banner_js = sys.stdin.read()
POLL_S = 0.5
# The pause owner kills this process when the pause ends; an orphan stops here.
parent_pid = os.getppid()
HAS_BANNER = "() => !!document.getElementById('__ap_banner_root')"
READ_SIGNAL = "() => [window.__ap_hitl_done || null, window.__ap_hitl_instructions || null]"
CONFIRM_BUTTONS = \"\"\"() => {
  var root = document.getElementById('__ap_banner_root');
  if (!root) return;
  root.querySelectorAll('button:not(#__ap_collapse_btn)').forEach(function(btn) {
    btn.innerHTML = 'Agent taking over...';
    btn.style.background = '#22c55e';
    btn.style.color = '#000';
    btn.disabled = true;
  });
}\"\"\"

def post_done(instructions):
    body = json.dumps({"instructions": instructions} if instructions else {}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{server_port}/api/done/{job_hash}", data=body, method="POST",
        headers={"Content-Type": "application/json", token_header: os.environ[token_env]})
    urllib.request.urlopen(req, timeout=5).close()

with sync_playwright() as p:
    ctx = p.chromium.connect_over_cdp(cdp_url).contexts[0]
    if banner_js:
        # Registered on this session, so the banner returns on every document
        # the user opens until this process ends with the pause. Top frame only:
        # Done is read from each page's main frame.
        ctx.add_init_script("if (window.top === window) {\\n" + banner_js + "\\n}")
        for page in ctx.pages:
            try:
                if not page.evaluate(HAS_BANNER):
                    page.evaluate(banner_js)
            except Exception:
                pass
    while os.getppid() == parent_pid:
        for page in ctx.pages:
            try:
                done, instructions = page.evaluate(READ_SIGNAL)
            except Exception:
                continue
            if done == job_hash:
                try:
                    page.evaluate(CONFIRM_BUTTONS)
                except Exception:
                    pass
                post_done(instructions)
                sys.exit(0)
        time.sleep(POLL_S)
sys.exit(2)
"""


def _start_done_watcher(cdp_port: int, server_port: int, hash_: str,
                        banner_js: str = "") -> subprocess.Popen | None:
    """Start a background process that keeps the banner up and polls for the HITL done signal.

    The banner sets window.__ap_hitl_done = hash_ (a JS assignment that
    page CSP cannot block). This watcher reads it over CDP, outside the
    page, and POSTs /api/done/{hash_} to the worker HTTP server. It is the
    Done path that works without the extension. It also paints
    ``banner_js`` on every document loaded while it runs.

    Returns the subprocess handle (so the caller can kill it when HITL ends),
    or None if the process could not start.
    """
    from applypilot.apply.chrome import WORKER_API_TOKEN_HEADER, get_or_create_worker_api_token
    env = {**os.environ, _WATCHER_TOKEN_ENV: get_or_create_worker_api_token()}
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", _DONE_WATCHER_SCRIPT,
             f"http://localhost:{cdp_port}", str(server_port), hash_,
             WORKER_API_TOKEN_HEADER, _WATCHER_TOKEN_ENV],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        proc.stdin.write(banner_js)
        proc.stdin.close()
        logger.debug("Done watcher started (pid=%d) for hash=%s port=%d",
                     proc.pid, hash_, server_port)
        return proc
    except Exception as e:
        logger.warning("Failed to start done watcher: %s", e)
        return None


_LOADED_PAGE_SCHEMES = ("http://", "https://")


def _is_worker_homepage(url: str, home_port: int) -> bool:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    return parts.hostname in ("localhost", "127.0.0.1") and parts.port == home_port


def _navigate_chrome(port: int, url: str, home_port: int) -> bool:
    """Bring the worker's working tab forward, opening ``url`` only if no job page is loaded.

    ``home_port`` serves the worker homepage, a relaunched Chrome's startup
    tab, which reloads itself and is never the agent's working page.
    """
    import urllib.request
    try:
        targets = _cdp_list_targets(port)
        pages = [t for t in targets if t.get("type") == "page"]
        if not pages:
            return False
        # /json lists the most recently active tab first, so this is the tab
        # the agent stopped in. Replacing it would discard the filled form.
        loaded = [p for p in pages if p.get("url", "").startswith(_LOADED_PAGE_SCHEMES)
                  and not _is_worker_homepage(p["url"], home_port)]
        if loaded:
            urllib.request.urlopen(
                f"http://localhost:{port}/json/activate/{loaded[0]['id']}", timeout=3
            )
            return True
        tab_id = pages[0]["id"]
        req = urllib.request.Request(
            f"http://localhost:{port}/json/new?{url}", method="PUT"
        )
        urllib.request.urlopen(req, timeout=3)
        # Close the old blank tab
        try:
            urllib.request.urlopen(
                f"http://localhost:{port}/json/close/{tab_id}", timeout=2
            )
        except Exception:
            pass
        return True
    except Exception as e:
        logger.debug("CDP navigate failed: %s", e)
        return False
