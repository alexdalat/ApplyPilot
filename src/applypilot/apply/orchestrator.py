"""Apply-pipeline orchestrator: per-worker loop and CLI entry point.

Extracted from launcher.py. This module owns the runtime control flow:

* ``_probe_for_reconnect`` — resume an interrupted job after the launcher
  was killed mid-run.
* ``worker_loop`` / ``_worker_loop_body`` — per-worker driver: acquire a
  job, launch Chrome, run the agent, dispatch results (HITL, takeover,
  Q&A, success, failure, credit exhaustion), and clean up.
* ``_prompt_user_for_qa`` — main-thread TUI for screening-question Q&A.
* ``main`` — the ``applypilot apply`` CLI entry: spawns N workers via a
  ThreadPoolExecutor, runs the Rich Live dashboard, drains the Q&A queue,
  and tears down on Ctrl+C.

Imports a lot of state and helpers from ``launcher`` because launcher
still owns the always-on per-worker HTTP server, the agent invocation
(``run_job``), DB ops, and the cross-worker lifecycle locks. The cycle
``launcher → orchestrator → launcher`` is broken by deferring launcher's
re-exports to the bottom of launcher.py — by the time orchestrator's
top-level imports fire, all of launcher's module state and functions are
already defined.
"""
from __future__ import annotations

import logging
import queue
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from rich.console import Console
from rich.live import Live

from applypilot import config
from applypilot.apply.chrome import (
    BASE_CDP_PORT,
    DryRunGateError,
    _AdoptedChromeProcess,
    _chrome_lock,
    _chrome_procs,
    _kill_process_tree,
    cleanup_worker,
    clear_ats_session,
    detect_ats,
    kill_all_chrome,
    launch_chrome,
    prevent_focus_stealing,
    probe_existing_chrome,
    restore_focus_mode,
    save_ats_session,
)
from applypilot.apply.dashboard import (
    add_event,
    get_totals,
    init_worker,
    render_full,
    start_health_checks,
    stop_health_checks,
    update_state,
)
from applypilot.apply.hitl import (
    _get_waiting_count,
    _register_waiting,
    _run_hitl,
    _unregister_waiting,
    get_hitl_instruction,
    qa_prompt_active,
)
from applypilot.apply.result_handlers import (
    HITL_AUTO_ROUTE,
    MANUAL_APPLICATION_FAILURES,
    _is_permanent_failure,
    _log_failed_attempt,
    _record_job_history,
)
from applypilot.database import (
    commit_with_retry,
    get_connection,
    transition_state,
)

logger = logging.getLogger(__name__)

# Default polling interval when the queue is empty. Mutated by ``main`` via
# ``global POLL_INTERVAL = poll_interval``; read by ``_worker_loop_body``.
POLL_INTERVAL = config.DEFAULTS["poll_interval"]
_WAIT_POLL_SECONDS = 5.0
# A second Ctrl+C this soon after the first stops the run; a later one skips again.
STOP_PRESS_WINDOW_SECONDS = 5.0


def _wait_holding_lock(event: threading.Event, stop_event: threading.Event,
                       url: str, worker_id: int) -> None:
    """Block until ``event`` or ``stop_event`` fires, keeping this worker's job lock fresh."""
    from applypilot.apply import launcher
    last_beat = time.monotonic()
    while not stop_event.is_set():
        if event.wait(timeout=_WAIT_POLL_SECONDS):
            return
        if time.monotonic() - last_beat >= launcher.LOCK_HEARTBEAT_SECONDS:
            launcher.refresh_lock(url, worker_id)
            last_beat = time.monotonic()


def _live_no_hitl(worker_id: int, cli_no_hitl: bool) -> bool:
    """The popup's no-hitl toggle when it has been set, else the CLI flag (decision #49)."""
    from applypilot.apply import launcher
    with launcher._worker_state_lock:
        live = (launcher._worker_state.get(worker_id) or {}).get("no_hitl")
    return cli_no_hitl if live is None else bool(live)


