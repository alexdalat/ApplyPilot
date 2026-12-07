"""JSON snapshot of the pipeline and skill-match views, written to a dedicated directory the web app (`web/`) reads."""

from __future__ import annotations

import argparse
import errno
import json
import os
import secrets
import sys
from collections.abc import Iterator, Set
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from applypilot import config
from applypilot.database import get_connection, live_posting_clause
from applypilot.employer import document_employer, document_stem, employer_name
from applypilot.pasted_job import NotTailored, mark_manual_applied, parse_pasted_job, tailor_pasted_job
from applypilot.skill_dashboard import (
    PREVIEW_PREFIX,
    TAILORED_SOURCE,
    JobView,
    build_preview,
    build_views,
    gap_ranking,
    jd_blocks,
    preview_stem,
    resume_blocks,
    skill_classes,
    tailored_jobs,
    write_text_atomic,
)
from applypilot.scoring.tailor import RETAILOR_STATES, _name_parts, master_changed_at, run_retailoring
from applypilot.skill_match import ABSENT, DROPPED, IMPLIED, MATCHED, skills_current
from applypilot.view import _ALWAYS_RENDER_STAGES, STAGE_META, _classify_job

WEB_DATA_DIR_NAME = "web_data"
PIPELINE_FILE = "pipeline.json"
SKILL_INDEX_FILE = "skills.json"
SKILL_JOBS_DIR = "skills"
DOCUMENTS_DIR = "documents"
JSON_SUFFIX = ".json"
PDF_SUFFIX = ".pdf"
TEMP_SUFFIX = ".tmp"
# A dot-file: the web app reads only the snapshot files, and the stale-page sweeps look only in the page dirs.
LOCK_FILE = ".export.lock"

PREVIEW_CHARS = 280
KEYWORDS_CHARS = 120
REASONING_CHARS = 200

# The web app's Re-tailor action reads this exit code as the designed "kept the previous resume" outcome.
KEPT_PREVIOUS_EXIT = 3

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
    application_url, detail_error, fit_score, score_reasoning, tailored_resume_path, tailor_attempts,
    cover_letter_path, applied_at, apply_status, apply_error, discovered_at, posted_at, tracking_status,
    apply_category, eligibility, state
"""


def default_dir() -> Path:
    return config.APP_DIR / WEB_DATA_DIR_NAME


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _has_skills(tailored_path: str) -> bool:
    return skills_current(Path(tailored_path))


def _skill_stem(row, skill_pages: Set[str]) -> str | None:
    """Tailored jobs link once their skill page is written; untailored scored jobs link to a master-resume preview."""
    tailored_path = row["tailored_resume_path"]
    if tailored_path:
        stem = Path(tailored_path).stem
        return stem if tailored_path.endswith(".txt") and stem in skill_pages else None
    if row["fit_score"] is None or not (row["full_description"] or "").strip():
        return None
    return preview_stem(row["url"])


def _cover_letter_text(path: str | None) -> str | None:
    """Plain text of the job's cover letter; None when it has none or it is a pre-master .docx with no .txt copy."""
    if not path or path.endswith(LEGACY_COVER_SUFFIX):
        return None
    return Path(path).with_suffix(".txt").read_text(encoding="utf-8")


def _document_paths(job: dict) -> tuple[Path, Path | None]:
    """Resume PDF of a tailored job, and its cover-letter PDF when the letter is one."""
    letter = job["cover_letter_path"]
    return (
        config.tailored_document(job["tailored_resume_path"], "pdf"),
        Path(letter) if letter and letter.endswith(PDF_SUFFIX) else None,
    )


def _publish(source: Path, docs_dir: Path) -> None:
    """Hard-link `source` into `docs_dir` under its own name; a missing source raises."""
    dest = docs_dir / source.name
    if dest.exists() and os.path.samefile(source, dest):
        return
    # Linked under a temporary name and renamed, so a reader never sees the name missing.
    tmp = docs_dir / f".{source.name}.{secrets.token_hex(8)}{TEMP_SUFFIX}"
    os.link(source, tmp)
    try:
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink()
        raise


def _posted_at(value: str | None) -> str | None:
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


