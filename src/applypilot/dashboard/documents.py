"""Resume and cover-letter PDFs offered for download: hard links in web_data/documents, with the names to save them under."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from applypilot import config
from applypilot.dashboard.paths import DOCUMENTS_DIR, PDF_SUFFIX, TEMP_SUFFIX
from applypilot.employer import document_employer, document_stem
from applypilot.scoring.tailor import _name_parts


def document_paths(job: dict) -> tuple[Path, Path | None]:
    """Resume PDF of a tailored job, and its cover-letter PDF when the letter is one."""
    letter = job["cover_letter_path"]
    return (
        config.tailored_document(job["tailored_resume_path"], "pdf"),
        Path(letter) if letter and letter.endswith(PDF_SUFFIX) else None,
    )


def candidate_name() -> tuple[str, str]:
    return _name_parts(config.load_profile())


def download_name(job: dict, name: tuple[str, str], cover_letter: bool) -> str:
    """The name a person saves the document under; the storage name keeps its hash."""
    first, last = name
    return document_stem(first, last, document_employer(job), cover_letter) + PDF_SUFFIX


def documents(job: dict, name: tuple[str, str]) -> tuple[dict, dict | None]:
    """The `resume` and `letter` entries of a tailored job's card: storage file name and download name."""
    resume, letter = document_paths(job)
    return (
        {"file": resume.name, "download": download_name(job, name, cover_letter=False)},
        {"file": letter.name, "download": download_name(job, name, cover_letter=True)} if letter else None,
    )


def publish(source: Path, out_dir: Path) -> str:
    """Hard-link `source` into the documents directory under its own name; a missing source raises."""
    docs_dir = out_dir / DOCUMENTS_DIR
    docs_dir.mkdir(parents=True, exist_ok=True)
    dest = docs_dir / source.name
    if dest.exists() and os.path.samefile(source, dest):
        return source.name
    # Linked under a temporary name and renamed, so a reader never sees the name missing.
    tmp = docs_dir / f".{source.name}.{secrets.token_hex(8)}{TEMP_SUFFIX}"
    os.link(source, tmp)
    try:
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink()
        raise
    return source.name


def publish_job(job: dict, out_dir: Path) -> set[str]:
    """Publish a tailored job's resume and letter PDFs; returns their document names."""
    return {publish(source, out_dir) for source in document_paths(job) if source}