def _probe_for_reconnect(worker_id: int, port: int) -> tuple[int | None, str | None]:
    """Check if a previous Chrome session can be reconnected to.

    On startup, if a previous `applypilot apply` run was killed while Chrome
    was still running, this detects the live browser and finds the interrupted
    in-progress job so the new run can resume instead of starting fresh.

    Returns:
        (chrome_pid, interrupted_job_url) if a reconnectable Chrome is found,
        or (None, None) if Chrome is not running / profile doesn't match.
    """
    profile_dir = config.CHROME_WORKER_DIR / f"worker-{worker_id}"
    pid = probe_existing_chrome(port, profile_dir)
    if pid is None:
        return None, None

    logger.info(
        "[W%d] Existing Chrome on port %d (pid %d) — checking for interrupted job",
        worker_id, port, pid,
    )
    add_event(f"[W{worker_id}] Reconnecting to existing Chrome (pid {pid})")

    # Find the job this worker was applying to when the pipeline was killed.
    # acquire_job() sets agent_id = "worker-{N}" when locking a job.
    try:
        conn = get_connection()
        row = conn.execute(
            "SELECT url, application_url, title FROM jobs "
            "WHERE apply_status = 'in_progress' AND agent_id = ? "
            "ORDER BY last_attempted_at DESC LIMIT 1",
            (f"worker-{worker_id}",),
        ).fetchone()
        if row:
            job_url = row["url"]
            apply_url = row["application_url"] or row["url"]
            title = row["title"] or apply_url
            # Reset the lock so acquire_job() can re-acquire it normally
            conn.execute(
                "UPDATE jobs SET apply_status = NULL, agent_id = NULL WHERE url = ?",
                (job_url,),
            )
            commit_with_retry(conn)
            add_event(
                f"[W{worker_id}] Found interrupted job: {title[:40]} — will resume"
            )
            logger.info("[W%d] Interrupted job reset for reconnect: %s", worker_id, apply_url[:80])
            return pid, apply_url
        else:
            add_event(f"[W{worker_id}] No interrupted job found — Chrome has next job")
            return pid, None
    except Exception as exc:
        logger.warning("[W%d] Reconnect probe: could not look up interrupted job: %s", worker_id, exc)
        return pid, None


def is_stop_press(last_press: float | None, now: float) -> bool:
    """Whether a Ctrl+C at ``now`` follows another closely enough to mean stop instead of skip."""
    return last_press is not None and now - last_press <= STOP_PRESS_WINDOW_SECONDS


def split_limit(limit: int, workers: int) -> list[int]:
    """Per-worker caps summing to ``limit``, one per worker that gets at least one job (0 = no cap)."""
    if not limit:
        return [0] * workers
    workers = min(workers, limit)
    base, extra = divmod(limit, workers)
    return [base + (1 if i < extra else 0) for i in range(workers)]


def worker_loop(worker_id: int = 0, limit: int = 1,
                target_url: str | None = None,
                min_score: int | None = None,
                max_score: int | None = None,
                max_age_days: int | None = None,
                headless: bool = False,
                model: str = "sonnet", dry_run: bool = False,
                fresh_sessions: bool = False,
                total_workers: int = 1,
                no_hitl: bool = False,
                continuous: bool = False) -> tuple[int, int]:
    """Run jobs sequentially until limit is reached or queue is empty.

    Args:
        worker_id: Numeric worker identifier.
        limit: Max jobs to process (0 = no cap).
        target_url: Apply to a specific URL.
        min_score: Minimum fit_score threshold.
        max_score: Maximum fit_score threshold (optional).
        max_age_days: Maximum job age in days (optional).
        headless: Run Chrome headless.
        model: Claude model name.
        dry_run: Don't click Submit.
        fresh_sessions: Refresh Chrome session cookies before launching.
        total_workers: Total concurrent workers (used for window tiling).
        continuous: Keep polling when the queue is empty instead of exiting.

    Returns:
        Tuple of (applied_count, failed_count).
    """
    from applypilot.apply.launcher import _start_worker_listener, _stop_worker_listener
    if min_score is None:
        min_score = config.DEFAULTS["min_score"]
    if max_age_days is None:
        max_age_days = config.DEFAULTS["max_job_age_days"]

    applied = 0
    failed = 0
    if target_url:
        limit = 1
    jobs_done = 0
    empty_polls = 0
    port = BASE_CDP_PORT + worker_id

    # Start always-on worker HTTP listener (used by Chrome extension + HITL banner)
    _start_worker_listener(worker_id, no_hitl=no_hitl)
    try:
        return _worker_loop_body(
            worker_id, limit, target_url, min_score, max_score, max_age_days,
            headless, model, dry_run, fresh_sessions, applied, failed, continuous,
            jobs_done, empty_polls, port, total_workers, no_hitl=no_hitl,
        )
    finally:
        _stop_worker_listener(worker_id)


