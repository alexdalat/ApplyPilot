"""skills.json and skills/<stem>.json: the skill-match index of tailored jobs and one highlighted page per job."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from applypilot import config
from applypilot.dashboard.cards import cover_letter_text, tailoring
from applypilot.dashboard.documents import candidate_name, document_paths, download_name, publish_job
from applypilot.dashboard.paths import JSON_SUFFIX, SKILL_INDEX_FILE, SKILL_JOBS_DIR, job_id, now_iso, write_json
from applypilot.scoring.tailor import master_changed_at
from applypilot.skill_dashboard import (
    PREVIEW_PREFIX,
    TAILORED_SOURCE,
    JobView,
    build_preview,
    build_views,
    gap_ranking,
    jd_blocks,
    resume_blocks,
    skill_classes,
    tailored_jobs,
)
from applypilot.skill_match import ABSENT, DROPPED, IMPLIED, MATCHED, skills_current


def _has_skills(tailored_path: str) -> bool:
    return skills_current(Path(tailored_path))


def _job_header(view: JobView) -> dict:
    match = view.match
    return {
        "id": job_id(view.job["url"]),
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


def skill_job(view: JobView, master_at: str) -> dict:
    """Highlighted JD and resume blocks for one job."""
    classes = skill_classes(view.match)
    tailored = view.resume_source == TAILORED_SOURCE
    resume_pdf, letter_pdf = document_paths(view.job) if tailored else (None, None)
    name = candidate_name() if resume_pdf else None
    return {
        **_job_header(view),
        "resumeSource": view.resume_source,
        "tailoring": tailoring(view.job, master_at) if tailored else None,
        "coverLetter": cover_letter_text(view.job["cover_letter_path"]) if tailored else None,
        "resumePdf": resume_pdf.name if resume_pdf else None,
        "coverLetterPdf": letter_pdf.name if letter_pdf else None,
        "resumeDownloadName": download_name(view.job, name, cover_letter=False) if resume_pdf else None,
        "coverLetterDownloadName": download_name(view.job, name, cover_letter=True) if letter_pdf else None,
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
        "generatedAt": now_iso(),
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


def write_skill_pages(out_dir: Path, client=None) -> tuple[frozenset[str], frozenset[str]]:
    """Write each tailored job's documents, then its page, then the skill index; returns the page stems and document names."""
    jobs_dir = out_dir / SKILL_JOBS_DIR
    jobs_dir.mkdir(parents=True, exist_ok=True)
    views, pending = skill_views(client)
    master_at = master_changed_at(config.MASTER_RESUME_PATH)
    stems = set()
    documents = set()
    for view in views:
        # Documents first: a page on disk is linked, and its PDF links must work.
        documents |= publish_job(view.job, out_dir)
        write_json(jobs_dir / (view.stem + JSON_SUFFIX), skill_job(view, master_at))
        stems.add(view.stem)
    write_json(out_dir / SKILL_INDEX_FILE, skill_index(views, pending, client))
    return frozenset(stems), frozenset(documents)


def tailored_skill_pages(out_dir: Path) -> frozenset[str]:
    """Stems of the tailored jobs' skill pages written in `out_dir`."""
    return frozenset(
        page.stem for page in (out_dir / SKILL_JOBS_DIR).glob(f"*{JSON_SUFFIX}")
        if not page.name.startswith(PREVIEW_PREFIX)
    )


def write_skill_preview(out_dir: Path, url: str, client=None) -> Path:
    """Match one job against the master resume and write its skill page; returns the page path."""
    view = build_preview(url, client)
    jobs_dir = out_dir / SKILL_JOBS_DIR
    jobs_dir.mkdir(parents=True, exist_ok=True)
    path = jobs_dir / (view.stem + JSON_SUFFIX)
    write_json(path, skill_job(view, master_changed_at(config.MASTER_RESUME_PATH)))
    return path
