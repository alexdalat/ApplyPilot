"""A job the owner pastes into the dashboard: tailored from the master resume, applied to by hand."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

from applypilot import config
from applypilot.dashboard.stages import MARKABLE_STATES
from applypilot.database import get_connection, transition_state, write_with_retry
from applypilot.discovery.url_normalize import canonicalize_application_url
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from applypilot.scoring.master_tailor import STATUS_APPROVED
from applypilot.skill_match import SKILLS_SUFFIX, sibling

# Not manual://, which tracking owns for its email stubs.
PASTED_SCHEME = "pasted://"
PASTED_SITE = "pasted"
PASTED_STRATEGY = "pasted"
PASTE_REASON = "dashboard paste"
MARK_APPLIED_REASON = "marked applied from the dashboard"
IN_PROGRESS = "in_progress"
PASTE_FIELDS = ("title", "company", "link", "description", "coverLetter")
REQUIRED_TEXT_FIELDS = ("title", "company", "description")
# Their whitespace collapses to single spaces: the title names the resume files, which the web serves by name.
ONE_LINE_FIELDS = ("title", "company")
URL_HASH_CHARS = 16
WEB_SCHEMES = ("http://", "https://")
MANUAL_STATE = "manual_only"
MANUAL_APPLY_STATUS = "manual"
APPLIED_STATES = frozenset({"applying", "applied", "responded", "interview", "offer", "rejected", "ghosted"})
# An apply_status the row may hold or move to during the LLM phase without apply having taken it.
REUSABLE_APPLY_STATUSES = (None, "failed", MANUAL_APPLY_STATUS)
RESUME_SUFFIX = ".txt"

LINKEDIN_HOST = "linkedin.com"
LINKEDIN_LISTING = "https://www.linkedin.com/jobs/view/{}"
LINKEDIN_VIEW_ID = re.compile(r"^/jobs/view/(?:[^/]*-)?(\d+)/?$")


class NotTailored(Exception):
    """The paste was refused or its resume did not pass; nothing was written."""


@dataclass(frozen=True)
class PastedJob:
    title: str
    company: str
    link: str
    description: str
    cover_letter: bool


def parse_pasted_job(data: dict) -> PastedJob:
    """Validate the dashboard's JSON payload."""
    if not isinstance(data, dict) or set(data) != set(PASTE_FIELDS):
        raise ValueError(f"paste must have exactly the keys {', '.join(PASTE_FIELDS)}")
    text = {}
    for field in ("title", "company", "link", "description"):
        if not isinstance(data[field], str):
            raise ValueError(f"{field} must be a string")
        text[field] = _collapsed(data[field]) if field in ONE_LINE_FIELDS else data[field].strip()
    for field in REQUIRED_TEXT_FIELDS:
        if not text[field]:
            raise ValueError(f"{field} is empty")
    if text["link"] and not text["link"].startswith(WEB_SCHEMES):
        raise ValueError("link must start with http:// or https://")
    if text["link"] and not urlsplit(text["link"]).hostname:
        raise ValueError("link has no host")
    if not isinstance(data["coverLetter"], bool):
        raise ValueError("coverLetter must be true or false")
    return PastedJob(text["title"], text["company"], text["link"], text["description"], data["coverLetter"])


def _collapsed(text: str) -> str:
    return " ".join(text.split())


def pasted_url(title: str, company: str, description: str) -> str:
    """Stable url for a paste with no link, from what the owner typed."""
    key = "\n".join(_collapsed(s).casefold() for s in (company, title, description))
    return PASTED_SCHEME + hashlib.sha256(key.encode()).hexdigest()[:URL_HASH_CHARS]


def _linkedin_listing(parts) -> str | None:
    host = parts.netloc.lower()
    if host != LINKEDIN_HOST and not host.endswith("." + LINKEDIN_HOST):
        return None
    job_id = parse_qs(parts.query).get("currentJobId", [""])[0]
    view = LINKEDIN_VIEW_ID.match(parts.path)
    job_id = job_id if job_id.isdigit() else (view.group(1) if view else "")
    return LINKEDIN_LISTING.format(job_id) if job_id else None


def link_candidates(link: str) -> list[str]:
    """Urls a stored row may carry for this link, most specific first; the first is the url for a new row."""
    parts = urlsplit(link)
    unfragmented = urlunsplit(parts._replace(fragment=""))
    bare = urlunsplit(parts._replace(query="", fragment="")).rstrip("/")
    candidates = [_linkedin_listing(parts), canonicalize_application_url(unfragmented), unfragmented, bare]
    return list(dict.fromkeys(c for c in candidates if c))


def _candidates(job: PastedJob) -> list[str]:
    return link_candidates(job.link) if job.link else [pasted_url(job.title, job.company, job.description)]