def _worker_loop_body(
    worker_id: int, limit: int, target_url: str | None,
    min_score: int, max_score: int | None, max_age_days: int | None,
    headless: bool,
    model: str, dry_run: bool, fresh_sessions: bool,
    applied: int, failed: int, continuous: bool,
    jobs_done: int, empty_polls: int, port: int,
    total_workers: int = 1, no_hitl: bool = False,
) -> tuple[int, int]:
    """Main per-worker processing loop."""
    from applypilot.apply.launcher import (
        _stop_event, _skipped_this_run, _worker_state, _worker_state_lock,
        _takeover_events, _handback_events, _qa_queue,
        run_job, acquire_job, mark_result, release_lock, DRY_RUN_RESULT,
        DRY_RUN_GATE_FAILED, CLAUDE_CLI_FAULT,
    )
    # ── Reconnect probe ───────────────────────────────────────────────────────
    # If a previous run was killed while Chrome was running, adopt the existing
    # browser and resume the interrupted job rather than starting fresh.
    _reconnect_pid, _reconnect_url = _probe_for_reconnect(worker_id, port)
    if target_url:
        # The probe already returned the interrupted job to the queue.
        _reconnect_url = None
    # ─────────────────────────────────────────────────────────────────────────

    stop_reason: str | None = None
    while not _stop_event.is_set():
        if limit and jobs_done >= limit:
            break

        update_state(worker_id, status="idle", job_title="", company="",
                     last_action="waiting for job", actions=0)

        # On reconnect, prioritize the interrupted job URL for this iteration only
        _effective_target = _reconnect_url or target_url
        _reconnect_url = None  # clear after first use

        job = acquire_job(target_url=_effective_target, min_score=min_score,
                          max_score=max_score, max_age_days=max_age_days,
                          worker_id=worker_id, exclude_urls=tuple(_skipped_this_run))
        if not job:
            if not continuous:
                add_event(f"[W{worker_id}] Queue empty")
                update_state(worker_id, status="done", last_action="queue empty")
                break
            empty_polls += 1
            update_state(worker_id, status="idle",
                         last_action=f"polling ({empty_polls})")
            if empty_polls == 1:
                add_event(f"[W{worker_id}] Queue empty, polling every {POLL_INTERVAL}s...")
            # Use Event.wait for interruptible sleep
            if _stop_event.wait(timeout=POLL_INTERVAL):
                break  # Stop was requested during wait
            continue

        empty_polls = 0

        # Consume reconnect state for this job iteration (cleared after first use)
        _this_reconnect_pid = _reconnect_pid
        _this_had_interrupted_job = _effective_target is not None and _effective_target != target_url
        _reconnect_pid = None

        chrome_proc = None
        was_skipped = False
        try:
            # Detect ATS for persistent session overlay
            apply_url = job.get("application_url") or job.get("url", "")
            ats_slug = detect_ats(apply_url)
            if ats_slug:
                add_event(f"[W{worker_id}] ATS: {ats_slug}")

            if _this_reconnect_pid is not None:
                # Reuse the existing Chrome — skip launch entirely
                add_event(f"[W{worker_id}] Reconnecting to Chrome (pid {_this_reconnect_pid})...")
                chrome_proc = _AdoptedChromeProcess(_this_reconnect_pid)
                with _chrome_lock:
                    _chrome_procs[worker_id] = chrome_proc
            else:
                add_event(f"[W{worker_id}] Launching Chrome...")
                chrome_proc = launch_chrome(worker_id, port=port, headless=headless,
                                            refresh_cookies=fresh_sessions,
                                            ats_slug=ats_slug,
                                            total_workers=total_workers)

            with _worker_state_lock:
                ws = _worker_state.get(worker_id)
            if ws is not None:
                ws["chrome_pid"] = chrome_proc.pid

            # Status display: handled by the Chrome extension popup (loaded via
            # --load-extension). No CDP badge injection on the always-on path —
            # on-demand HITL banners (see human_review._inject_banner) cover the
            # few moments an operator needs a visible prompt.

            # Update always-on worker state so the extension popup knows the current job
            with _worker_state_lock:
                ws = _worker_state.get(worker_id)
            if ws is not None:
                ws.update({"job": job, "status": "applying", "reason": None,
                           "instructions": None, "saved_instruction": None})

            # On reconnect with interrupted job: don't reset tabs (form is mid-fill)
            _reconnect_ctx = None
            if _this_had_interrupted_job:
                _reconnect_ctx = (
                    "PIPELINE RESTART: The apply pipeline was killed while you were "
                    "working on this application. The Chrome browser was left running "
                    "with the form potentially partially filled. "
                    "Take a browser_snapshot immediately to see the current page state, "
                    "then continue filling and submitting the application. "
                    "Do NOT navigate away from the current page unless it is completely blank."
                )

            result, duration_ms, screening_qs = run_job(
                job, port=port, worker_id=worker_id,
                model=model, dry_run=dry_run,
                skip_tab_reset=_this_had_interrupted_job,
                extra_context=_reconnect_ctx,
            )

            # --- Relaunch sub-loop: handles Q&A, HITL, and takeover without closing Chrome ---
            relaunch = True
            while relaunch:
                relaunch = False

                if result == "skipped":
                    release_lock(job["url"])
                    _skipped_this_run.add(job["url"])
                    add_event(f"[W{worker_id}] Skipped: {(job.get('title') or '')[:30]}")
                    was_skipped = True
                    break
                elif result == DRY_RUN_RESULT:
                    release_lock(job["url"])
                    add_event(f"[W{worker_id}] Dry run done, not submitted: {(job.get('title') or '')[:30]}")
                    break
                elif result == f"failed:{DRY_RUN_GATE_FAILED}":
                    # The gate's CDP link is broken; the next job would hit it too.
                    release_lock(job["url"])
                    stop_reason = "dry-run submit gate failed"
                    add_event(f"[W{worker_id}] Stopping: {stop_reason}")
                    break
                elif "credits_exhausted" in result or result == f"failed:{CLAUDE_CLI_FAULT}":
                    # The account or the CLI failed; the job itself is fine.
                    release_lock(job["url"])
                    _stop_event.set()
                    break
                elif dry_run and result != "takeover":
                    # A dry run only previews: its failures, parks and pauses
                    # must not cost the job an attempt or a needs_human slot.
                    release_lock(job["url"])
                    logger.info("Worker %d dry run of %s ended with %s; job left untouched",
                                worker_id, job["url"], result)
                    add_event(f"[W{worker_id}] Dry run found {result[:40]}, job untouched")
                    break
                elif result == "applied":
                    mark_result(job["url"], "applied", duration_ms=duration_ms)
                    _record_job_history(worker_id, job, result, duration_ms)
                    applied += 1
                    update_state(worker_id, jobs_applied=applied,
                                 jobs_done=applied + failed)
                    if ats_slug:
                        profile_dir = config.CHROME_WORKER_DIR / f"worker-{worker_id}"
                        save_ats_session(profile_dir, ats_slug)
                    break

                elif result == "takeover":
                    # User clicked "Take Over" in the extension popup.
                    # The Claude proc was already killed by the takeover handler.
                    # Wait for the user to click "Give Back Control" (handback event).
                    add_event(f"[W{worker_id}] PAUSED by user: {(job.get('title') or '')[:30]}")
                    update_state(worker_id, status="paused_by_user",
                                 last_action="paused by user")
                    _register_waiting(worker_id, "waiting_human")

                    hb_event = _handback_events.get(worker_id)
                    if hb_event:
                        hb_event.clear()  # Clear any stale signal from previous job

                    _wait_holding_lock(hb_event, _stop_event, job["url"], worker_id)
                    _unregister_waiting(worker_id)
                    if _stop_event.is_set():
                        release_lock(job["url"])
                        break

                    # Collect handback instructions from always-on server state
                    extra_ctx = None
                    with _worker_state_lock:
                        ws = _worker_state.get(worker_id)
                    if ws is not None:
                        extra_ctx = ws.get("handback_instructions")
                        ws["handback_instructions"] = None
                        ws["status"] = "applying"

                    # Clear takeover event so next run_job() doesn't exit immediately
                    tev = _takeover_events.get(worker_id)
                    if tev:
                        tev.clear()

                    add_event(f"[W{worker_id}] Resuming after user takeover...")
                    update_state(worker_id, status="applying",
                                 last_action="resuming after takeover",
                                 start_time=time.time(), actions=0)
                    result, duration_ms, screening_qs = run_job(
                        job, port=port, worker_id=worker_id,
                        model=model, dry_run=dry_run,
                        skip_tab_reset=True, extra_context=extra_ctx,
                    )
                    relaunch = True
                    continue

                elif result.startswith("needs_human:"):
                    # Parse reason and URL (optional |detail:... suffix from agent)
                    after = result[len("needs_human:"):]
                    if ":" in after:
                        nh_reason, nh_url = after.split(":", 1)
                    else:
                        nh_reason, nh_url = after, job.get("application_url") or job["url"]
                    # Extract detail suffix: "https://url|detail:reason text"
                    nh_detail = ""
                    if "|detail:" in nh_url:
                        nh_url, nh_detail = nh_url.split("|detail:", 1)
                        nh_url = nh_url.strip()
                        nh_detail = nh_detail.strip()

                    # --- Screening Q&A: interactive TUI answers + relaunch ---
                    # In no_hitl mode nobody answers the prompt (stdin is often
                    # not a TTY), so the Q&A relaunch would loop on blank
                    # answers; fall through to _run_hitl, which parks the job.
                    if (nh_reason == "screening_questions" and screening_qs
                            and not _live_no_hitl(worker_id, no_hitl)):
                        add_event(f"[W{worker_id}] Q&A: {len(screening_qs)} question(s) — waiting for answers")
                        update_state(worker_id, status="waiting_answer",
                                     last_action=f"Q&A: {len(screening_qs)} question(s)")
                        _register_waiting(worker_id, "waiting_answer")

                        # Post to the Q&A queue — main thread will prompt user
                        answer_event = threading.Event()
                        _qa_queue.put((worker_id, screening_qs, answer_event))

                        # Block until main thread provides answers (interruptible)
                        _wait_holding_lock(answer_event, _stop_event, job["url"], worker_id)
                        _unregister_waiting(worker_id)
                        if _stop_event.is_set():
                            release_lock(job["url"])
                            break

                        # Relaunch agent on same Chrome (form still open)
                        add_event(f"[W{worker_id}] Relaunching with Q&A answers...")
                        update_state(worker_id, status="applying",
                                     last_action="relaunching with answers",
                                     start_time=time.time(), actions=0)
                        result, duration_ms, screening_qs = run_job(
                            job, port=port, worker_id=worker_id,
                            model=model, dry_run=dry_run, skip_tab_reset=True)
                        relaunch = True
                        continue

                    # --- General HITL: keep Chrome open, inject banner, wait ---
                    nh_instructions = get_hitl_instruction(nh_reason)
                    if nh_detail:
                        nh_instructions = f"{nh_instructions}\n\nAgent detail: {nh_detail}"

                    hitl_outcome = _run_hitl(
                        worker_id=worker_id, port=port, job=job,
                        reason=nh_reason, instructions=nh_instructions,
                        navigate_url=nh_url, duration_ms=duration_ms,
                        headless=headless, ats_slug=ats_slug,
                        total_workers=total_workers, model=model, dry_run=dry_run,
                        no_hitl=no_hitl, chrome_proc=chrome_proc,
                        add_event=add_event, update_state=update_state,
                        stop_event=_stop_event,
                    )
                    if hitl_outcome is None:
                        # no_hitl mode parked the job, or stop was signaled.
                        break
                    result, duration_ms, screening_qs = hitl_outcome
                    relaunch = True
                    continue

                else:
                    reason = result.split(":", 1)[-1] if ":" in result else result
                    # login_required: route to HITL with banner + wait
                    if reason == "login_required":
                        if ats_slug:
                            clear_ats_session(ats_slug)
                        nh_url = job.get("application_url") or job["url"]
                        nh_instructions = get_hitl_instruction("login_required")

                        hitl_outcome = _run_hitl(
                            worker_id=worker_id, port=port, job=job,
                            reason="login_required", instructions=nh_instructions,
                            navigate_url=nh_url, duration_ms=duration_ms,
                            headless=headless, ats_slug=ats_slug,
                            total_workers=total_workers, model=model, dry_run=dry_run,
                            no_hitl=no_hitl, chrome_proc=chrome_proc,
                            add_event=add_event, update_state=update_state,
                            stop_event=_stop_event,
                        )
                        if hitl_outcome is None:
                            break
                        result, duration_ms, screening_qs = hitl_outcome
                        relaunch = True
                        continue

                    elif reason in HITL_AUTO_ROUTE:
                        # Route to HITL instead of marking as permanent failure.
                        # User intervenes via the Chrome banner, then agent relaunches.
                        nh_url = job.get("application_url") or job["url"]
                        nh_instructions = get_hitl_instruction(reason)

                        hitl_outcome = _run_hitl(
                            worker_id=worker_id, port=port, job=job,
                            reason=reason, instructions=nh_instructions,
                            navigate_url=nh_url, duration_ms=duration_ms,
                            headless=headless, ats_slug=ats_slug,
                            total_workers=total_workers, model=model, dry_run=dry_run,
                            no_hitl=no_hitl, chrome_proc=chrome_proc,
                            add_event=add_event, update_state=update_state,
                            stop_event=_stop_event,
                        )
                        if hitl_outcome is None:
                            break
                        result, duration_ms, screening_qs = hitl_outcome
                        relaunch = True
                        continue

                    elif reason in MANUAL_APPLICATION_FAILURES:
                        mark_result(job["url"], "manual", reason, duration_ms=duration_ms)
                        _log_failed_attempt(job, reason, worker_id, duration_ms, True)
                        _record_job_history(worker_id, job, result, duration_ms)
                        failed += 1
                        update_state(worker_id, jobs_failed=failed,
                                     jobs_done=applied + failed)

                    else:
                        perm = _is_permanent_failure(result)
                        mark_result(job["url"], "failed", reason,
                                    permanent=perm, duration_ms=duration_ms)
                        _log_failed_attempt(job, reason, worker_id, duration_ms, perm)
                        _record_job_history(worker_id, job, result, duration_ms)
                        failed += 1
                        update_state(worker_id, jobs_failed=failed,
                                     jobs_done=applied + failed)

        except DryRunGateError as e:
            # Retrying would hit the same broken CDP endpoint in a tight loop.
            release_lock(job["url"])
            stop_reason = "dry-run submit gate could not start"
            logger.error("Worker %d: %s: %s", worker_id, stop_reason, e)
            add_event(f"[W{worker_id}] Stopping: {stop_reason}")
        except KeyboardInterrupt:
            release_lock(job["url"])
            if _stop_event.is_set():
                break
            _skipped_this_run.add(job["url"])
            add_event(f"[W{worker_id}] Job skipped (Ctrl+C)")
            if target_url:
                break
            continue
        except Exception as e:
            logger.exception("Worker %d launcher error", worker_id)
            add_event(f"[W{worker_id}] Launcher error: {type(e).__name__}: {str(e)[:35]}")
            _log_failed_attempt(job, f"launcher_error:{str(e)[:80]}", worker_id, 0, False)
            release_lock(job["url"])
            failed += 1
            update_state(worker_id, jobs_failed=failed)
        finally:
            # A HITL pause may have relaunched Chrome; the registry holds the live one.
            with _chrome_lock:
                chrome_proc = _chrome_procs.get(worker_id, chrome_proc)
            if chrome_proc:
                cleanup_worker(worker_id, chrome_proc)

        if stop_reason:
            break
        if was_skipped:
            if target_url:
                break
            continue
        jobs_done += 1
        if target_url:
            break

    update_state(worker_id, status="done", last_action=stop_reason or "finished")
    return applied, failed