def _local_day(value: str) -> date:
    """Host-local calendar day of an ISO timestamp; a bare ISO date is that day as written."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError(f"timestamp has no timezone: {value!r}")
    return moment.astimezone().date()


def _announced_on(posted_at: str | None, discovered_at: str | None) -> str:
    """Host-local day the job was announced: the earlier of its posting and discovery days.

    The stage queues order by the UTC day (database._ANNOUNCED_DAY); this one is for display,
    so it is the calendar day the owner sees on the dashboard host.
    """
    if not discovered_at:
        raise ValueError("job has no discovery time")
    days = [_local_day(discovered_at)]
    posted = _posted_at(posted_at)
    if posted:
        days.append(_local_day(posted))
    return min(days).isoformat()


def _job_card(row, skill_pages: Set[str]) -> dict:
    stage, tab = _classify_job(row)
    reasoning = (row["score_reasoning"] or "").split("\n")
    return {
        "url": row["url"],
        "title": row["title"] or "Untitled",
        "company": employer_name(dict(row)),
        "site": row["site"] or "",
        "location": row["location"] or "",
        "salary": row["salary"] or "",
        "score": row["fit_score"],
        "stage": stage,
        "tab": tab,
        "alwaysShown": stage in _ALWAYS_RENDER_STAGES,
        "keywords": reasoning[0][:KEYWORDS_CHARS],
        "reasoning": reasoning[1][:REASONING_CHARS] if len(reasoning) > 1 else "",
        "preview": row["full_description"] or "",
        "applicationUrl": row["application_url"] or "",
        "skillStem": _skill_stem(row, skill_pages),
        "coverLetter": _cover_letter_text(row["cover_letter_path"]),
        "postedAt": _posted_at(row["posted_at"]),
        "discoveredAt": row["discovered_at"],
        "announcedOn": _announced_on(row["posted_at"], row["discovered_at"]),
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
    return {
        "generatedAt": _now(),
        "funnel": [
            {"label": label, "count": _funnel_count(rows, column), "color": color} for label, column, color in FUNNEL
        ],
        "stages": {key: {"label": label, "bg": bg, "fg": fg} for key, (label, bg, fg) in STAGE_META.items()},
        "jobs": [_job_card(row, skill_pages) for row in rows],
    }


def _job_header(view: JobView) -> dict:
    match = view.match
    return {
        "stem": view.stem,
        "title": view.job["title"],
        "company": view.company,
        "score": view.job["fit_score"],
        "state": view.job["state"] or "",
        "url": view.job["url"],
        "matchPercent": match.match_percent,
        "total": len(match.results),
        "counts": {status: match.count(status) for status in (MATCHED, IMPLIED, DROPPED, ABSENT)},
    }


def _tailoring(view: JobView, master_at: str) -> dict | None:
    if view.resume_source != TAILORED_SOURCE:
        return None
    tailored_at = view.job["tailored_at"]
    return {
        "at": tailored_at,
        "outdated": tailored_at < master_at,
        "retailorable": view.job["state"] in RETAILOR_STATES,
    }


def _download_name(view: JobView, cover_letter: bool) -> str:
    """The name a person saves the document under; the storage name keeps its hash."""
    first, last = _name_parts(config.load_profile())
    return document_stem(first, last, document_employer(view.job), cover_letter) + PDF_SUFFIX


def skill_job(view: JobView, master_at: str) -> dict:
    """Highlighted JD and resume blocks for one job."""
    classes = skill_classes(view.match)
    resume_pdf, letter_pdf = _document_paths(view.job) if view.resume_source == TAILORED_SOURCE else (None, None)
    return {
        **_job_header(view),
        "resumeSource": view.resume_source,
        "tailoring": _tailoring(view, master_at),
        "coverLetter": (
            _cover_letter_text(view.job["cover_letter_path"]) if view.resume_source == TAILORED_SOURCE else None
        ),
        "resumePdf": resume_pdf.name if resume_pdf else None,
        "coverLetterPdf": letter_pdf.name if letter_pdf else None,
        "resumeDownloadName": _download_name(view, cover_letter=False) if resume_pdf else None,
        "coverLetterDownloadName": _download_name(view, cover_letter=True) if letter_pdf else None,
        "skills": [
            {
                "name": result.skill.name,
                "kind": result.skill.kind,
                "importance": result.skill.importance,
                "status": result.status,
                "cls": classes[index],
                "sources": result.master_sources,
                "evidence": result.evidence,
                "note": result.note,
            }
            for index, result in enumerate(view.match.results)
        ],
        "jd": [asdict(block) for block in jd_blocks(view.jd_text, view.match, classes)],
        "resume": [asdict(block) for block in resume_blocks(view.match, classes)],
    }


def skill_views(client=None) -> tuple[list[JobView], int]:
    """Views for tailored jobs whose JD skills are cached, and how many still need extraction."""
    jobs = tailored_jobs()
    cached = [job for job in jobs if _has_skills(job["tailored_resume_path"])]
    return build_views(cached, client), len(jobs) - len(cached)


def skill_index(views: list[JobView], pending: int, client=None) -> dict:
    return {
        "generatedAt": _now(),
        "pending": pending,
        "jobs": [_job_header(view) for view in views],
        "gaps": [asdict(gap) for gap in gap_ranking(views, client)],
    }


def extract_pending_skills(client=None) -> int:
    """Run the fast-tier LLM extraction for tailored jobs with no cached JD skills; returns how many ran."""
    pending = [job for job in tailored_jobs() if not _has_skills(job["tailored_resume_path"])]
    if pending:
        build_views(pending, client)
    return len(pending)


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                return
            except OSError as error:
                # LK_LOCK gives up after about ten seconds; a refresh can hold the lock for minutes.
                if error.errno != errno.EDEADLOCK:
                    raise

    def _unlock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def snapshot_lock(out_dir: Path) -> Iterator[None]:
    """Hold the one-writer lock on the snapshot in `out_dir`: a sweep must not delete what another export wrote."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / LOCK_FILE, "wb") as handle:
        _lock(handle.fileno())
        try:
            yield
        finally:
            _unlock(handle.fileno())


