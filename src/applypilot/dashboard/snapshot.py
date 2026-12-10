"""Writes the whole web_data snapshot under one lock, and skips a refresh another one already covered."""

from __future__ import annotations

import json
from collections.abc import Set
from datetime import datetime
from pathlib import Path

from applypilot.dashboard.activity import activity_snapshot
from applypilot.dashboard.cards import pipeline_snapshot
from applypilot.dashboard.documents import publish_job
from applypilot.dashboard.locks import snapshot_lock
from applypilot.dashboard.paths import (
    ACTIVITY_FILE,
    DOCUMENTS_DIR,
    EXPORT_STATE_FILE,
    JSON_SUFFIX,
    PDF_SUFFIX,
    PIPELINE_FILE,
    SKILL_JOBS_DIR,
    now_iso,
    write_json,
)
from applypilot.dashboard.stats import write_stats
from applypilot.dashboard.skill_pages import extract_pending_skills, tailored_skill_pages, write_skill_pages
from applypilot.skill_dashboard import tailored_jobs

COMPLETED_START_KEY = "lastCompletedStartedAt"


def _remove_stale(directory: Path, current: Set[str], suffix: str) -> None:
    # Preview pages go too: the page rebuilds them from their sidecars, re-judging if the master changed.
    for stale in directory.glob(f"*{suffix}"):
        if stale.name not in current:
            # A concurrent export may have swept the same file first.
            stale.unlink(missing_ok=True)


def _remove_stale_snapshot_files(out_dir: Path, stems: Set[str], documents: Set[str]) -> None:
    """Delete pages and documents the snapshot no longer names; run only once no index links them."""
    _remove_stale(out_dir / SKILL_JOBS_DIR, {stem + JSON_SUFFIX for stem in stems}, JSON_SUFFIX)
    _remove_stale(out_dir / DOCUMENTS_DIR, documents, PDF_SUFFIX)


def _publish_card_documents(out_dir: Path) -> frozenset[str]:
    """Publish every tailored job's PDFs, so each document a card names exists before pipeline.json does."""
    names: set[str] = set()
    for job in tailored_jobs():
        names |= publish_job(job, out_dir)
    return frozenset(names)


def _write_pipeline(out_dir: Path, skill_pages: Set[str]) -> None:
    write_json(out_dir / PIPELINE_FILE, pipeline_snapshot(skill_pages))


def write_snapshot(out_dir: Path, client=None) -> None:
    """Rewrite the snapshot from the skill sidecars already cached; extracts nothing."""
    with snapshot_lock(out_dir):
        documents = _publish_card_documents(out_dir)
        stems, page_documents = write_skill_pages(out_dir, client)
        _write_pipeline(out_dir, stems)
        write_json(out_dir / ACTIVITY_FILE, activity_snapshot())
        _remove_stale_snapshot_files(out_dir, stems, documents | page_documents)
        write_stats(out_dir)


def _covered(out_dir: Path, changed_at: str) -> bool:
    """A refresh that started after `changed_at` has completed, so it read that change."""
    state_file = out_dir / EXPORT_STATE_FILE
    if not state_file.exists():
        return False
    started = json.loads(state_file.read_text(encoding="utf-8"))[COMPLETED_START_KEY]
    return datetime.fromisoformat(started) > datetime.fromisoformat(changed_at)


def refresh(out_dir: Path, changed_at: str | None = None, client=None) -> bool:
    """Rewrite the snapshot, job list first, unless a refresh started after `changed_at` already completed.

    Extracting and judging skills for new tailored jobs can take minutes, so the job list goes out before it.
    Returns whether it wrote anything.
    """
    with snapshot_lock(out_dir):
        if changed_at is not None and _covered(out_dir, changed_at):
            return False
        started = now_iso()
        documents = _publish_card_documents(out_dir)
        linked = tailored_skill_pages(out_dir)
        _write_pipeline(out_dir, linked)
        extract_pending_skills(client)
        stems, page_documents = write_skill_pages(out_dir, client)
        if stems != linked:
            _write_pipeline(out_dir, stems)
        write_json(out_dir / ACTIVITY_FILE, activity_snapshot())
        _remove_stale_snapshot_files(out_dir, stems, documents | page_documents)
        write_json(out_dir / EXPORT_STATE_FILE, {COMPLETED_START_KEY: started})
        write_stats(out_dir)
        return True