def find_job(conn, job: PastedJob) -> dict | None:
    """The stored row this paste is about: its url or apply url equals one of the paste's candidates."""
    for url in _candidates(job):
        row = conn.execute(
            "SELECT * FROM jobs WHERE url = ? OR application_url = ? "
            "ORDER BY url = ? DESC, tailored_resume_path IS NULL, url LIMIT 1",
            (url, url, url),
        ).fetchone()
        if row:
            return dict(row)
    return None


def blocked_reason(row: dict) -> str | None:
    """Why a paste may not touch this row: it was applied to, or apply holds it."""
    if row["applied_at"] or row["apply_status"] == "applied" or row["state"] in APPLIED_STATES:
        return f"Already applied: {row['url']}"
    if row["apply_status"] == "in_progress":
        return f"Apply in progress: {row['url']}"
    return None


def _taken_listing(conn, url: str, job: PastedJob, row: dict | None) -> dict | None:
    """The row, or another listing of the same posting, that was applied to or that apply holds."""
    keys = list(dict.fromkeys([url, *_candidates(job), *([row["application_url"]] if row and row["application_url"] else [])]))
    marks = ",".join("?" * len(keys))
    rows = conn.execute(
        f"SELECT * FROM jobs WHERE url IN ({marks}) OR application_url IN ({marks}) ORDER BY url != ?, url",
        (*keys, *keys, url),
    ).fetchall()
    return next((dict(r) for r in rows if blocked_reason(dict(r))), None)


def _reusable(row: dict | None, job: PastedJob) -> bool:
    """The row's master-era resume is current and was tailored for this same text."""
    if not row or not (row["tailored_resume_path"] or "").endswith(RESUME_SUFFIX) or not row["tailored_at"]:
        return False
    current = row["tailored_at"] >= tailor.master_changed_at(config.MASTER_RESUME_PATH)
    return current and _collapsed(row["full_description"] or "") == _collapsed(job.description)


def _mark_manual(conn, url: str, job: PastedJob) -> None:
    # Re-checked under the lock apply acquires with, so apply cannot take the job between the check and the write.
    conn.execute("BEGIN IMMEDIATE")
    row = dict(conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone())
    if taken := _taken_listing(conn, url, job, row):
        raise NotTailored(f"Apply took this job meanwhile: {taken['url']}")
    # An empty company is filled so email tracking has an employer to match.
    conn.execute(
        "UPDATE jobs SET apply_status = ?, apply_error = NULL, apply_category = NULL, agent_id = NULL, "
        "company = COALESCE(NULLIF(company, ''), ?) WHERE url = ?",
        (MANUAL_APPLY_STATUS, job.company, url),
    )
    transition_state(conn, url, MANUAL_STATE, reason=PASTE_REASON, force=True)


def _not_tailored(result: dict) -> NotTailored:
    return NotTailored(_collapsed(f"Not tailored: {result['status']}: {'; '.join(result['issues'])}"))


def _save_tailored(conn, url: str, before: dict | None, job: PastedJob, result: dict) -> None:
    """Write the row and promote the staged files in one transaction that apply's lock excludes."""
    now = datetime.now(timezone.utc).isoformat()
    # Apply takes its lock with BEGIN IMMEDIATE, so it sees either the previous files and row, or the new ones.
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
    row = dict(row) if row else None
    if taken := _taken_listing(conn, url, job, row):
        raise NotTailored(f"Apply took this job meanwhile: {taken['url']}")
    if row:
        apply_moved = (row["apply_status"] != (before or {}).get("apply_status")
                       and row["apply_status"] not in REUSABLE_APPLY_STATUSES)
        if apply_moved:
            raise NotTailored(f"Apply took this job meanwhile: {url}")
        conn.execute(
            "UPDATE jobs SET title = ?, company = ?, full_description = ?, "
            "detail_scraped_at = COALESCE(detail_scraped_at, ?), detail_error = NULL, "
            "detail_error_category = NULL, enrich_next_retry_at = NULL, apply_status = ?, apply_error = NULL, "
            "apply_category = NULL, agent_id = NULL, cover_letter_path = NULL, cover_letter_at = NULL, "
            "cover_attempts = 0 WHERE url = ?",
            (job.title, job.company, job.description, now, MANUAL_APPLY_STATUS, url),
        )
    else:
        conn.execute(
            "INSERT INTO jobs (url, title, company, site, strategy, full_description, discovered_at, "
            "detail_scraped_at, apply_status, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'enriched')",
            (url, job.title, job.company, PASTED_SITE, PASTED_STRATEGY, job.description, now, now,
             MANUAL_APPLY_STATUS),
        )
        conn.execute(
            "INSERT INTO job_state_transitions (job_url, from_state, to_state, at, reason, metadata) "
            "VALUES (?, NULL, 'enriched', ?, ?, NULL)",
            (url, now, PASTE_REASON),
        )
    for tmp, final in result["staged"]:
        os.replace(tmp, final)
    if not row or row["tailored_resume_path"] != result["path"] or (
            _collapsed(row["full_description"] or "") != _collapsed(job.description)):
        # The JD skills beside this resume came from another description; the export re-extracts them.
        sibling(Path(result["path"]), SKILLS_SUFFIX).unlink(missing_ok=True)
    tailor._mark_tailor_result(conn, url, STATUS_APPROVED, result["path"], links=result["links"],
                               attempts=result["attempts"], now=now)
    transition_state(conn, url, MANUAL_STATE, reason=PASTE_REASON, force=True)