def _write_json(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, separators=(",", ":")))


def _remove_stale_pages(directory: Path, current: set[str], suffix: str = JSON_SUFFIX) -> None:
    # Preview pages go too: the page rebuilds them from their sidecars, re-judging if the master changed.
    for stale in directory.glob(f"*{suffix}"):
        if stale.name not in current:
            # A concurrent export may have swept the same file first.
            stale.unlink(missing_ok=True)


def _write_skill_pages(out_dir: Path, client=None) -> tuple[frozenset[str], frozenset[str]]:
    """Write each tailored job's documents, then its page, then the skill index; returns the page stems and document names."""
    jobs_dir = out_dir / SKILL_JOBS_DIR
    jobs_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = out_dir / DOCUMENTS_DIR
    docs_dir.mkdir(exist_ok=True)
    views, pending = skill_views(client)
    master_at = master_changed_at(config.MASTER_RESUME_PATH)
    stems = set()
    documents = set()
    for view in views:
        # Documents first: a page on disk is linked, and its PDF links must work.
        for source in filter(None, _document_paths(view.job)):
            _publish(source, docs_dir)
            documents.add(source.name)
        _write_json(jobs_dir / (view.stem + JSON_SUFFIX), skill_job(view, master_at))
        stems.add(view.stem)
    _write_json(out_dir / SKILL_INDEX_FILE, skill_index(views, pending, client))
    return frozenset(stems), frozenset(documents)


def _remove_stale_snapshot_files(out_dir: Path, stems: Set[str], documents: Set[str]) -> None:
    """Delete pages and documents the snapshot no longer lists; run only once no index links them."""
    _remove_stale_pages(out_dir / SKILL_JOBS_DIR, {stem + JSON_SUFFIX for stem in stems})
    _remove_stale_pages(out_dir / DOCUMENTS_DIR, documents, PDF_SUFFIX)


def tailored_skill_pages(out_dir: Path) -> frozenset[str]:
    """Stems of the tailored jobs' skill pages written in `out_dir`."""
    return frozenset(
        page.stem for page in (out_dir / SKILL_JOBS_DIR).glob(f"*{JSON_SUFFIX}")
        if not page.name.startswith(PREVIEW_PREFIX)
    )


def _write_pipeline(out_dir: Path, skill_pages: Set[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / PIPELINE_FILE, pipeline_snapshot(skill_pages))


def write_snapshot(out_dir: Path, client=None) -> None:
    with snapshot_lock(out_dir):
        stems, documents = _write_skill_pages(out_dir, client)
        _write_pipeline(out_dir, stems)
        _remove_stale_snapshot_files(out_dir, stems, documents)


def refresh(out_dir: Path, client=None) -> None:
    """Rewrite the snapshot, job list first: extracting and judging skills for new tailored jobs can take minutes."""
    with snapshot_lock(out_dir):
        linked = tailored_skill_pages(out_dir)
        _write_pipeline(out_dir, linked)
        extract_pending_skills(client)
        stems, documents = _write_skill_pages(out_dir, client)
        if stems != linked:
            _write_pipeline(out_dir, stems)
        _remove_stale_snapshot_files(out_dir, stems, documents)


def write_skill_preview(out_dir: Path, url: str, client=None) -> Path:
    """Match one job against the master resume and write its skill page; returns the page path."""
    view = build_preview(url, client)
    jobs_dir = out_dir / SKILL_JOBS_DIR
    jobs_dir.mkdir(parents=True, exist_ok=True)
    path = jobs_dir / (view.stem + JSON_SUFFIX)
    _write_json(path, skill_job(view, master_changed_at(config.MASTER_RESUME_PATH)))
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m applypilot.web_export")
    parser.add_argument("out_dir", type=Path, nargs="?", default=None)
    parser.add_argument("--skill-job", metavar="URL", help="write the master-resume skill page for one job")
    parser.add_argument("--retailor", metavar="URL", help="re-tailor one job from the current master, then refresh")
    parser.add_argument("--paste", action="store_true",
                        help="tailor the job given as JSON on stdin, refresh, then print the result as the last line")
    parser.add_argument("--mark-applied", metavar="URL", help="record a manual application as submitted")
    args = parser.parse_args(argv)
    config.load_env()
    out_dir = args.out_dir or default_dir()
    if args.skill_job:
        write_skill_preview(out_dir, args.skill_job)
    elif args.retailor:
        retailored = run_retailoring([args.retailor])
        refresh(out_dir)
        if not retailored["approved"]:
            print(f"Re-tailoring kept the previous resume: {retailored}", file=sys.stderr)
            sys.exit(KEPT_PREVIOUS_EXIT)
    elif args.paste:
        job = parse_pasted_job(json.load(sys.stdin))
        try:
            result = tailor_pasted_job(job)
        except NotTailored as e:
            sys.exit(str(e))
        refresh(out_dir)
        print(json.dumps(result))
    elif args.mark_applied is not None:
        mark_manual_applied(args.mark_applied)
        write_snapshot(out_dir)
    else:
        refresh(out_dir)


if __name__ == "__main__":
    main()
