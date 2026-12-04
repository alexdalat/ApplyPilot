"""Follow-up fixes in the apply stage: success inference, dry-run gate, HITL, --url selection."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
import time

import pytest
import typer

from applypilot import cli, config
from applypilot.apply import hitl
from applypilot.apply.chrome import DRY_RUN_GATE_TIMEOUT_S, DryRunGate
from applypilot.apply.result_handlers import _infer_result_from_output
from test_dry_run_gate import (
    UNSUBMITTED_TITLE,
    _open_form_tab,
    _title_after_clicking_submit,
    cdp,  # noqa: F401  (fixture)
    chrome_port,  # noqa: F401  (fixture)
)
from test_apply_prompt_content import _job_block, render  # noqa: F401  (fixture)
from test_dry_run_gate_failures import _FAILING_METHOD, _REPLY_WAIT_S, _FakeChrome, _wait_for
from test_hitl_behavior import (
    STATUS_POLL_S,
    _post,
    _run_hitl,
    _status,
    banner_calls,  # noqa: F401  (fixture)
    paused_worker,  # noqa: F401  (fixture)
)

_SESSION_NOT_FOUND = {"code": -32001, "message": "Session with given id not found."}
_TAB_CHURN = 60
# A target closed mid-install can leave a call unanswered until the gate's timeout.
_INSTALLS_SETTLE_S = DRY_RUN_GATE_TIMEOUT_S + 1
_EARLIER_PAUSE_AGE_MS = 10 * 60 * 1000
# _run_hitl checks its stop event every 5 s; wait past one check.
_PAUSE_HOLD_S = 6.0
_HINT = re.compile(r"applypilot ([a-z][\w-]*)")
_AMAZON_JOB = {"site": "amazon", "strategy": "amazon_jobs", "company": None,
               "url": "https://www.amazon.jobs/en/jobs/2900001/software-dev-engineer",
               "application_url": "https://www.amazon.jobs/en/jobs/2900001/software-dev-engineer"}


@pytest.mark.parametrize("output", [
    "The application was successfully submitted; no further steps needed.",
    "Application submitted successfully, no errors.",
    "Thank you for applying! Nothing else to do.",
    "Successfully submitted. I didn't need a cover letter.",
])
def test_negation_after_success_phrase_keeps_it_applied(output):
    assert _infer_result_from_output(output) == "applied"


@pytest.mark.parametrize("output", [
    "The form could not be successfully submitted.",
    "Nothing was successfully submitted, the button stayed disabled.",
    "I didn't see a thank you for applying page.",
    "Clicked Submit; never got to application submitted successfully.",
])
def test_negation_before_success_phrase_in_same_clause_cancels_it(output):
    assert _infer_result_from_output(output) != "applied"


class _ChromeWithClosingTabs(_FakeChrome):
    """Fails gate installs with Chrome's session-not-found error; lists only live tabs."""

    def __init__(self):
        super().__init__()
        self.live_targets: set[str] = set()

    def _handle(self, msg: dict) -> None:
        self.received.append(msg)
        reply = {"id": msg["id"]}
        if "sessionId" in msg:
            reply["sessionId"] = msg["sessionId"]
        if msg["method"] == "Target.getTargets":
            reply["result"] = {"targetInfos": [
                {"targetId": t, "type": "page", "url": ""} for t in self.live_targets]}
        elif msg["method"] == _FAILING_METHOD and msg.get("sessionId") in self.failing_sessions:
            reply["error"] = _SESSION_NOT_FOUND
        else:
            reply["result"] = {}
        self.send(reply)


@pytest.fixture
def closing_chrome():
    chrome = _ChromeWithClosingTabs()
    yield chrome
    chrome.close()


def test_tab_closed_while_being_gated_is_not_a_gate_failure(closing_chrome):
    gate = DryRunGate(closing_chrome.port).start()
    try:
        closing_chrome.open_tab("gone", fail_install=True)

        assert not _wait_for(lambda: gate.failure is not None, timeout=1.0)
    finally:
        gate.close()


def test_lost_session_on_a_tab_that_still_exists_fails_the_gate(closing_chrome):
    gate = DryRunGate(closing_chrome.port).start()
    try:
        closing_chrome.live_targets.add("alive")
        closing_chrome.open_tab("alive", fail_install=True)

        assert _wait_for(lambda: gate.failure is not None)
        assert not closing_chrome.resumed("alive")
    finally:
        gate.close()


def _churn_tabs(cdp_client) -> None:
    for _ in range(_TAB_CHURN):
        target = cdp_client.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        cdp_client.call("Target.closeTarget", {"targetId": target})


