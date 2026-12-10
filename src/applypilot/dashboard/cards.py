"""pipeline.json: the funnel and one card per unexpired job, in its dashboard stage and tab."""

from __future__ import annotations

from collections.abc import Set
from datetime import UTC, date, datetime
from pathlib import Path

from applypilot import config
from applypilot.dashboard.documents import candidate_name, documents
from applypilot.dashboard.paths import job_id, now_iso, utc_iso
from applypilot.dashboard.stages import ALWAYS_SHOWN_STAGES, MARKABLE_STATES, STAGE_META, classify_job
from applypilot.database import get_connection, live_posting_clause
from applypilot.employer import employer_name
from applypilot.scoring.tailor import RETAILOR_STATES, master_changed_at
from applypilot.skill_dashboard import preview_stem, tailored_jobs

PIPELINE_VERSION = 3
PREVIEW_CHARS = 280
KEYWORDS_CHARS = 120
REASONING_CHARS = 200
IN_PROGRESS = "in_progress"

# Each step counts the listed jobs whose column is set; None counts them all.
FUNNEL = (
    ("Discovered", None, "#64748b"),
    ("Enriched", "full_description", "#3b82f6"),
    ("Scored", "fit_score", "#f59e0b"),
    ("Tailored", "tailored_resume_path", "#14b8a6"),
    ("Cover Letter", "cover_letter_path", "#06b6d4"),
    ("Applied", "applied_at", "#10b981"),
)

LEGACY_COVER_SUFFIX = ".docx"
POSTED_DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y")

_PIPELINE_COLUMNS = f"""
    url, title, salary, location, site, strategy, company, substr(full_description, 1, {PREVIEW_CHARS}) AS full_description,
    application_url, detail_error, fit_score, score_reasoning, tailored_resume_path, tailored_at, tailor_attempts,
    cover_letter_path, applied_at, apply_status, apply_error, discovered_at, posted_at, tracking_status,
    apply_category, eligibility, state
"""


def skill_stem(row, skill_pages: Set[str]) -> str | None:
    """Tailored jobs link once their skill page is written; untailored scored jobs link to a master-resume preview."""
    tailored_path = row["tailored_resume_path"]
    if tailored_path:
        stem = Path(tailored_path).stem
        return stem if tailored_path.endswith(".txt") and stem in skill_pages else None
    if row["fit_score"] is None or not (row["full_description"] or "").strip():
        return None
    return preview_stem(row["url"])


def cover_letter_text(path: str | None) -> str | None:
    """Plain text of the job's cover letter; None when it has none or it is a pre-master .docx with no .txt copy."""
    if not path or path.endswith(LEGACY_COVER_SUFFIX):
        return None
    return Path(path).with_suffix(".txt").read_text(encoding="utf-8")


def posted_at(value: str | None) -> str | None:
    """Scraper-reported posting time as ISO 8601: a bare date, or a UTC datetime when the source carried a time."""
    if not value:
        return None
    for date_format in POSTED_DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue
    try:
        posted = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"unrecognized posted_at format: {value!r}") from None
    if posted.tzinfo is None:
        raise ValueError(f"posted_at has no timezone: {value!r}")
    return posted.astimezone(UTC).isoformat()


