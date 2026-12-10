"""Resume tailoring: select and reword bullets from the LaTeX master resume per job, then compile a one-page PDF."""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from applypilot import config
from applypilot.config import MASTER_RESUME_PATH, TAILORED_DIR, load_profile, tailored_document
from applypilot.dashboard.locks import Busy, try_lock
from applypilot.dashboard.paths import job_id
from applypilot.employer import DIRECT_EMPLOYER_STRATEGIES, ats_tenant
from applypilot.database import (
    get_connection,
    get_jobs_by_stage,
    live_posting_clause,
    transition_state,
    write_with_retry,
)
from applypilot.claude_cli import ClaudeCliClient, ClaudeCliError
from applypilot.scoring.master_resume import Master, load_master, to_plain_text
from applypilot.scoring.master_tailor import (
    STATUS_APPROVED,
    TailorOutcome,
    tailor_to_master,
    tailored_master,
    with_links,
)

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5  # max cross-run retries before giving up
# Re-tailoring stops once an application is underway: past these states the resume was already sent.
RETAILOR_STATES = ("tailored", "ready_to_apply")
RETAILOR_APPLY_STATUSES = (None, "failed")
STAGING_SUFFIX = ".retailor-tmp"
# Quota, auth and timeout failures of the CLI say nothing about the job; every later call would hit them too.
CLI_OUTAGE_ERRORS = (ClaudeCliError, subprocess.TimeoutExpired)
JOB_LOCKS_DIR = "locks"
BUSY_REASON = "another run is tailoring it"
MOVED_ON_REASON = "apply took the job meanwhile"
# The transition reason of a successful tailoring.
TAILORED_REASON = "tailored OK"


class JobBusy(Exception):
    """Another process is tailoring this job."""


@contextmanager
def job_lock(url: str):
    """Hold the job's tailoring lock without waiting; raises JobBusy when another process holds it.

    Every tailoring path takes it, so two runs never spend quota on one job or race on its files.
    """
    try:
        with try_lock(config.APP_DIR / JOB_LOCKS_DIR / f"tailor-{job_id(url)}.lock"):
            yield
    except Busy:
        raise JobBusy(url) from None

# ── Batch Entry Point ────────────────────────────────────────────────────

def resolve_company_key(job: dict) -> str | None:
    """Return a lowercase company key for cap logic, or None if exempt.

    Resolution order:
      1. The extracted ``company`` column when populated.
      2. The ATS-tenant slug embedded in ``application_url`` for any
         job that points at a known direct-employer ATS (Greenhouse,
         Lever, Ashby, Workday). This catches the LinkedIn-aggregator
         case where ``company`` is NULL but the apply URL clearly
         identifies the employer (e.g. a LinkedIn listing whose Apply
         button resolves to job-boards.greenhouse.io/{slug}/...).
      3. Direct-employer ``site`` (the existing fallback for the API
         scrapers).
    """
    co = (job.get("company") or "").strip().lower()
    if co:
        return co

    # 2) ATS-tenant extraction from application_url. Works regardless
    # of whether the discovery strategy was an aggregator or direct.
    tenant = ats_tenant(job.get("application_url"))
    if tenant:
        return tenant

    # 3) Direct-employer site fallback.
    strategy = (job.get("strategy") or "").lower()
    if strategy in DIRECT_EMPLOYER_STRATEGIES:
        site = (job.get("site") or "").strip().lower()
        if site:
            return site
    return None


def display_company(job: dict) -> str:
    """Best-known employer name for LLM prompts, or '' if unknown.

    ``site`` is the discovery source — for aggregator listings (LinkedIn,
    Indeed, ...) it is NOT the employer and must never be presented as one.
    Prefers the ``company`` column's original casing; falls back to the
    lowercase ATS-tenant slug / direct-employer site from
    ``resolve_company_key``.
    """
    company = (job.get("company") or "").strip()
    if company:
        return company
    return resolve_company_key(job) or ""


