"""Layout of the web_data directory the web app reads, and the atomic writes every file in it goes through."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

WEB_DATA_DIR_NAME = "web_data"
PIPELINE_FILE = "pipeline.json"
SKILL_INDEX_FILE = "skills.json"
ACTIVITY_FILE = "activity.json"
# Not snapshot files: stats.json is rewritten every minute and is missing for the first seconds of a new install.
STATS_FILE = "stats.json"
STATS_ERROR_FILE = "stats-error.json"
SKILL_JOBS_DIR = "skills"
DOCUMENTS_DIR = "documents"
RUNS_DIR = "runs"
LOGINS_DIR = "logins"
SLOTS_DIR = ".slots"
JSON_SUFFIX = ".json"
PDF_SUFFIX = ".pdf"
LOG_SUFFIX = ".log"
TEMP_SUFFIX = ".tmp"
# Dot-files: the web app reads only the snapshot files, and the stale-page sweeps look only in the page dirs.
LOCK_FILE = ".export.lock"
EXPORT_STATE_FILE = ".export-state.json"
SNAPSHOT_FILES = (PIPELINE_FILE, SKILL_INDEX_FILE, ACTIVITY_FILE)
JOB_ID_CHARS = 16


def default_dir() -> Path:
    from applypilot import config

    return config.APP_DIR / WEB_DATA_DIR_NAME


def job_id(url: str) -> str:
    """The id the web app addresses a job by: the hash part of its preview stem."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:JOB_ID_CHARS]


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def utc_iso(value: str | None) -> str | None:
    """A stored timestamp as UTC ISO 8601; RFC 2822 is accepted for email dates, and a value with no offset raises."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        from applypilot.tracking.dates import to_utc_iso

        return to_utc_iso(value)
    if moment.tzinfo is None:
        raise ValueError(f"timestamp has no timezone: {value!r}")
    return moment.astimezone(UTC).isoformat()


def write_text_atomic(path: Path, text: str) -> None:
    """Write via a uniquely named temp file and rename, so concurrent writers and readers never see a partial file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=TEMP_SUFFIX)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def write_json(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, separators=(",", ":")))