def local_day(value: str) -> date:
    """Host-local calendar day of an ISO timestamp; a bare ISO date is that day as written."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError(f"timestamp has no timezone: {value!r}")
    return moment.astimezone().date()


def announced_on(posted: str | None, discovered_at: str | None) -> str:
    """Host-local day the job was announced: the earlier of its posting and discovery days.

    The stage queues order by the UTC day (database._ANNOUNCED_DAY); this one is for display,
    so it is the calendar day the owner sees on the dashboard host.
    """
    if not discovered_at:
        raise ValueError("job has no discovery time")
    days = [local_day(discovered_at)]
    posted = posted_at(posted)
    if posted:
        days.append(local_day(posted))
    return min(days).isoformat()


def tailoring(job: dict, master_at: str) -> dict:
    tailored_at = job["tailored_at"]
    return {
        "at": tailored_at,
        "outdated": tailored_at < master_at,
        "retailorable": job["state"] in RETAILOR_STATES,
    }


class _TailoredDocs:
    """Card fields only tailored jobs carry; the profile and master are read once, and only when one exists."""

    def __init__(self):
        self.urls = {job["url"] for job in tailored_jobs()}
        self._name: tuple[str, str] | None = None
        self._master_at: str | None = None

    def fields(self, row) -> dict:
        if row["url"] not in self.urls:
            return {"resume": None, "letter": None, "tailoring": None}
        if self._name is None:
            self._name = candidate_name()
            self._master_at = master_changed_at(config.MASTER_RESUME_PATH)
        job = dict(row)
        resume, letter = documents(job, self._name)
        return {"resume": resume, "letter": letter, "tailoring": tailoring(job, self._master_at)}


def email_timelines() -> dict[str, list[dict]]:
    """The emails tracking stored on each job, oldest first; placeholders (noise, unmatched) hold none."""
    rows = get_connection().execute(
        "SELECT job_url, received_at, classification, subject FROM tracking_emails "
        "WHERE job_url IN (SELECT url FROM jobs) ORDER BY datetime(received_at), email_id"
    ).fetchall()
    timelines: dict[str, list[dict]] = {}
    for row in rows:
        timelines.setdefault(row["job_url"], []).append(
            {"at": utc_iso(row["received_at"]), "kind": row["classification"], "subject": row["subject"] or ""}
        )
    return timelines


def _job_card(row, skill_pages: Set[str], tailored: _TailoredDocs, emails: dict[str, list[dict]]) -> dict:
    stage, tab = classify_job(row)
    reasoning = (row["score_reasoning"] or "").split("\n")
    return {
        "id": job_id(row["url"]),
        "url": row["url"],
        "title": row["title"] or "Untitled",
        "company": employer_name(dict(row)),
        "site": row["site"] or "",
        "location": row["location"] or "",
        "salary": row["salary"] or "",
        "score": row["fit_score"],
        "stage": stage,
        "tab": tab,
        "alwaysShown": stage in ALWAYS_SHOWN_STAGES,
        "keywords": reasoning[0][:KEYWORDS_CHARS],
        "reasoning": reasoning[1][:REASONING_CHARS] if len(reasoning) > 1 else "",
        "preview": row["full_description"] or "",
        "applicationUrl": row["application_url"] or "",
        "skillStem": skill_stem(row, skill_pages),
        "coverLetter": cover_letter_text(row["cover_letter_path"]),
        "postedAt": posted_at(row["posted_at"]),
        "discoveredAt": row["discovered_at"],
        "announcedOn": announced_on(row["posted_at"], row["discovered_at"]),
        "appliedAt": utc_iso(row["applied_at"]),
        **tailored.fields(row),
        "markable": row["state"] in MARKABLE_STATES and row["apply_status"] != IN_PROGRESS,
        "emails": emails.get(row["url"], []),
    }


def _funnel_count(rows: list, column: str | None) -> int:
    return len(rows) if column is None else sum(row[column] is not None for row in rows)


def pipeline_snapshot(skill_pages: Set[str] = frozenset()) -> dict:
    """Funnel counts plus every unexpired job in its dashboard stage and tab, best fit first.

    A tailored job links to its skill page only when its stem is in `skill_pages`.
    """
    live, params = live_posting_clause()
    rows = get_connection().execute(f"""
        SELECT {_PIPELINE_COLUMNS} FROM jobs WHERE {live}
        ORDER BY fit_score DESC NULLS LAST, discovered_at DESC
    """, params).fetchall()
    tailored = _TailoredDocs()
    emails = email_timelines()
    return {
        "version": PIPELINE_VERSION,
        "generatedAt": now_iso(),
        "funnel": [
            {"label": label, "count": _funnel_count(rows, column), "color": color} for label, column, color in FUNNEL
        ],
        "stages": {key: {"label": label, "bg": bg, "fg": fg} for key, (label, bg, fg) in STAGE_META.items()},
        "jobs": [_job_card(row, skill_pages, tailored, emails) for row in rows],
    }
