"""Dashboard runs as the web app starts them: detached `python -m applypilot.dashboard DATA_DIR run ID KIND` processes.

Tailoring goes through the real master-resume path and LaTeX compile; only the Claude CLI is faked
(tests/dashboard_run_child.py).
"""

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from applypilot.dashboard import paths, runs
from applypilot.pasted_job import pasted_url
from test_master_tailor import FIXTURE, needs_tex

TESTS = Path(__file__).parent
SRC = Path(paths.__file__).parents[2]
CHILD = TESTS / "dashboard_run_child.py"
PROFILE = {"personal": {"full_name": "Jane Doe"}}
DESCRIPTION = "Train PyTorch models on sensor data for a robotics team."
RUN_TIMEOUT_S = 180
POLL_S = 0.1
_children: list[subprocess.Popen] = []


@pytest.fixture(autouse=True)
def _reap_children():
    """A failed test may leave a run waiting at its gate; it must not outlive the test."""
    yield
    while _children:
        child = _children.pop()
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.fixture
def app(tmp_db, tmp_path):
    """An APPLYPILOT_DIR with a master resume, a profile and an empty database."""
    shutil.copy(FIXTURE, tmp_path / "master_resume.tex")
    (tmp_path / "profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
    tmp_db()
    return tmp_path


def _data(app: Path) -> Path:
    return app / paths.WEB_DATA_DIR_NAME


def _env(app: Path, **knobs: str) -> dict:
    env = {key: value for key, value in os.environ.items() if not key.startswith("RUN_CHILD_")}
    return {**env, "APPLYPILOT_DIR": str(app), "PYTHONPATH": f"{SRC}{os.pathsep}{TESTS}", **knobs}


def _start(app: Path, kind: str, *args: str, stdin: str = "", **knobs: str) -> tuple[str, subprocess.Popen]:
    run_id = str(uuid.uuid4())
    child = subprocess.Popen(
        [sys.executable, str(CHILD), str(_data(app)), "run", run_id, kind, *args],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
        env=_env(app, **knobs), cwd=app,
    )
    _children.append(child)
    child.stdin.write(stdin)
    child.stdin.close()
    return run_id, child


def _paste(title: str, link: str = "", company: str = "Northwind") -> str:
    return json.dumps({"title": title, "company": company, "link": link, "description": DESCRIPTION,
                       "coverLetter": False})


def _record(app: Path, run_id: str) -> dict:
    return json.loads(runs.record_path(_data(app), run_id).read_text(encoding="utf-8"))


def _wait(predicate, what: str, timeout: float = RUN_TIMEOUT_S):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := predicate():
            return value
        time.sleep(POLL_S)
    raise AssertionError(f"timed out waiting for {what}")


def _finished(app: Path, run_id: str, child: subprocess.Popen) -> dict:
    child.wait(timeout=RUN_TIMEOUT_S)
    return _record(app, run_id)


def _status(app: Path, run_id: str) -> str | None:
    path = runs.record_path(_data(app), run_id)
    return json.loads(path.read_text(encoding="utf-8"))["status"] if path.exists() else None


def _row(app: Path, url: str) -> dict | None:
    conn = sqlite3.connect(app / "applypilot.db")
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _pipeline(app: Path) -> dict:
    return json.loads((_data(app) / paths.PIPELINE_FILE).read_text(encoding="utf-8"))


def _card(app: Path, url: str) -> dict:
    return next(card for card in _pipeline(app)["jobs"] if card["url"] == url)


def _document_files(app: Path) -> set[Path]:
    dirs = (app / "tailored_resumes", app / "resumes")
    return {p for d in dirs if d.exists() for p in d.iterdir()}


# ── argv ─────────────────────────────────────────────────────────────────


def _cli(app: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "applypilot.dashboard", str(_data(app)), *args],
                          input="", capture_output=True, text=True, env=_env(app), cwd=app, timeout=60)


@pytest.mark.parametrize(
    "args",
    [
        ("run", "not-a-uuid", "refresh"),
        ("run", "2f1c1a8e-5d4e-4b6a-9c1d-0e2f3a4b5c6d", "retailor"),
        ("run", "2f1c1a8e-5d4e-4b6a-9c1d-0e2f3a4b5c6d", "mark-applied"),
        ("run", "2f1c1a8e-5d4e-4b6a-9c1d-0e2f3a4b5c6d", "launch"),
    ],
    ids=["bad-id", "retailor-without-url", "mark-applied-without-url", "unknown-kind"],
)
def test_a_run_with_bad_arguments_exits_2_and_writes_no_record(app, args):
    done = _cli(app, *args)

    assert done.returncode == 2
    assert done.stderr.strip()
    assert list(_data(app).glob("runs/*.json")) == []