def test_rapidly_opened_and_closed_tabs_do_not_fail_the_gate(chrome_port, cdp):  # noqa: F811
    with DryRunGate(chrome_port) as gate:
        _churn_tabs(cdp)
        time.sleep(_INSTALLS_SETTLE_S)

        assert gate.failure is None


def test_gate_still_blocks_submit_in_a_tab_opened_after_tab_churn(chrome_port, cdp):  # noqa: F811
    with DryRunGate(chrome_port):
        _churn_tabs(cdp)
        title = _title_after_clicking_submit(cdp, _open_form_tab(cdp))

    assert title == UNSUBMITTED_TITLE


def _now_ms() -> float:
    return time.time() * 1000


def _user_clicks_done_after(paused, earlier_click: dict) -> None:
    """Click Done; the extension's log holds an earlier click plus one made during this pause."""
    port = paused["server_port"]
    job_hash = hashlib.sha256(paused["job"]["url"].encode()).hexdigest()[:12]

    def _user():
        while _status(port) != "waiting_human":
            time.sleep(STATUS_POLL_S)
        this_pause_click = {"type": "click", "t": _now_ms(), "text": "This-Pause-Click"}
        _post(port, f"/api/done/{job_hash}")
        _post(port, f"/api/action-log/{job_hash}",
              {"events": [earlier_click, this_pause_click], "snapshots": {}})

    threading.Thread(target=_user, daemon=True).start()


def test_resume_prompt_leaves_out_clicks_from_before_the_pause(paused_worker):  # noqa: F811
    earlier = {"type": "click", "t": _now_ms() - _EARLIER_PAUSE_AGE_MS, "text": "Earlier-Click"}
    _user_clicks_done_after(paused_worker, earlier)

    _run_hitl(paused_worker)

    assert "Earlier-Click" not in paused_worker["relaunches"][0]["extra_context"]


def test_resume_prompt_keeps_clicks_made_during_the_pause(paused_worker):  # noqa: F811
    earlier = {"type": "click", "t": _now_ms() - _EARLIER_PAUSE_AGE_MS, "text": "Earlier-Click"}
    _user_clicks_done_after(paused_worker, earlier)

    _run_hitl(paused_worker)

    assert "This-Pause-Click" in paused_worker["relaunches"][0]["extra_context"]


def _closed_stdin() -> object:
    read_end, write_end = os.pipe()
    os.close(write_end)
    return os.fdopen(read_end)


def test_stdin_end_of_file_does_not_end_the_pause(paused_worker, monkeypatch):  # noqa: F811
    # A previous test's stdin reader may still be letting go of the fallback lock.
    assert hitl._stdin_fallback_lock.acquire(timeout=_REPLY_WAIT_S)
    hitl._stdin_fallback_lock.release()
    monkeypatch.setattr(sys, "stdin", _closed_stdin())
    stop = threading.Event()
    worker = threading.Thread(target=_run_hitl, args=(paused_worker,),
                              kwargs={"stop_event": stop}, daemon=True)
    worker.start()
    try:
        time.sleep(_PAUSE_HOLD_S)

        assert paused_worker["relaunches"] == []
    finally:
        stop.set()
        worker.join(_PAUSE_HOLD_S)


def test_human_needed_alert_names_only_existing_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "PROFILE_PATH", tmp_path / "profile.json")
    monkeypatch.setattr(hitl, "_send_desktop_notification", lambda *a: None)

    hitl.notify_human_needed({"title": "Engineer", "site": "greenhouse", "fit_score": 9},
                             "captcha", "https://boards.greenhouse.io/acme/jobs/1")

    alert = capsys.readouterr().err
    commands = typer.main.get_command(cli.app).commands
    assert [c for c in _HINT.findall(alert) if c not in commands] == []


def _acquire_amazon_job_by_url(tmp_db, seed_job) -> dict:
    from applypilot.apply.launcher import acquire_job

    seed_job(tmp_db(), state="ready_to_apply", **_AMAZON_JOB)
    return acquire_job(target_url=_AMAZON_JOB["url"], worker_id=0)


def test_job_named_by_url_carries_its_discovery_strategy(tmp_db, seed_job):
    assert _acquire_amazon_job_by_url(tmp_db, seed_job)["strategy"] == "amazon_jobs"


def test_prompt_names_the_direct_employer_of_a_job_named_by_url(tmp_db, seed_job, render):  # noqa: F811
    job = _acquire_amazon_job_by_url(tmp_db, seed_job)
    documents = ("tailored_resume_path", "cover_letter_path")

    block = _job_block(render(**{k: v for k, v in job.items() if k not in documents}))

    assert "Company: amazon" in block