# ---------------------------------------------------------------------------
# Q&A interactive prompt (called from main thread)
# ---------------------------------------------------------------------------

def _prompt_user_for_qa(console: Console, worker_id: int,
                        questions: list[dict]) -> list[str]:
    """Prompt the user in the terminal for screening question answers.

    Args:
        console: Rich Console for pretty printing.
        worker_id: Which worker needs answers.
        questions: List of question dicts with keys: question, field_type, options.

    Returns:
        List of answer strings (one per question).
    """
    qa_prompt_active.set()
    try:
        return _ask_screening_questions(console, worker_id, questions)
    finally:
        qa_prompt_active.clear()


def _ask_screening_questions(console: Console, worker_id: int,
                             questions: list[dict]) -> list[str]:
    console.print(f"\n[bold cyan]Worker {worker_id} needs your help with screening questions:[/bold cyan]")
    answers: list[str] = []
    for i, q in enumerate(questions, 1):
        console.print(f"\n  [bold]Q{i}:[/bold] {q['question']}")
        if q.get("field_type"):
            console.print(f"  [dim]Type: {q['field_type']}[/dim]")
        if q.get("options"):
            opts = q["options"].split(",") if isinstance(q["options"], str) else q["options"]
            opts = [o.strip() for o in opts if o.strip()]
            if opts:
                for j, opt in enumerate(opts, 1):
                    console.print(f"    {j}. {opt}")
        try:
            answer = console.input("  [bold]Your answer: [/bold]")
            # If user typed a number and there are options, map to the option text
            if q.get("options") and answer.strip().isdigit():
                opts = [o.strip() for o in q["options"].split(",") if o.strip()]
                idx = int(answer.strip()) - 1
                if 0 <= idx < len(opts):
                    answer = opts[idx]
            answers.append(answer.strip())
        except (EOFError, KeyboardInterrupt):
            answers.append("")
    console.print(f"[green]Answers recorded. Relaunching agent for Worker {worker_id}...[/green]\n")
    return answers