def test_a_run_id_already_used_exits_2_and_leaves_the_record_alone(app):
    run_id, child = _start(app, runs.REFRESH)
    before = _finished(app, run_id, child)

    done = _cli(app, "run", run_id, runs.REFRESH)

    assert done.returncode == 2
    assert _record(app, run_id) == before


# ── tailor ───────────────────────────────────────────────────────────────


@needs_tex
def test_a_tailor_run_ends_succeeded_with_its_job_and_the_dashboard_updated(app):
    run_id, child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"))

    record = _finished(app, run_id, child)

    url = pasted_url("Machine Learning Engineer", "Northwind", DESCRIPTION)
    assert child.returncode == 0
    assert {k: record[k] for k in ("status", "step", "error", "label", "jobId", "jobUrl")} == {
        "status": runs.SUCCEEDED, "step": None, "error": None, "label": "Machine Learning Engineer · Northwind",
        "jobId": paths.job_id(url), "jobUrl": url,
    }
    assert record["input"]["title"] == "Machine Learning Engineer"
    card = _card(app, url)
    assert card["stage"] == "apply_manually"
    assert (_data(app) / paths.DOCUMENTS_DIR / card["resume"]["file"]).exists()


@needs_tex
def test_a_tailor_run_that_fails_the_fit_ends_failed_with_the_reason_and_writes_nothing(app):
    run_id, child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"), RUN_CHILD_FIT="fail")

    record = _finished(app, run_id, child)

    assert child.returncode == 1
    assert record["status"] == runs.FAILED
    assert record["error"].startswith("Not tailored: failed_fit: ")
    assert _row(app, record["jobUrl"]) is None
    assert _document_files(app) == set()


def test_a_tailor_run_with_a_bad_paste_ends_failed_with_the_reason(app):
    run_id, child = _start(app, runs.TAILOR, stdin=json.dumps({"title": "x"}))

    record = _finished(app, run_id, child)

    assert (record["status"], record["error"]) == (
        runs.FAILED, "paste must have exactly the keys title, company, link, description, coverLetter")


def test_a_tailor_run_for_a_job_already_applied_to_ends_failed_untouched(app, seed_job, tmp_db):
    job = seed_job(tmp_db(), url_suffix="sent", state="applied", apply_status="applied",
                   applied_at="2026-12-01T12:00:00+00:00")
    before = _row(app, job["url"])

    record = _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Engineer", link=job["url"])))

    assert (record["status"], record["error"], record["jobUrl"]) == (
        runs.FAILED, f"Already applied: {job['url']}", job["url"])
    assert _row(app, job["url"]) == before


@needs_tex
def test_several_tailor_runs_at_once_each_tailor_their_own_job(app, tmp_path):
    titles = ("Robotics Engineer", "Perception Engineer", "Controls Engineer")
    started = [_start(app, runs.TAILOR, stdin=_paste(title)) for title in titles]

    records = [_finished(app, run_id, child) for run_id, child in started]

    assert [r["status"] for r in records] == [runs.SUCCEEDED] * len(titles)
    for title in titles:
        url = pasted_url(title, "Northwind", DESCRIPTION)
        row = _row(app, url)
        assert (row["title"], row["state"], row["tailor_attempts"]) == (title, "manual_only", 1)
        assert Path(row["tailored_resume_path"]).exists()
        assert _card(app, url)["resume"] is not None
    assert not list((app / "tailored_resumes").glob(".*-tmp"))


@needs_tex
def test_the_same_job_submitted_twice_is_tailored_once(app, tmp_path):
    started_dir = tmp_path / "started"
    started_dir.mkdir()
    gate = tmp_path / "gate"
    knobs = {"RUN_CHILD_GATE": str(gate), "RUN_CHILD_STARTED": str(started_dir)}
    first_id, first = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"), **knobs)
    _wait(lambda: list(started_dir.iterdir()), "the first run to start tailoring")

    second = _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"), **knobs))
    gate.touch()
    first_record = _finished(app, first_id, first)

    url = pasted_url("Machine Learning Engineer", "Northwind", DESCRIPTION)
    assert (second["status"], second["error"]) == (runs.FAILED, f"Already being tailored: {url}")
    assert first_record["status"] == runs.SUCCEEDED
    assert _row(app, url)["tailor_attempts"] == 1


@needs_tex
def test_a_resubmit_after_the_first_run_finished_reuses_the_resume(app):
    _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer")))
    url = pasted_url("Machine Learning Engineer", "Northwind", DESCRIPTION)
    tailored_at = _row(app, url)["tailored_at"]

    record = _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer")))

    assert record["status"] == runs.SUCCEEDED
    assert (_row(app, url)["tailored_at"], _row(app, url)["tailor_attempts"]) == (tailored_at, 1)


