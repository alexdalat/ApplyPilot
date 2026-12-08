"""Run records: one JSON file per dashboard action, written only by the process doing the work.

A record is rewritten every HEARTBEAT_S while its process lives, so a reader can tell a run that died without
finishing (heartbeat older than STALE_RUN_S) from one that is still working. Tailoring runs share
MAX_TAILOR_RUNS slots, taken in submission order.
"""

from __future__ import annotations

import json
import re
import signal
import threading
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from applypilot.dashboard.locks import Busy, try_lock
from applypilot.dashboard.paths import JSON_SUFFIX, LOG_SUFFIX, RUNS_DIR, SLOTS_DIR, write_json

HEARTBEAT_S = 10
STALE_RUN_S = 45
MAX_TAILOR_RUNS = 3
RUN_HISTORY = 100
SLOT_POLL_S = 2
RUN_VERSION = 1
RUN_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

TAILOR, RETAILOR, MARK_APPLIED, REFRESH = "tailor", "retailor", "mark-applied", "refresh"
KINDS = (TAILOR, RETAILOR, MARK_APPLIED, REFRESH)
URL_KINDS = (RETAILOR, MARK_APPLIED)
SLOT_KINDS = (TAILOR, RETAILOR)

WAITING, RUNNING, SUCCEEDED, FAILED, INTERRUPTED = "waiting", "running", "succeeded", "failed", "interrupted"
ACTIVE = (WAITING, RUNNING)
STEP_QUEUED, STEP_TAILORING, STEP_COVER, STEP_UPDATING = "Queued", "Tailoring", "Cover letter", "Updating dashboard"
INTERRUPTED_ERROR = "Interrupted"
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


class Interrupted(BaseException):
    """A stop signal reached the run; a BaseException so no `except Exception` on the way swallows it."""


class RunFailed(Exception):
    """The run ended without doing its work; the message is the one line the owner reads."""


def one_line(error: BaseException) -> str:
    return " ".join(f"{type(error).__name__}: {error}".split())


def iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def runs_dir(out_dir: Path) -> Path:
    return out_dir / RUNS_DIR


def record_path(out_dir: Path, run_id: str) -> Path:
    return runs_dir(out_dir) / (run_id + JSON_SUFFIX)


def log_path(out_dir: Path, run_id: str) -> Path:
    return runs_dir(out_dir) / (run_id + LOG_SUFFIX)


def read_records(out_dir: Path) -> list[dict]:
    records = []
    for path in runs_dir(out_dir).glob(f"*{JSON_SUFFIX}"):
        if not RUN_ID.match(path.stem):
            continue
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            continue  # pruned by another run between the listing and the read
    return records


def is_live(record: dict, now: datetime) -> bool:
    """Waiting or running, and its process wrote a heartbeat within STALE_RUN_S."""
    if record["status"] not in ACTIVE:
        return False
    return (now - datetime.fromisoformat(record["heartbeatAt"])).total_seconds() <= STALE_RUN_S


def prune(out_dir: Path, keep: int = RUN_HISTORY) -> None:
    """Delete the record and log of finished runs beyond the newest `keep`; a live run is never touched."""
    now = datetime.now(UTC)
    finished = sorted((r for r in read_records(out_dir) if not is_live(r, now)),
                      key=lambda r: (r["createdAt"], r["id"]), reverse=True)
    for record in finished[keep:]:
        record_path(out_dir, record["id"]).unlink(missing_ok=True)
        log_path(out_dir, record["id"]).unlink(missing_ok=True)


def _raise_interrupted(signum, frame) -> None:
    raise Interrupted


def catch_stop_signals() -> None:
    for signum in STOP_SIGNALS:
        signal.signal(signum, _raise_interrupted)


def ignore_stop_signals() -> None:
    for signum in STOP_SIGNALS:
        signal.signal(signum, signal.SIG_IGN)


class Run:
    """The record of one run, owned by this process; every write goes through one lock and an atomic rename."""

    def __init__(self, out_dir: Path, run_id: str, kind: str):
        now = iso_now()
        self.out_dir = out_dir
        self.path = record_path(out_dir, run_id)
        self.data = {
            "version": RUN_VERSION, "id": run_id, "kind": kind, "label": "", "status": WAITING, "step": STEP_QUEUED,
            "createdAt": now, "startedAt": None, "finishedAt": None, "heartbeatAt": now,
            "jobId": None, "jobUrl": None, "error": None, "notice": None, "input": None,
        }
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._heartbeat = threading.Thread(target=self._beat, daemon=True)

    def create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._write()
        self._heartbeat.start()

    def _write(self) -> None:
        write_json(self.path, self.data)

    def update(self, **fields) -> None:
        with self._lock:
            self.data.update(fields)
            self.data["heartbeatAt"] = iso_now()
            self._write()

    def _beat(self) -> None:
        while not self._stop.wait(HEARTBEAT_S):
            self.update()

    def start(self, step: str) -> None:
        self.update(status=RUNNING, step=step, startedAt=self.data["startedAt"] or iso_now())

    def add_notice(self, notice: str) -> None:
        self.update(notice="; ".join(filter(None, (self.data["notice"], notice))))

    def finish(self, status: str, error: str | None = None) -> None:
        """Stop the heartbeat, then write the final record last."""
        self._stop.set()
        if self._heartbeat.is_alive():
            self._heartbeat.join()
        self.update(status=status, step=None, finishedAt=iso_now(), error=error)

    def _earlier_waiting(self) -> bool:
        now = datetime.now(UTC)
        mine = (self.data["createdAt"], self.data["id"])
        return any(
            r["kind"] in SLOT_KINDS and r["status"] == WAITING and is_live(r, now) and (r["createdAt"], r["id"]) < mine
            for r in read_records(self.out_dir)
        )

    def take_slot(self, held: ExitStack) -> None:
        """Wait for a tailoring slot, after every live run submitted earlier has taken one; it stays in `held`."""
        slot_dir = runs_dir(self.out_dir) / SLOTS_DIR
        while True:
            if not self._earlier_waiting():
                for index in range(MAX_TAILOR_RUNS):
                    try:
                        held.enter_context(try_lock(slot_dir / f"{index}.lock"))
                    except Busy:
                        continue
                    return
            time.sleep(SLOT_POLL_S)
