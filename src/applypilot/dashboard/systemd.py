"""The pipeline's systemd user timers, read through busctl (raw usec values, per-step exit status) and the journal."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath

TIMERS = (
    ("applypilot-discover", "Nightly crawl"),
    ("applypilot-daily", "Daily tailor and apply"),
    ("applypilot-track", "Email tracking"),
)
BUSCTL = "busctl"
JOURNALCTL = "journalctl"
DESTINATION = "org.freedesktop.systemd1"
UNIT_PATH = "/org/freedesktop/systemd1/unit/"
UNIT_INTERFACE = "org.freedesktop.systemd1.Unit"
TIMER_INTERFACE = "org.freedesktop.systemd1.Timer"
SERVICE_INTERFACE = "org.freedesktop.systemd1.Service"
LOADED = "loaded"
ACTIVE = "active"
RUNNING_STATES = frozenset({"activating", "active", "reloading", "deactivating"})
USEC_PER_S = 1_000_000
# systemd's "no time" for NextElapseUSecRealtime.
USEC_INFINITY = 2**64 - 1
RECENT_RUNS = 7
RECENT_DAYS = 14
# Message ids from systemd's catalog.
MESSAGE_STARTED = "7d4958e842da4a758f6c1cdc7b36dcc5"
MESSAGE_FINISHED = "39f53479d3a045ac8e11786248231fbf"
MESSAGE_FAILED = "be02cf6855d2428ba40df7e9d022f03d"
MESSAGE_STOPPED = "9d1aaa27d60140bd96365438aad20286"
MESSAGE_UNIT_RESULT = "d9b373ed55a64feb8242e02dbe79a49c"
SUCCESS = "success"
FAILED = "failed"
STOPPED = "stopped"
# The applypilot subcommand of a step -> its label; apply runs wrapped in xvfb-run, so the whole argv is scanned.
STEP_LABELS = (
    (("run", "tailor"), "Tailor"),
    (("apply",), "Apply"),
    (("run", "discover"), "Crawl"),
    (("track",), "Track emails"),
)
PROGRAM_LABELS = {"applypilot-sheet-sync": "Sheet sync"}
# ExecStart entries: (path, argv, ignore, startUs, startMono, exitUs, exitMono, pid, code, status).
EXEC_ARGV, EXEC_IGNORE, EXEC_START, EXEC_EXIT, EXEC_STATUS = 1, 2, 3, 5, 9
CALENDAR_NEXT = 2
# systemd stamps a run's first step tens of microseconds before the unit's InactiveExitTimestamp.
STEP_START_SLACK_US = USEC_PER_S


def bus_path(unit: str) -> str:
    """The unit's object path: every byte outside [A-Za-z0-9] written as _xx."""
    return UNIT_PATH + "".join(c if c.isascii() and c.isalnum() else f"_{ord(c):02x}" for c in unit)


def usec_iso(value: int) -> str:
    return datetime.fromtimestamp(value / USEC_PER_S, UTC).isoformat(timespec="seconds")


def parse_properties(text: str) -> list:
    """busctl --json=short prints one {"type", "data"} object per property, in the order asked."""
    return [json.loads(line)["data"] for line in text.splitlines() if line.strip()]


def _get(unit: str, interface: str, *names: str) -> dict:
    result = subprocess.run(
        [BUSCTL, "--user", "--json=short", "get-property", DESTINATION, bus_path(unit), interface, *names],
        capture_output=True, text=True, check=True,
    )
    return dict(zip(names, parse_properties(result.stdout), strict=True))


def step_label(argv: list[str]) -> str:
    for words, label in STEP_LABELS:
        if all(word in argv for word in words):
            return label
    program = PurePath(argv[0]).name
    return PROGRAM_LABELS.get(program, program)


def steps(exec_start: list, started_us: int) -> list[dict]:
    """The steps of the run that started at `started_us`; a step that has not run in it is left out."""
    result = []
    for entry in exec_start:
        if entry[EXEC_START] < started_us - STEP_START_SLACK_US:
            continue
        exited = entry[EXEC_EXIT] > 0
        result.append({
            "label": step_label(entry[EXEC_ARGV]),
            "startedAt": usec_iso(entry[EXEC_START]),
            "finishedAt": usec_iso(entry[EXEC_EXIT]) if exited else None,
            # A killed step (code 2) keeps its signal number.
            "exitStatus": entry[EXEC_STATUS] if exited else None,
            "ignored": entry[EXEC_IGNORE],
        })
    return result