def _tailor(conn, url: str, row: dict | None, job: PastedJob, master, profile: dict) -> None:
    base = row or {"url": url, "site": PASTED_SITE, "strategy": PASTED_STRATEGY, "location": None,
                   "fit_score": None, "application_url": None, "apply_status": None}
    job_dict = {**base, "title": job.title, "company": job.company, "full_description": job.description}
    tailor.TAILORED_DIR.mkdir(parents=True, exist_ok=True)
    staging: list[Path] = []
    try:
        result = tailor._tailor_one_job(job_dict, master, profile, staging)
        if result["status"] != STATUS_APPROVED:
            raise _not_tailored(result)
        write_with_retry(conn, _save_tailored, conn, url, row, job, result)
    finally:
        for tmp in staging:
            tmp.unlink(missing_ok=True)


def _write_cover_letter(conn, row: dict, profile: dict) -> str | None:
    """Write the job's letter; returns why it failed, the resume stays either way."""
    # cover_letter imports llm, which reads the environment at import: load_env must run first.
    from applypilot.scoring import cover_letter

    cover_letter.COVER_LETTER_DIR.mkdir(parents=True, exist_ok=True)
    try:
        resume_text = Path(row["tailored_resume_path"]).read_text(encoding="utf-8")
        result = cover_letter._cover_one_job(row, resume_text, profile)
    except Exception as e:  # reported to the owner as the paste's coverError, as run_cover_letters records it
        result = {"pdf_path": None, "error": str(e)}
    write_with_retry(conn, cover_letter._mark_cover_result, conn, row["url"], result["pdf_path"],
                     error=result.get("error"))
    return result.get("error") or None


def find_paste(job: PastedJob) -> tuple[str, dict | None]:
    """The url this paste tailors and its stored row, if any."""
    row = find_job(get_connection(), job)
    return (row["url"] if row else _candidates(job)[0]), row


def refuse_taken(url: str, row: dict | None, job: PastedJob) -> None:
    """Raise NotTailored when the posting was applied to or apply holds it."""
    conn = get_connection()
    taken = _taken_listing(conn, url, job, row)
    conn.commit()  # end the read transaction before the LLM phase
    if taken:
        raise NotTailored(blocked_reason(taken))


def resolve_paste(job: PastedJob) -> tuple[str, dict | None]:
    """`find_paste`, refused when apply took the posting."""
    url, row = find_paste(job)
    refuse_taken(url, row, job)
    return url, row


def tailor_resolved(url: str, row: dict | None, job: PastedJob) -> None:
    """Store a resume for the resolved paste: the current one when it was tailored for this text, else a new one."""
    conn = get_connection()
    if _reusable(row, job):
        write_with_retry(conn, _mark_manual, conn, url, job)
    else:
        _tailor(conn, url, row, job, load_master(config.MASTER_RESUME_PATH), config.load_profile())


def saved_job(url: str) -> dict:
    return dict(get_connection().execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone())


def write_letter(url: str) -> str | None:
    """Write the cover letter for a tailored job; returns why it failed, the resume stays either way."""
    return _write_cover_letter(get_connection(), saved_job(url), config.load_profile())


def tailor_pasted_job(job: PastedJob) -> dict:
    """Tailor a resume (and the letter when asked) for a pasted job; returns its url, page stem and letter error."""
    url, row = resolve_paste(job)
    tailor_resolved(url, row, job)
    saved = saved_job(url)
    cover_error = write_letter(url) if job.cover_letter and not saved["cover_letter_path"] else None
    return {"url": url, "stem": Path(saved["tailored_resume_path"]).stem, "coverError": cover_error}


def _mark_applied(conn, url: str) -> None:
    # Re-checked under the lock apply acquires with, so apply cannot take the job between the check and the write.
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT state, apply_status FROM jobs WHERE url = ?", (url,)).fetchone()
    if row is None:
        raise LookupError(f"no job with url {url!r}")
    if row["state"] not in MARKABLE_STATES or row["apply_status"] == IN_PROGRESS:
        raise ValueError(f"Not markable: {row['state']}")
    conn.execute(
        "UPDATE jobs SET apply_status = 'applied', applied_at = ?, apply_error = NULL, agent_id = NULL, "
        "apply_category = 'applied' WHERE url = ?",
        (datetime.now(timezone.utc).isoformat(), url),
    )
    transition_state(conn, url, "applied", reason=MARK_APPLIED_REASON, force=True)


def mark_manual_applied(url: str) -> None:
    """Record that the owner submitted an application by hand."""
    conn = get_connection()
    write_with_retry(conn, _mark_applied, conn, url)