@needs_tex
def test_tailor_runs_beyond_the_slots_wait_and_start_in_submission_order(app, tmp_path):
    started_dir = tmp_path / "started"
    started_dir.mkdir()
    gate = tmp_path / "gate"
    knobs = {"RUN_CHILD_GATE": str(gate), "RUN_CHILD_STARTED": str(started_dir), "RUN_CHILD_SLOTS": "1"}
    first_id, first = _start(app, runs.TAILOR, stdin=_paste("First Engineer"), **knobs)
    _wait(lambda: list(started_dir.iterdir()), "the first run to start tailoring")
    second_id, second = _start(app, runs.TAILOR, stdin=_paste("Second Engineer"), **knobs)
    _wait(lambda: _status(app, second_id) == runs.WAITING, "the second run's record")
    third_id, third = _start(app, runs.TAILOR, stdin=_paste("Third Engineer"), **knobs)
    _wait(lambda: _status(app, third_id) == runs.WAITING, "the third run's record")

    time.sleep(runs.SLOT_POLL_S + 1)
    assert (_record(app, second_id)["step"], _status(app, third_id)) == (runs.STEP_QUEUED, runs.WAITING)
    gate_opened = runs.iso_now()
    gate.touch()
    records = [_finished(app, run_id, child) for run_id, child in ((first_id, first), (second_id, second),
                                                                    (third_id, third))]

    assert [r["status"] for r in records] == [runs.SUCCEEDED] * 3
    first_start, second_start, third_start = (r["startedAt"] for r in records)
    # With one slot, the second could start only once the first, held at the gate, gave it up.
    assert first_start < gate_opened <= second_start < third_start


def _seed_dead_waiting_run(app: Path) -> None:
    """A tailor run submitted long ago whose process died while it waited for a slot."""
    stale = datetime.now(UTC) - timedelta(seconds=60)
    dead = {
        "version": 1, "id": "00000000-0000-4000-8000-000000000000", "kind": runs.TAILOR, "label": "",
        "status": runs.WAITING, "step": runs.STEP_QUEUED, "createdAt": "2000-01-01T00:00:00.000+00:00",
        "startedAt": None, "finishedAt": None, "heartbeatAt": stale.isoformat(timespec="milliseconds"),
        "jobId": None, "jobUrl": None, "error": None, "notice": None, "input": None,
    }
    runs.runs_dir(_data(app)).mkdir(parents=True)
    paths.write_json(runs.record_path(_data(app), dead["id"]), dead)


@needs_tex
def test_a_waiting_run_whose_heartbeat_stopped_does_not_hold_up_the_queue(app):
    _seed_dead_waiting_run(app)

    record = _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer")))

    assert record["status"] == runs.SUCCEEDED


# ── killed runs ──────────────────────────────────────────────────────────


@needs_tex
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP], ids=["term", "int", "hup"])
def test_a_run_stopped_while_tailoring_reads_interrupted_and_writes_nothing(app, tmp_path, signum):
    started_dir = tmp_path / "started"
    started_dir.mkdir()
    run_id, child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"),
                           RUN_CHILD_GATE=str(tmp_path / "never"), RUN_CHILD_STARTED=str(started_dir))
    _wait(lambda: list(started_dir.iterdir()), "the run to start tailoring")

    child.send_signal(signum)
    record = _finished(app, run_id, child)

    assert child.returncode == 1
    assert {k: record[k] for k in ("status", "error", "step")} == {
        "status": runs.INTERRUPTED, "error": runs.INTERRUPTED_ERROR, "step": None}
    assert _row(app, record["jobUrl"]) is None
    assert _document_files(app) == set()