# ---------------------------------------------------------------------------
# Main entry point (called from cli.py)
# ---------------------------------------------------------------------------

# A bypassPermissions agent must not be sent back to a page it flagged as
# adversarial; these stay parked until a human reviews them.
_NEVER_REQUEUE_REASON = "security_concern"
_PARKED_FOR_REQUEUE = (
    "apply_status = 'needs_human' AND COALESCE(needs_human_reason, '') != ?"
)


def requeue_parked_jobs(conn, no_hitl: bool = False) -> int:
    """Return needs_human jobs from a previous session to the apply queue.

    Unattended (``no_hitl``) starts count the parked try as an attempt and
    re-queue only jobs acquire_job would still take; the rest stay parked.
    Attended starts re-queue every parked job and lower its attempts to the
    last one acquire_job allows, so a human gets the try.
    """
    max_attempts = config.DEFAULTS["max_apply_attempts"]
    if no_hitl:
        where = f"{_PARKED_FOR_REQUEUE} AND COALESCE(apply_attempts, 0) + 1 < ?"
        where_params: tuple = (_NEVER_REQUEUE_REASON, max_attempts)
        attempts, attempts_params = "COALESCE(apply_attempts, 0) + 1", ()
    else:
        where = _PARKED_FOR_REQUEUE
        where_params = (_NEVER_REQUEUE_REASON,)
        attempts, attempts_params = "MIN(COALESCE(apply_attempts, 0), ?)", (max_attempts - 1,)
    # P0.5 leak (d) from decision #31: pull URLs first, then bulk-update,
    # then emit per-row state transitions back to ready_to_apply.
    urls = [r[0] for r in conn.execute(
        f"SELECT url FROM jobs WHERE {where}", where_params
    ).fetchall()]
    if not urls:
        return 0
    conn.execute(
        "UPDATE jobs SET apply_status=NULL, apply_category=NULL, "
        "needs_human_reason=NULL, needs_human_url=NULL, "
        f"needs_human_instructions=NULL, apply_attempts={attempts} WHERE {where}",
        attempts_params + where_params,
    )
    for url in urls:
        try:
            transition_state(
                conn, url, "ready_to_apply",
                reason="startup re-queue from needs_human",
                force=True,
            )
        except Exception:
            logger.debug("startup re-queue transition failed for %s",
                         url[:60], exc_info=True)
    commit_with_retry(conn)
    return len(urls)