def _name_parts(profile: dict) -> tuple[str, str]:
    """Return (first, last) name parts from profile, sanitized for filenames.

    Prefers preferred_name for the given-name half when available (e.g. "Jordan"
    from "Jordan Alexander Lee") so generated filenames match the
    candidate's public-facing name.
    """
    personal = profile.get("personal", {})
    preferred = (personal.get("preferred_name") or "").strip()
    full = (personal.get("full_name") or "").strip()
    parts = [p for p in re.split(r"\s+", full) if p] if full else []

    first_raw = preferred or (parts[0] if parts else "")
    last_raw = parts[-1] if len(parts) > 1 else ""
    first = re.sub(r"[^\w]", "", first_raw)
    last = re.sub(r"[^\w]", "", last_raw)
    return (first, last)


def _extract_keywords(job: dict, profile: dict, limit: int = 12) -> list[str]:
    """Extract ATS-relevant keywords from the job description.

    Returns the job title followed by any candidate boundary skills that
    appear in the title or description. Populated into DOCX
    core_properties.keywords so recruiters / ATS scanning document
    properties see a relevant keyword cloud.
    """
    result: list[str] = []
    title = (job.get("title") or "").strip()
    if title:
        result.append(title)

    boundary = profile.get("skills_boundary", {})
    skills: list[str] = []
    for items in boundary.values():
        if isinstance(items, list):
            skills.extend(s for s in items if isinstance(s, str) and s)

    desc_head = (job.get("full_description") or "")[:4000].lower()
    combined = f"{title.lower()} {desc_head}"

    for skill in skills:
        if len(result) >= limit:
            break
        if skill.lower() in combined and skill not in result:
            result.append(skill)

    return result


def _file_prefix(job: dict, profile: dict) -> str:
    """FirstName_LastName_JobTitle_hash (Jobscan §3); the hash keeps a title unique across employers."""
    first, last = _name_parts(profile)
    # ASCII: the web app serves documents and pages only under ASCII names.
    safe_title = re.sub(r"[^\w\s-]", "", job.get("title") or "untitled", flags=re.ASCII)[:50].strip().replace(" ", "_")
    url_hash = hashlib.md5(job["url"].encode()).hexdigest()[:8]
    if first and last:
        return f"{first}_{last}_{safe_title}_{url_hash}"
    if first:
        return f"{first}_{safe_title}_{url_hash}"
    safe_site = re.sub(r"[^\w\s-]", "", job["site"])[:20].strip().replace(" ", "_")
    return f"{safe_site}_{safe_title}_{url_hash}"


def _pdf_metadata(job: dict, profile: dict) -> dict:
    personal = profile.get("personal", {})
    full_name = personal.get("full_name") or personal.get("preferred_name") or ""
    job_title = (job.get("title") or "").strip()[:150]
    site = (job.get("site") or "").strip()[:80]
    return {
        "title": f"Resume — {full_name} for {job_title}" if full_name else f"Resume — {job_title}",
        "subject": job_title,
        "author": full_name,
        "category": "Resume",
        "keywords": _extract_keywords(job, profile),
        "comments": (
            f"Customized for: {job_title}\n"
            f"Source: {site}\n"
            f"Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
        ),
    }


def _profile_links(profile: dict) -> list[str]:
    portfolio = profile.get("personal", {}).get("portfolio_url")
    return [portfolio] if portfolio else []


def _report(outcome: TailorOutcome) -> dict:
    layout = outcome.layout
    return {
        "status": outcome.status,
        "attempts": outcome.llm_calls,
        "rounds": outcome.rounds,
        "pages": layout.pages if layout else None,
        "entry_lines": layout.entry_lines if layout else None,
        "selection": [
            {"id": e.entry_id, "relevance": e.relevance, "bullets": [b.index for b in e.bullets]}
            for e in (outcome.draft.entries if outcome.draft else [])
        ],
        "added_by_fill": outcome.added,
        "links": outcome.links,
        "issues": outcome.issues,
    }