def pair_runs(lines: list[dict]) -> list[dict]:
    """Finished runs from the manager's journal lines, newest first; a start with no end yet is left out."""
    runs = []
    started = result = None
    for line in lines:
        message = line.get("MESSAGE_ID")
        at = int(line["__REALTIME_TIMESTAMP"])
        if message == MESSAGE_STARTED:
            started, result = at, None
        elif message == MESSAGE_UNIT_RESULT:
            result = line["UNIT_RESULT"]
        elif message in (MESSAGE_FINISHED, MESSAGE_FAILED, MESSAGE_STOPPED) and started is not None:
            if message == MESSAGE_FINISHED:
                result = SUCCESS
            runs.append({
                "startedAt": usec_iso(started),
                "finishedAt": usec_iso(at),
                "result": result or (FAILED if message == MESSAGE_FAILED else STOPPED),
            })
            started = result = None
    return runs[::-1][:RECENT_RUNS]


def recent_runs(unit: str) -> list[dict]:
    if shutil.which(JOURNALCTL) is None:
        return []
    output = subprocess.run(
        [JOURNALCTL, "--user", "-u", f"{unit}.service", f"--since=-{RECENT_DAYS}d", "-o", "json",
         "--output-fields=MESSAGE_ID,UNIT_RESULT", "_COMM=systemd", "--no-pager"],
        capture_output=True, text=True, check=True,
    ).stdout
    return pair_runs([json.loads(line) for line in output.splitlines() if line.strip()])


@dataclass(frozen=True)
class Unit:
    """A timer's view for stats.json, and the argv of each of its service's steps."""

    view: dict
    argvs: list[list[str]]


def _window(enabled: bool, calendar: list, delay_us: int) -> dict | None:
    if not enabled or not delay_us or not calendar:
        return None
    start = min(entry[CALENDAR_NEXT] for entry in calendar)
    return {"start": usec_iso(start), "end": usec_iso(start + delay_us)}


def _running(service: dict, exec_start: list) -> dict | None:
    if service["ActiveState"] not in RUNNING_STATES:
        return None
    current = [i for i, entry in enumerate(exec_start) if entry[EXEC_START] > 0 and entry[EXEC_EXIT] == 0]
    if not current:
        return None
    step = current[-1]
    return {
        "since": usec_iso(service["InactiveExitTimestamp"]),
        "step": step + 1,
        "steps": len(exec_start),
        "label": step_label(exec_start[step][EXEC_ARGV]),
    }


def _last(service: dict, exec_start: list, running: bool) -> dict | None:
    started_us = service["InactiveExitTimestamp"]
    if not started_us:
        return None
    ended_us = service["InactiveEnterTimestamp"]
    finished = ended_us > started_us and not running
    return {
        "startedAt": usec_iso(started_us),
        "finishedAt": usec_iso(ended_us) if finished else None,
        "result": service["Result"] if finished else None,
        "steps": steps(exec_start, started_us),
    }


def read_unit(unit: str, label: str) -> Unit:
    timer_unit = _get(f"{unit}.timer", UNIT_INTERFACE, "LoadState", "ActiveState")
    service_unit = _get(f"{unit}.service", UNIT_INTERFACE,
                        "LoadState", "ActiveState", "InactiveExitTimestamp", "InactiveEnterTimestamp")
    view = {"unit": unit, "label": label, "installed": False, "enabled": False, "nextAt": None, "window": None,
            "running": None, "last": None, "recent": []}
    if timer_unit["LoadState"] != LOADED or service_unit["LoadState"] != LOADED:
        return Unit(view=view, argvs=[])
    timer = _get(f"{unit}.timer", TIMER_INTERFACE, "NextElapseUSecRealtime", "TimersCalendar", "RandomizedDelayUSec")
    service = service_unit | _get(f"{unit}.service", SERVICE_INTERFACE, "Result", "ExecStart")
    exec_start = service["ExecStart"]
    enabled = timer_unit["ActiveState"] == ACTIVE
    next_us = timer["NextElapseUSecRealtime"]
    running = _running(service, exec_start)
    view |= {
        "installed": True,
        "enabled": enabled,
        "nextAt": usec_iso(next_us) if enabled and next_us not in (0, USEC_INFINITY) else None,
        "window": _window(enabled, timer["TimersCalendar"], timer["RandomizedDelayUSec"]),
        "running": running,
        "last": _last(service, exec_start, running is not None),
        "recent": recent_runs(unit),
    }
    return Unit(view=view, argvs=[entry[EXEC_ARGV] for entry in exec_start])


def read_units() -> list[Unit] | None:
    """Each pipeline timer in display order; None on a host without busctl. A failing busctl raises."""
    if shutil.which(BUSCTL) is None:
        return None
    return [read_unit(unit, label) for unit, label in TIMERS]
