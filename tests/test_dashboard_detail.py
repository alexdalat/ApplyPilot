"""`detail`: the job page's description, timeline, apply outcome and email tracking."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from applypilot.dashboard import paths
from applypilot.dashboard.detail import job_detail

URL = "https://example.com/job/detail"
APPLIED_ROW = {
    "url": URL,
    "full_description": "Build data pipelines.",
    "discovered_at": "2026-11-30T08:00:00.123456+00:00",
    "detail_scraped_at": "2026-11-30T09:00:00+00:00",
    "scored_at": "2026-11-30T10:00:00+00:00",
    "tailored_at": "2026-12-01T12:00:00+00:00",
    "cover_letter_at": None,
    "applied_at": "2026-12-02T09:15:00-05:00",
    "last_attempted_at": "2026-12-02T14:00:00+00:00",
    "apply_status": "applied",
    "apply_attempts": 2,
    "apply_error": None,
    "needs_human_reason": None,
    "apply_duration_ms": 412000,
    "tracking_status": "confirmation",
    # Older tracking runs stored Gmail's Date header as it came.
    "last_email_at": "Wed, 2 Dec 2026 10:00:00 -0500",
    "next_action": "Wait for a reply",
    "next_action_due": "2026-12-09",
}


def test_detail_of_a_tailored_applied_job(tmp_db, seed_job):
    seed_job(tmp_db(), **APPLIED_ROW)

    assert job_detail(URL) == {
        "url": URL,
        "description": "Build data pipelines.",
        "timeline": [
            {"label": "Discovered", "at": "2026-11-30T08:00:00.123456+00:00"},
            {"label": "Enriched", "at": "2026-11-30T09:00:00+00:00"},
            {"label": "Scored", "at": "2026-11-30T10:00:00+00:00"},
            {"label": "Tailored", "at": "2026-12-01T12:00:00+00:00"},
            {"label": "Applied", "at": "2026-12-02T14:15:00+00:00"},
            {"label": "Last apply attempt", "at": "2026-12-02T14:00:00+00:00"},
        ],
        "apply": {"status": "applied", "attempts": 2, "error": None, "needsHumanReason": None, "durationMs": 412000},
        "tracking": {"status": "confirmation", "lastEmailAt": "2026-12-02T15:00:00+00:00",
                     "nextAction": "Wait for a reply", "nextActionDue": "2026-12-09"},
        "emails": [],
    }


def test_detail_raises_for_a_timeline_time_with_no_timezone(tmp_db, seed_job):
    seed_job(tmp_db(), **{**APPLIED_ROW, "scored_at": "2026-11-30T10:00:00"})

    with pytest.raises(ValueError, match="no timezone"):
        job_detail(URL)


def test_cli_detail_prints_the_detail_as_one_json_line(tmp_db, seed_job, tmp_path):
    seed_job(tmp_db(), **APPLIED_ROW)

    done = _detail(tmp_path, URL)

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1])["apply"]["attempts"] == 2


def test_cli_detail_of_an_unknown_job_exits_1_with_a_lookup_error(tmp_db, tmp_path):
    tmp_db()

    done = _detail(tmp_path, "https://example.com/job/none")

    assert done.returncode == 1
    assert done.stderr.strip().splitlines()[-1] == "LookupError: no job with url 'https://example.com/job/none'"


def _detail(app_dir: Path, url: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "APPLYPILOT_DIR": str(app_dir), "PYTHONPATH": str(Path(paths.__file__).parents[2])}
    return subprocess.run(
        [sys.executable, "-m", "applypilot.dashboard", str(app_dir / "web_data"), "detail", f"--url={url}"],
        capture_output=True, text=True, env=env, cwd=app_dir, timeout=60,
    )