def _staged_name(path: Path) -> Path:
    """Temporary sibling of `path`; same directory, so promoting it is an atomic rename."""
    return path.with_name(f".{path.name}{STAGING_SUFFIX}")


def _tailor_one_job(job: dict, master: Master, profile: dict, staging: list[Path] | None = None) -> dict:
    """Tailor the master resume for a single job. Safe to call from multiple threads.

    With `staging`, nothing apply reads is touched: an approved result's files are written under temporary
    names (recorded in `staging` and in the result's ``staged`` pairs) for the caller to promote, and a failed
    result writes nothing.
    """
    from applypilot.scoring.pdf import _set_pdf_metadata

    prefix = _file_prefix(job, profile)
    txt_path = TAILORED_DIR / f"{prefix}.txt"
    staged: list[tuple[Path, Path]] = []

    def target(final: Path) -> Path:
        if staging is None:
            return final
        tmp = _staged_name(final)
        staging.append(tmp)
        staged.append((tmp, final))
        return tmp

    with tempfile.TemporaryDirectory(prefix="applypilot_tex_") as work_dir:
        outcome = tailor_to_master(
            master, job, display_company(job), ClaudeCliClient(), Path(work_dir), prefix, _profile_links(profile)
        )
        if staging is not None and outcome.status != STATUS_APPROVED:
            log.warning("Re-tailor of %s did not pass (%s): %s", (job.get("title") or "")[:40],
                        outcome.status, "; ".join(outcome.issues))
            return _tailor_result(job, outcome, txt_path, None, [])

        job_text = (
            f"Title: {job['title']}\n"
            f"Company: {display_company(job) or 'unknown'}\n"
            f"Source: {job['site']}\n"
            f"Location: {job.get('location', 'N/A')}\n"
            f"Score: {job.get('fit_score', 'N/A')}\n"
            f"URL: {job['url']}\n\n"
            f"{job.get('full_description', '')}"
        )
        target(TAILORED_DIR / f"{prefix}_JOB.txt").write_text(job_text, encoding="utf-8")
        target(TAILORED_DIR / f"{prefix}_REPORT.json").write_text(json.dumps(_report(outcome), indent=2), encoding="utf-8")
        pdf_path = None
        if outcome.status == STATUS_APPROVED:
            shutil.copy(outcome.tex_path, target(TAILORED_DIR / f"{prefix}.tex"))
            pdf_path = tailored_document(txt_path, "pdf")
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_out = target(pdf_path)
            shutil.copy(outcome.pdf_path, pdf_out)
            _set_pdf_metadata(str(pdf_out), _pdf_metadata(job, profile))
        if outcome.draft:
            text = to_plain_text(tailored_master(with_links(master, outcome.links), outcome.draft))
            target(txt_path).write_text(text, encoding="utf-8")

    return _tailor_result(job, outcome, txt_path, pdf_path, staged)


def _tailor_result(
    job: dict, outcome: TailorOutcome, txt_path: Path, pdf_path: Path | None, staged: list[tuple[Path, Path]],
) -> dict:
    return {
        "url": job["url"],
        "path": str(txt_path),
        "pdf_path": str(pdf_path) if pdf_path else None,
        "title": job["title"],
        "site": job["site"],
        "status": outcome.status,
        "attempts": outcome.llm_calls,
        "links": outcome.links,
        "issues": outcome.issues,
        "staged": staged,
    }