@needs_tex
def test_a_run_killed_outright_writes_nothing_and_reads_as_interrupted_once_its_heartbeat_stops(app, tmp_path):
    started_dir = tmp_path / "started"
    started_dir.mkdir()
    run_id, child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"),
                           RUN_CHILD_GATE=str(tmp_path / "never"), RUN_CHILD_STARTED=str(started_dir))
    _wait(lambda: list(started_dir.iterdir()), "the run to start tailoring")

    child.kill()
    record = _finished(app, run_id, child)

    later = datetime.fromisoformat(record["heartbeatAt"]) + timedelta(seconds=runs.STALE_RUN_S + 1)
    assert record["status"] == runs.RUNNING
    assert not runs.is_live(record, later)
    assert _row(app, record["jobUrl"]) is None
    assert _document_files(app) == set()
    # The kernel freed the job lock: the job can be tailored again at once.
    again = _finished(app, *_start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer")))
    assert again["status"] == runs.SUCCEEDED


# ── beside a refresh ─────────────────────────────────────────────────────


@needs_tex
def test_a_tailor_run_beside_a_refresh_run_loses_neither(app):
    tailor_id, tailor_child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"))
    refresh_id, refresh_child = _start(app, runs.REFRESH)

    refresh_record = _finished(app, refresh_id, refresh_child)
    tailor_record = _finished(app, tailor_id, tailor_child)

    assert (refresh_record["status"], tailor_record["status"], tailor_record["notice"]) == (
        runs.SUCCEEDED, runs.SUCCEEDED, None)
    card = _card(app, tailor_record["jobUrl"])
    assert card["resume"] is not None
    assert (_data(app) / paths.DOCUMENTS_DIR / card["resume"]["file"]).exists()


@needs_tex
def test_a_tailor_run_waits_for_a_refresh_holding_the_snapshot_and_then_updates_it(app):
    from applypilot.dashboard.locks import snapshot_lock

    with snapshot_lock(_data(app)):
        run_id, child = _start(app, runs.TAILOR, stdin=_paste("Machine Learning Engineer"))
        _wait(lambda: _status(app, run_id) and _record(app, run_id)["step"] == runs.STEP_UPDATING,
              "the run to reach the dashboard update")
        time.sleep(1)
        assert child.poll() is None

    record = _finished(app, run_id, child)

    assert record["status"] == runs.SUCCEEDED
    assert _card(app, record["jobUrl"])["resume"] is not None


# ── refresh, mark applied, retailor ──────────────────────────────────────


def test_a_refresh_run_writes_the_snapshot(app):
    record = _finished(app, *_start(app, runs.REFRESH))

    assert (record["status"], record["label"], record["step"]) == (runs.SUCCEEDED, "Dashboard data", None)
    assert _pipeline(app)["version"] == 3
    assert (_data(app) / paths.ACTIVITY_FILE).exists()


def test_a_mark_applied_run_moves_a_scored_job_to_the_applied_tab(app, seed_job, tmp_db):
    job = seed_job(tmp_db(), url_suffix="scored", title="Data Engineer", company="Grist", state="scored",
                   tailored_resume_path=None, cover_letter_path=None)

    record = _finished(app, *_start(app, runs.MARK_APPLIED, f"--url={job['url']}"))

    assert (record["status"], record["label"], record["jobId"]) == (
        runs.SUCCEEDED, "Data Engineer · Grist", paths.job_id(job["url"]))
    card = _card(app, job["url"])
    assert (card["stage"], card["tab"], card["markable"]) == ("applied", "applied", False)


def test_a_mark_applied_run_on_an_applied_job_fails_not_markable(app, seed_job, tmp_db):
    job = seed_job(tmp_db(), url_suffix="sent", state="applied", apply_status="applied",
                   applied_at="2026-12-01T12:00:00+00:00")

    record = _finished(app, *_start(app, runs.MARK_APPLIED, f"--url={job['url']}"))

    assert (record["status"], record["error"]) == (runs.FAILED, "Not markable: applied")


def test_a_retailor_run_of_a_job_that_is_not_retailorable_fails_with_the_reason(app, seed_job, tmp_db):
    job = seed_job(tmp_db(), url_suffix="scored", state="scored", tailored_resume_path=None)

    record = _finished(app, *_start(app, runs.RETAILOR, f"--url={job['url']}"))

    assert record["status"] == runs.FAILED
    assert record["error"].startswith("Not re-tailorable")


# ── pruning ──────────────────────────────────────────────────────────────


def _seed_record(out_dir: Path, status: str, created: datetime, heartbeat: datetime) -> str:
    run_id = str(uuid.uuid4())
    record = {"version": 1, "id": run_id, "kind": runs.REFRESH, "status": status,
              "createdAt": created.isoformat(timespec="milliseconds"),
              "heartbeatAt": heartbeat.isoformat(timespec="milliseconds")}
    runs.runs_dir(out_dir).mkdir(parents=True, exist_ok=True)
    paths.write_json(runs.record_path(out_dir, run_id), record)
    runs.log_path(out_dir, run_id).write_text("log", encoding="utf-8")
    return run_id


def test_pruning_keeps_the_newest_finished_records_and_every_live_one(tmp_path):
    now = datetime.now(UTC)
    old_live = _seed_record(tmp_path, runs.RUNNING, now - timedelta(days=30), now)
    finished = [_seed_record(tmp_path, runs.SUCCEEDED, now - timedelta(minutes=i), now - timedelta(minutes=i))
                for i in range(5)]
    dead = _seed_record(tmp_path, runs.RUNNING, now - timedelta(minutes=10), now - timedelta(minutes=10))

    runs.prune(tmp_path, keep=3)

    kept = {p.stem for p in runs.runs_dir(tmp_path).glob("*.json")}
    assert kept == {old_live, *finished[:3]}
    assert dead not in {p.stem for p in runs.runs_dir(tmp_path).glob("*.log")}
