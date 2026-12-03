"""web_export as a process: concurrent runs (Refresh during a Re-tailor) and the Re-tailor exit status."""

import json
import multiprocessing
import shutil
from pathlib import Path

import pytest

from applypilot import config, skill_dashboard, web_export

MASTER = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
RETAILOR_URL = "https://example.com/job/retailor"
KEPT_RESULT = {"approved": 0, "failed": 1, "errors": 0, "skipped": 0, "elapsed": 1.0}
APPROVED_RESULT = {"approved": 1, "failed": 0, "errors": 0, "skipped": 0, "elapsed": 1.0}

WRITES_PER_PROCESS = 200
STALE_PAGES = 2000
PAYLOAD_ROWS = 2000
FORK = multiprocessing.get_context("fork")


def _payload(tag: str) -> dict:
    return {"writer": tag, "jobs": [{"title": f"{tag}-{i}"} for i in range(PAYLOAD_ROWS)]}


def _run_concurrently(target, args_per_process: list[tuple]) -> list[str]:
    """Start every process on one barrier; return the repr of each exception a child raised."""
    errors = FORK.Queue()
    barrier = FORK.Barrier(len(args_per_process))

    def _child(*args):
        barrier.wait()
        try:
            target(*args)
        except Exception as error:  # reported to the parent, which asserts there were none
            errors.put(repr(error))

    processes = [FORK.Process(target=_child, args=args) for args in args_per_process]
    for process in processes:
        process.start()
    for process in processes:
        process.join()
    found = []
    while not errors.empty():
        found.append(errors.get())
    return found


def _write_pipeline_repeatedly(path, tag):
    for _ in range(WRITES_PER_PROCESS):
        web_export._write_json(path, _payload(tag))


def _save_canon_repeatedly(path, tag):
    for _ in range(WRITES_PER_PROCESS):
        skill_dashboard._save_canon(path, {tag: tag})


def test_concurrent_snapshot_writers_both_succeed_with_a_whole_file(tmp_path):
    target = tmp_path / web_export.PIPELINE_FILE

    errors = _run_concurrently(_write_pipeline_repeatedly, [(target, "A"), (target, "B")])

    assert errors == []
    assert json.loads(target.read_text(encoding="utf-8")) in (_payload("A"), _payload("B"))


def test_concurrent_snapshot_writers_leave_no_temp_files(tmp_path):
    target = tmp_path / web_export.PIPELINE_FILE

    _run_concurrently(_write_pipeline_repeatedly, [(target, "A"), (target, "B")])

    assert [path.name for path in tmp_path.iterdir()] == [web_export.PIPELINE_FILE]


def test_concurrent_canon_writers_both_succeed(tmp_path):
    target = tmp_path / skill_dashboard.SKILL_CANON_FILE

    errors = _run_concurrently(_save_canon_repeatedly, [(target, "a"), (target, "b")])

    assert errors == []
    assert json.loads(target.read_text(encoding="utf-8"))["labels"] in ({"a": "a"}, {"b": "b"})


def test_concurrent_stale_page_sweeps_both_succeed(tmp_path):
    jobs_dir = tmp_path / web_export.SKILL_JOBS_DIR
    jobs_dir.mkdir()
    kept = "kept" + web_export.JSON_SUFFIX
    (jobs_dir / kept).write_text("{}", encoding="utf-8")
    for i in range(STALE_PAGES):
        (jobs_dir / f"job_{i}{web_export.JSON_SUFFIX}").write_text("{}", encoding="utf-8")

    errors = _run_concurrently(web_export._remove_stale_pages, [(jobs_dir, {kept}), (jobs_dir, {kept})])

    assert errors == []
    assert [path.name for path in jobs_dir.iterdir()] == [kept]


@pytest.fixture
def retailor_cli(tmp_db, tmp_path, monkeypatch):
    """Runs main(--retailor) against an empty temp DB; run_retailoring is replaced because it makes paid LLM calls."""
    tmp_db()
    master = tmp_path / MASTER.name
    shutil.copy(MASTER, master)
    monkeypatch.setattr(config, "MASTER_RESUME_PATH", master)
    # load_env reads the owner's real ~/.applypilot/.env.
    monkeypatch.setattr(config, "load_env", lambda: None)
    out_dir = tmp_path / "web_data"

    def _run(result: dict) -> None:
        monkeypatch.setattr(web_export, "run_retailoring", lambda urls: result)
        web_export.main([str(out_dir), f"--retailor={RETAILOR_URL}"])

    return _run, out_dir


def test_retailor_that_kept_the_previous_resume_exits_with_the_kept_code(retailor_cli):
    run, _ = retailor_cli

    with pytest.raises(SystemExit) as exited:
        run(KEPT_RESULT)

    assert exited.value.code == web_export.KEPT_PREVIOUS_EXIT


def test_retailor_that_kept_the_previous_resume_says_why_on_stderr(retailor_cli, capsys):
    run, _ = retailor_cli

    with pytest.raises(SystemExit):
        run(KEPT_RESULT)

    assert "kept the previous resume" in capsys.readouterr().err


def test_retailor_that_kept_the_previous_resume_still_refreshes_the_snapshot(retailor_cli):
    run, out_dir = retailor_cli

    with pytest.raises(SystemExit):
        run(KEPT_RESULT)

    assert (out_dir / web_export.PIPELINE_FILE).exists()


def test_approved_retailor_exits_normally(retailor_cli):
    run, out_dir = retailor_cli

    run(APPROVED_RESULT)

    assert (out_dir / web_export.PIPELINE_FILE).exists()