def _mark_tailor_result(
    conn,
    url: str,
    status: str,
    path: str | None,
    *,
    attempts: int | None = None,
    now: str | None = None,
    links: list[str] | None = None,
) -> None:
    """Persist one tailor result to the DB and emit a state transition.

    Extracted from the inner ``_flush_tailor_results`` so that tests can
    call it directly without running the full LLM pipeline.

    ``status`` should be one of: ``"approved"``,
    ``"failed_fit"``, ``"error"``.
    """
    if now is None:
        now = datetime.now(timezone.utc).isoformat()

    if status == "approved":
        # Atomic: write path AND increment counter in one UPDATE.
        # transition_state fires after — if it raises (rare), path+count are
        # already written so state drift is recoverable via backfill.
        conn.execute(
            "UPDATE jobs SET tailored_resume_path=?, tailored_at=?, tailored_resume_links=?, "
            "tailor_attempts=COALESCE(tailor_attempts,0)+1 WHERE url=?",
            (path, now, json.dumps(links or []), url),
        )
        transition_state(
            conn, url, "tailored",
            reason=TAILORED_REASON,
            metadata={"attempts": attempts, "filename": os.path.basename(path) if path else None},
            force=True,
        )
    else:
        conn.execute(
            "UPDATE jobs SET tailor_attempts = COALESCE(tailor_attempts, 0) + 1 "
            "WHERE url = ?",
            (url,),
        )
        transition_state(
            conn, url, "tailor_failed",
            reason=status,
            metadata={"attempts": attempts},
            force=True,
        )


def _lock_free_jobs(jobs: list[dict], held: ExitStack) -> list[dict]:
    """The jobs whose tailoring lock this process now holds in `held`; the rest are skipped, spending nothing."""
    free = []
    for job in jobs:
        try:
            held.enter_context(job_lock(job["url"]))
        except JobBusy:
            log.info("Skipped %s: %s", (job.get("title") or "")[:40], BUSY_REASON)
            continue
        free.append(job)
    return free


def _tailor_batch(
    jobs: list[dict], master: Master, profile: dict, workers: int, staging: list[Path] | None = None,
    held: ExitStack | None = None,
) -> tuple[list[dict], BaseException | None]:
    """Tailor each job, in parallel when workers > 1; a job that raises becomes an ``error`` result.

    With `held`, each job's lock is taken into it first and a job another process holds is left out of the
    results; the caller keeps `held` open until the results are saved. A Claude CLI outage stops the batch:
    jobs not yet started are skipped and the outage is returned alongside the results in hand, so the caller
    can save those before raising it.
    """
    if held is not None:
        jobs = _lock_free_jobs(jobs, held)
    t0 = time.time()
    completed = 0
    results: list[dict] = []
    outage: BaseException | None = None

    def record(job: dict, run) -> None:
        nonlocal completed, outage
        try:
            result = run()
        except CLI_OUTAGE_ERRORS as e:
            log.error("Claude CLI failed on %s; stopping the batch -- %s", (job.get("title") or "")[:40], e)
            outage = outage or e
            return
        except Exception as e:
            result = {
                "url": job["url"], "title": job.get("title") or "", "site": job["site"],
                "status": "error", "attempts": 0, "path": None, "pdf_path": None, "staged": [], "issues": [str(e)],
            }
            log.error("[ERROR] %s -- %s", (job.get("title") or "")[:40], e)
        completed += 1
        results.append(result)
        elapsed = time.time() - t0
        rate = completed / elapsed if elapsed > 0 else 0
        log.info(
            "%d/%d [%s] attempts=%s | %.1f jobs/min | %s",
            completed, len(jobs), result["status"].upper(),
            result.get("attempts", "?"), rate * 60,
            (result.get("title") or "")[:40],
        )

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_tailor_one_job, job, master, profile, staging): job for job in jobs}
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                record(futures[future], future.result)
                if outage:
                    for pending in futures:
                        pending.cancel()
    else:
        for job in jobs:
            record(job, lambda: _tailor_one_job(job, master, profile, staging))
            if outage:
                break

    return results, outage


