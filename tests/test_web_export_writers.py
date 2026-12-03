"""Concurrent web_export processes (Refresh during a Re-tailor) must not crash each other's writes or sweeps."""

import json
import multiprocessing

from applypilot import skill_dashboard, web_export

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