def main(limit: int = 1, target_url: str | None = None,
         min_score: int | None = None, max_score: int | None = None,
         max_age_days: int | None = None,
         headless: bool = False, model: str = "sonnet",
         dry_run: bool = False, continuous: bool = False,
         poll_interval: int = 60, workers: int = 1,
         fresh_sessions: bool = False, no_hitl: bool = False,
         no_focus: bool = False) -> None:
    """Launch the apply pipeline.

    Args:
        limit: Max jobs across all workers (0 = no cap); never starts more workers than this.
        target_url: Apply to a specific URL.
        min_score: Minimum fit_score threshold.
        max_score: Maximum fit_score threshold (optional, for testing on lower-score jobs).
        max_age_days: Maximum job age in days (optional).
        headless: Run Chrome in headless mode.
        model: Claude model name.
        dry_run: Don't click Submit.
        continuous: Keep polling for new jobs after the queue empties.
        poll_interval: Seconds between DB polls when queue is empty.
        workers: Number of parallel workers (default 1).
        fresh_sessions: Refresh Chrome session cookies from user's real profile.
        no_hitl: Skip human-in-the-loop waits; park jobs as needs_human and move on.
        no_focus: Prevent Chrome windows from stealing keyboard focus (Linux/GNOME only).
    """
    from applypilot.apply.launcher import (
        _stop_event, _skipped_this_run, _claude_lock, _claude_procs, _qa_queue,
    )
    global POLL_INTERVAL
    POLL_INTERVAL = poll_interval
    _stop_event.clear()
    _skipped_this_run.clear()

    config.ensure_dirs()
    console = Console()
    _prev_focus_mode: str | None = None  # set before workers start; restored in finally

    # Re-queue any jobs stuck in needs_human from a previous session.
    # Their Chrome windows are gone (killed by _kill_on_port() when workers start),
    # so reset them to NULL so they get picked up as normal jobs.
    _nh_count = requeue_parked_jobs(get_connection(), no_hitl=no_hitl)
    if _nh_count > 0:
        console.print(f"[yellow]Re-queued {_nh_count} needs_human job(s) from previous session[/yellow]")
        logger.info("Startup: re-queued %d needs_human jobs from previous session", _nh_count)

    if target_url:
        # Every worker would acquire the same target; extra workers only re-apply.
        workers = 1
    limits = split_limit(limit, workers)
    workers = len(limits)
    cap_label = f"up to {limit} jobs" if limit else "no job cap"
    mode_label = f"{cap_label}, {'continuous' if continuous else 'until the queue is empty'}"

    # Initialize dashboard for all workers
    for i in range(workers):
        init_worker(i)

    start_health_checks()

    worker_label = f"{workers} worker{'s' if workers > 1 else ''}"
    console.print(f"Launching apply pipeline ({mode_label}, {worker_label}, poll every {POLL_INTERVAL}s)...")
    console.print("[dim]Ctrl+C = skip current job(s) | Ctrl+C x2 = stop[/dim]")

    last_ctrl_c: float | None = None

    def _sigint_handler(sig, frame):
        nonlocal last_ctrl_c
        now = time.monotonic()
        stop = is_stop_press(last_ctrl_c, now)
        last_ctrl_c = now
        if not stop:
            console.print(
                f"\n[yellow]Skipping current job(s)... "
                f"(Ctrl+C again within {STOP_PRESS_WINDOW_SECONDS:.0f}s to STOP)[/yellow]")
            # Kill all active Claude processes to skip current jobs
            with _claude_lock:
                for wid, cproc in list(_claude_procs.items()):
                    if cproc.poll() is None:
                        _kill_process_tree(cproc.pid)
        else:
            console.print("\n[red bold]STOPPING[/red bold]")
            _stop_event.set()
            with _claude_lock:
                for wid, cproc in list(_claude_procs.items()):
                    if cproc.poll() is None:
                        _kill_process_tree(cproc.pid)
            kill_all_chrome()
            raise KeyboardInterrupt

    signal.signal(signal.SIGINT, _sigint_handler)

    try:
        with Live(render_full(), console=console, refresh_per_second=2) as live:
            # Daemon thread for display refresh only (no business logic)
            _dashboard_running = True

            def _refresh():
                while _dashboard_running:
                    try:
                        live.update(render_full())
                    except Exception:
                        pass
                    time.sleep(0.5)

            refresh_thread = threading.Thread(target=_refresh, daemon=True)
            refresh_thread.start()

            # Prevent Chrome windows from stealing keyboard focus while workers run.
            # Restores the previous GNOME focus-new-windows setting when done.
            _prev_focus_mode = prevent_focus_stealing() if (no_focus and not headless) else None

            with ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix="apply-worker") as executor:
                futures = {
                    executor.submit(
                        worker_loop,
                        worker_id=i,
                        limit=limits[i],
                        target_url=target_url,
                        min_score=min_score,
                        max_score=max_score,
                        max_age_days=max_age_days,
                        headless=headless,
                        model=model,
                        dry_run=dry_run,
                        fresh_sessions=fresh_sessions,
                        total_workers=workers,
                        no_hitl=no_hitl,
                        continuous=continuous,
                    ): i
                    for i in range(workers)
                }

                # --- Main thread event loop: Q&A input + all-blocked detection ---
                _all_blocked_prompted = False
                while not all(f.done() for f in futures):
                    # Check Q&A queue for screening questions from workers
                    try:
                        wid, questions, answer_event = _qa_queue.get(timeout=0.5)
                        _dashboard_running = False  # pause refresh thread
                        time.sleep(0.6)  # let refresh thread finish current cycle
                        live.stop()

                        answers = _prompt_user_for_qa(console, wid, questions)
                        # Store answers in Q&A knowledge base
                        from applypilot.database import store_qa
                        for q_dict, ans in zip(questions, answers):
                            if ans:
                                store_qa(q_dict["question"], ans, source="human",
                                         field_type=q_dict.get("field_type"))
                        answer_event.set()  # unblock the worker

                        live.start()
                        _dashboard_running = True
                    except queue.Empty:
                        pass

                    # Check if all workers are blocked
                    waiting = _get_waiting_count()
                    active_workers = sum(
                        1 for f in futures if not f.done()
                    )
                    if waiting > 0 and waiting >= active_workers and not _all_blocked_prompted:
                        _all_blocked_prompted = True
                        add_event(f"[bold magenta]All {waiting} active worker(s) waiting for human input[/bold magenta]", markup=True)

                    if _all_blocked_prompted and _get_waiting_count() == 0:
                        _all_blocked_prompted = False

                results: list[tuple[int, int]] = []
                for future in futures:
                    wid = futures[future]
                    try:
                        results.append(future.result())
                    except Exception:
                        logger.exception("Worker %d crashed", wid)
                        results.append((0, 0))

            total_applied = sum(r[0] for r in results)
            total_failed = sum(r[1] for r in results)

            _dashboard_running = False
            refresh_thread.join(timeout=2)
            live.update(render_full())

        totals = get_totals()
        console.print(
            f"\n[bold]Done: {total_applied} applied, {total_failed} failed "
            f"(${totals['cost']:.3f})[/bold]"
        )
        console.print(f"Logs: {config.LOG_DIR}")

    except KeyboardInterrupt:
        pass
    finally:
        _stop_event.set()
        stop_health_checks()
        kill_all_chrome()
        restore_focus_mode(_prev_focus_mode)