def cap_window_clause(max_age_days: int | None) -> tuple[str, list]:
    """SQL suffix limiting a per-company cap count to the stage's age window; 0 counts every age, like the stage."""
    from applypilot.config import DEFAULTS
    if max_age_days is None:
        max_age_days = DEFAULTS["max_job_age_days"]
    if max_age_days <= 0:
        return "", []
    # datetime() normalizes the stored ISO-8601 'T...+00:00' form so it compares as a timestamp.
    return " AND datetime(discovered_at) > datetime('now', ?)", [f"-{max_age_days} days"]


@dataclass(frozen=True)
class TailorBatch:
    jobs: list[dict]
    eligible: int
    over_cap: int


def _under_company_cap(conn, jobs: list[dict], max_age_days: int | None) -> tuple[list[dict], int]:
    """Jobs kept by the per-company tailor cap, in order, and how many it skipped.

    Existing tailored docs count against the cap, bucketed by the same resolve_company_key as new
    jobs; jobs it can't bucket (aggregator listings with no known employer) are exempt.
    """
    cap = config.DEFAULTS["max_tailored_per_company"]
    window, window_params = cap_window_clause(max_age_days)
    tailored_rows = conn.execute(
        f"SELECT company, application_url, strategy, site FROM jobs WHERE tailored_resume_path IS NOT NULL{window}",
        window_params,
    ).fetchall()
    counts = Counter(key for key in (resolve_company_key(dict(r)) for r in tailored_rows) if key)
    kept: list[dict] = []
    for job in jobs:
        key = resolve_company_key(job)
        if key is not None:
            if counts[key] >= cap:
                continue
            counts[key] += 1
        kept.append(job)
    return kept, len(jobs) - len(kept)


def select_tailor_batch(conn, min_score: int, limit: int, max_age_days: int | None) -> TailorBatch:
    """The jobs a tailor run takes: the first `limit` eligible (0 = all) that the per-company cap keeps.

    `over_cap` counts the cap's skips across every eligible job, so it is not cut at `limit`.
    """
    eligible = get_jobs_by_stage(conn=conn, stage="pending_tailor", min_score=min_score,
                                 max_age_days=max_age_days, limit=0)
    _, over_cap = _under_company_cap(conn, eligible, max_age_days)
    jobs, _ = _under_company_cap(conn, eligible[:limit] if limit > 0 else eligible, max_age_days)
    return TailorBatch(jobs=jobs, eligible=len(eligible), over_cap=over_cap)


def _status_counts(results: list[dict]) -> dict[str, int]:
    stats: dict[str, int] = {"approved": 0, "failed_fit": 0, "error": 0}
    for r in results:
        stats[r["status"]] = stats.get(r["status"], 0) + 1
    return stats


