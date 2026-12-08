"""What each kind of dashboard run does; failures the owner should read are raised as RunFailed."""

from __future__ import annotations

import json
from contextlib import ExitStack
from pathlib import Path

from applypilot import pasted_job
from applypilot.dashboard.paths import job_id
from applypilot.dashboard.runs import MARK_APPLIED, REFRESH, RETAILOR, STEP_COVER, STEP_TAILORING, STEP_UPDATING, TAILOR
from applypilot.dashboard.runs import Run, RunFailed, iso_now, one_line
from applypilot.dashboard.snapshot import refresh
from applypilot.database import get_connection
from applypilot.employer import employer_name
from applypilot.scoring import tailor

LABEL_SEPARATOR = " · "
REFRESH_LABEL = "Dashboard data"


def _job_lock(held: ExitStack, url: str) -> None:
    try:
        held.enter_context(tailor.job_lock(url))
    except tailor.JobBusy:
        raise RunFailed(f"Already being tailored: {url}") from None


def _cli_outage(error: BaseException) -> RunFailed:
    return RunFailed(" ".join(f"Claude CLI: {error}".split()))


def _update_dashboard(run: Run, out_dir: Path, changed_at: str) -> None:
    run.update(step=STEP_UPDATING)
    try:
        refresh(out_dir, changed_at=changed_at)
    except Exception as e:  # the change is saved; the next refresh shows it
        run.add_notice(f"Dashboard update failed: {one_line(e)}")


def _stored_job(run: Run, url: str) -> dict:
    row = get_connection().execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
    if row is None:
        raise RunFailed(f"No job with url {url}")
    job = dict(row)
    run.update(label=LABEL_SEPARATOR.join(filter(None, (job["title"], employer_name(job)))),
               jobId=job_id(url), jobUrl=url)
    return job


def run_tailor(run: Run, out_dir: Path, stdin_text: str) -> None:
    try:
        job = pasted_job.parse_pasted_job(json.loads(stdin_text))
    except ValueError as e:
        raise RunFailed(str(e)) from None
    run.update(
        label=f"{job.title}{LABEL_SEPARATOR}{job.company}",
        input={"title": job.title, "company": job.company, "link": job.link, "description": job.description,
               "coverLetter": job.cover_letter},
    )
    url, row = pasted_job.find_paste(job)
    run.update(jobId=job_id(url), jobUrl=url)
    with ExitStack() as held:
        try:
            pasted_job.refuse_taken(url, row, job)
            _job_lock(held, url)
            run.take_slot(held)
            run.start(STEP_TAILORING)
            pasted_job.tailor_resolved(url, row, job)
        except pasted_job.NotTailored as e:
            raise RunFailed(str(e)) from None
        except tailor.CLI_OUTAGE_ERRORS as e:
            raise _cli_outage(e) from None
        if job.cover_letter and not pasted_job.saved_job(url)["cover_letter_path"]:
            run.update(step=STEP_COVER)
            if error := pasted_job.write_letter(url):
                run.add_notice(" ".join(f"Cover letter failed: {error}".split()))
        changed_at = iso_now()
    _update_dashboard(run, out_dir, changed_at)


def run_retailor(run: Run, out_dir: Path, url: str) -> None:
    _stored_job(run, url)
    with ExitStack() as held:
        _job_lock(held, url)
        run.take_slot(held)
        run.start(STEP_TAILORING)
        try:
            result = tailor.run_retailoring([url], lock_jobs=False)
        except ValueError as e:
            raise RunFailed(str(e)) from None
        except tailor.CLI_OUTAGE_ERRORS as e:
            raise _cli_outage(e) from None
        if not result["approved"]:
            raise RunFailed(" ".join(f"Kept the previous resume: {result['kept'][url]}".split()))
        changed_at = iso_now()
    _update_dashboard(run, out_dir, changed_at)


def run_mark_applied(run: Run, out_dir: Path, url: str) -> None:
    _stored_job(run, url)
    run.start(STEP_UPDATING)
    try:
        pasted_job.mark_manual_applied(url)
    except (LookupError, ValueError) as e:
        raise RunFailed(str(e)) from None
    _update_dashboard(run, out_dir, iso_now())


def run_refresh(run: Run, out_dir: Path) -> None:
    run.update(label=REFRESH_LABEL)
    run.start(STEP_UPDATING)
    refresh(out_dir, changed_at=run.data["createdAt"])


def run_body(run: Run, out_dir: Path, url: str | None, stdin_text: str | None) -> None:
    kind = run.data["kind"]
    if kind == TAILOR:
        run_tailor(run, out_dir, stdin_text or "")
    elif kind == RETAILOR:
        run_retailor(run, out_dir, url)
    elif kind == MARK_APPLIED:
        run_mark_applied(run, out_dir, url)
    elif kind == REFRESH:
        run_refresh(run, out_dir)
    else:
        raise ValueError(f"unknown run kind {kind!r}")