def run_tailoring(min_score: int | None = None, limit: int = 20, workers: int = 1,
                  doc_format: str = "pdf", max_age_days: int | None = None) -> dict:
    """Generate tailored resumes for high-scoring jobs.

    Args:
        min_score: Minimum fit_score to tailor for (default from config).
        limit: Maximum jobs to process.
        workers: Parallel LLM threads (default 1 = sequential).
        doc_format: Must be "pdf"; the LaTeX master compiles to PDF only.
        max_age_days: Skip jobs older than this (default from config).

    Returns:
        {"approved": int, "failed": int, "errors": int, "elapsed": float}
    """
    from applypilot.config import DEFAULTS
    if min_score is None:
        min_score = DEFAULTS["min_score"]
    if doc_format != "pdf":
        raise ValueError(f"Master-resume tailoring renders PDF only, got doc_format={doc_format!r}")
    if not MASTER_RESUME_PATH.exists():
        raise FileNotFoundError(
            f"Master resume not found at {MASTER_RESUME_PATH}. Tailoring needs the LaTeX master "
            "(symlink or copy it to that path)."
        )

    profile = load_profile()
    master = load_master(MASTER_RESUME_PATH)
    conn = get_connection()

    batch = select_tailor_batch(conn, min_score, limit, max_age_days)
    if batch.over_cap:
        log.info("Tailor cap: %d eligible job(s) are at companies at/over %d tailored.",
                 batch.over_cap, DEFAULTS["max_tailored_per_company"])
    jobs = batch.jobs

    conn.commit()  # Close read transaction before long LLM phase

    if not jobs:
        log.info("No untailored jobs with score >= %d (after per-company cap).", min_score)
        return {"approved": 0, "failed": 0, "errors": 0, "elapsed": 0.0}

    TAILORED_DIR.mkdir(parents=True, exist_ok=True)
    log.info("Tailoring resumes for %d jobs (score >= %d, workers=%d)...", len(jobs), min_score, workers)
    t0 = time.time()

    def _flush_tailor_results(conn, results, now):
        for r in results:
            # Apply finds the PDF from this .txt path via config.tailored_document.
            _mark_tailor_result(
                conn, r["url"], r["status"], r.get("path"), links=r.get("links"),
                attempts=r.get("attempts"), now=now,
            )

    with ExitStack() as held:
        results, outage = _tailor_batch(jobs, master, profile, workers, held=held)
        # Persist to DB: increment attempt counter for ALL, save path only for approved
        now = datetime.now(timezone.utc).isoformat()
        write_with_retry(conn, _flush_tailor_results, conn, results, now)
    stats = _status_counts(results)
    if outage:
        raise outage

    elapsed = time.time() - t0
    log.info(
        "Tailoring done in %.1fs: %d approved, %d failed_fit, %d errors",
        elapsed,
        stats.get("approved", 0),
        stats.get("failed_fit", 0),
        stats.get("error", 0),
    )

    return {
        "approved": stats.get("approved", 0),
        "failed": stats.get("failed_fit", 0),
        "errors": stats.get("error", 0),
        "elapsed": elapsed,
    }


def master_changed_at(master_path: Path) -> str:
    """When the master resume file last changed, in the ISO-8601 UTC form `tailored_at` uses."""
    return datetime.fromtimestamp(master_path.stat().st_mtime, timezone.utc).isoformat()


def _retailor_jobs(conn, urls: list[str] | None) -> list[dict]:
    states = ",".join("?" * len(RETAILOR_STATES))
    # Only master-era resumes (.txt); older .docx tailoring predates the master and has no plain text to restore.
    base = f"SELECT * FROM jobs WHERE tailored_resume_path LIKE '%.txt' AND state IN ({states})"
    if urls is None:
        # A named job is re-tailored even when expired; the batch spends no quota on postings the dashboard hides.
        live, live_params = live_posting_clause()
        rows = conn.execute(f"{base} AND tailored_at < ? AND {live} ORDER BY fit_score DESC",
                            (*RETAILOR_STATES, master_changed_at(MASTER_RESUME_PATH), *live_params)).fetchall()
        return [dict(r) for r in rows]
    marks = ",".join("?" * len(urls))
    rows = [dict(r) for r in conn.execute(f"{base} AND url IN ({marks})", (*RETAILOR_STATES, *urls)).fetchall()]
    missing = set(urls) - {r["url"] for r in rows}
    if missing:
        raise ValueError(
            f"Not re-tailorable (no master-tailored .txt resume, or state not in {', '.join(RETAILOR_STATES)}): "
            f"{', '.join(sorted(missing))}"
        )
    return rows


def _kept_reason(result: dict) -> str:
    return f"{result['status']}: {'; '.join(result.get('issues') or [])}"


def run_retailoring(urls: list[str] | None = None, workers: int = 1, lock_jobs: bool = True) -> dict:
    """Re-tailor jobs from the current master: the given urls, else every job tailored before the master last changed.

    An approved resume replaces the old one and clears the cover letter so the cover stage rewrites it
    from the new resume. A failed re-tailor keeps the previous resume and state, and so does a job that
    apply took on while it was being re-tailored (counted as skipped). Apply may read a job's files at any
    moment, so the new set is written under temporary names and renamed into place only inside the
    transaction that confirms the job is still re-tailorable. Each job is locked while it is re-tailored
    (`job_lock`) unless the caller already holds its lock (`lock_jobs=False`); a job another process holds is
    skipped. ``kept`` maps each job that kept its previous resume to why.
    """
    profile = load_profile()
    master = load_master(MASTER_RESUME_PATH)
    conn = get_connection()
    jobs = _retailor_jobs(conn, urls)
    conn.commit()
    if not jobs:
        log.info("No tailored jobs older than the master resume.")
        return {"approved": 0, "failed": 0, "errors": 0, "skipped": 0, "elapsed": 0.0, "kept": {}}

    log.info("Re-tailoring %d jobs from the current master (workers=%d)...", len(jobs), workers)
    t0 = time.time()
    staging: list[Path] = []
    with ExitStack() as held:
        try:
            results, outage = _tailor_batch(jobs, master, profile, workers, staging, held if lock_jobs else None)
            by_url = {job["url"]: job for job in jobs}
            now = datetime.now(timezone.utc).isoformat()
            for r in results:
                if r["status"] != STATUS_APPROVED:
                    log.warning("Kept the previous resume for %s (%s)", r["title"][:40], r["status"])

            approved = [r for r in results if r["status"] == STATUS_APPROVED]
            moved_on: list[dict] = []
            promoted: set[str] = set()

            def _flush(conn, approved):
                moved_on.clear()  # write_with_retry reruns the whole batch after a lock
                # Apply takes its lock with BEGIN IMMEDIATE, so holding the write lock from the check through the
                # renames means apply sees either the previous files with the previous row, or the new ones.
                conn.execute("BEGIN IMMEDIATE")
                for r in approved:
                    # Apply selects jobs by apply_status, not state, so it may have taken this one during the LLM phase.
                    state, apply_status = conn.execute(
                        "SELECT state, apply_status FROM jobs WHERE url=?", (r["url"],)
                    ).fetchone()
                    # An apply_status the job already had when it was selected (e.g. 'manual') is not a move.
                    apply_moved = (apply_status != by_url[r["url"]]["apply_status"]
                                   and apply_status not in RETAILOR_APPLY_STATUSES)
                    if state not in RETAILOR_STATES or apply_moved:
                        moved_on.append(r)
                        continue
                    _mark_tailor_result(conn, r["url"], r["status"], r["path"], links=r["links"],
                                        attempts=r["attempts"], now=now)
                    conn.execute(
                        "UPDATE jobs SET cover_letter_path=NULL, cover_letter_at=NULL, cover_attempts=0 WHERE url=?",
                        (r["url"],),
                    )
                    if r["url"] not in promoted:
                        for tmp, final in r["staged"]:
                            os.replace(tmp, final)
                        promoted.add(r["url"])

            write_with_retry(conn, _flush, conn, approved)
        finally:
            for tmp in staging:
                tmp.unlink(missing_ok=True)
    for r in moved_on:
        log.warning("Kept the previous resume for %s (%s)", r["title"][:40], MOVED_ON_REASON)
    if outage:
        raise outage
    kept = {r["url"]: _kept_reason(r) for r in results if r["status"] != STATUS_APPROVED}
    kept |= {r["url"]: MOVED_ON_REASON for r in moved_on}
    finished = {r["url"] for r in results}
    kept |= {job["url"]: BUSY_REASON for job in jobs if job["url"] not in finished}
    stats = _status_counts(results)
    approved_count = stats["approved"] - len(moved_on)
    elapsed = time.time() - t0
    log.info("Re-tailoring done in %.1fs: %d approved, %d failed_fit, %d errors, %d skipped",
             elapsed, approved_count, stats["failed_fit"], stats["error"], len(moved_on))
    return {"approved": approved_count, "failed": stats["failed_fit"], "errors": stats["error"],
            "skipped": len(moved_on), "elapsed": elapsed, "kept": kept}
