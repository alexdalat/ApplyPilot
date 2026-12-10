"""The pipeline timers as the Stats tab shows them, read from real busctl and journal captures of the dashboard host.

Captured on 2026-12-10: the daily timer stopped, the crawl killed at its 22 h timeout, the track step exiting 1 behind a
`success` service. `daily-enabled.timer.*` (the daily timer started again) and `discover-running.service.*` (the crawl
mid-run) are the same captures with the started or running values a live capture would show written in.
"""

import json
import stat
import sys
from pathlib import Path

import pytest

from applypilot.dashboard import systemd

FIXTURES = Path(__file__).parent / "fixtures" / "systemd"
INTERFACES = {"Unit": systemd.UNIT_INTERFACE, "Timer": systemd.TIMER_INTERFACE, "Service": systemd.SERVICE_INTERFACE}
UNITS = {"discover": "applypilot-discover", "daily": "applypilot-daily", "track": "applypilot-track"}
STUB = """#!{python}
import json, sys
from pathlib import Path
answers = json.loads(Path({answers!r}).read_text())
key = " ".join(arg for arg in sys.argv[1:] if not arg.startswith("--since="))
for pattern, path in answers.items():
    if pattern in key:
        sys.stdout.write(Path(path).read_text() if path else "")
        sys.exit(0)
sys.stderr.write("Failed to connect to bus: No such file or directory\\n")
sys.exit(1)
"""


def _stub(directory: Path, name: str, answers: dict[str, str]) -> None:
    (directory / f"{name}.json").write_text(json.dumps(answers))
    exe = directory / name
    exe.write_text(STUB.format(python=sys.executable, answers=str(directory / f"{name}.json")))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


def _bus_answers(fixtures: dict[str, str]) -> dict[str, str]:
    """`unit kind` -> fixture prefix, e.g. {"applypilot-daily timer": "daily-enabled"}."""
    answers = {}
    for key, prefix in fixtures.items():
        unit, kind = key.split()
        for short, interface in INTERFACES.items():
            path = FIXTURES / f"{prefix}.{kind}.{short}.json"
            if path.exists():
                answers[f"{systemd.bus_path(f'{unit}.{kind}')} {interface}"] = str(path)
    return answers


@pytest.fixture
def host(tmp_path, monkeypatch):
    """Put stub busctl and journalctl on PATH; overrides swap one unit's capture for another."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setattr(systemd, "BUSCTL", "busctl")

    def _install(overrides: dict[str, str] | None = None, journal: bool = True) -> Path:
        fixtures = {f"{unit} {kind}": name for name, unit in UNITS.items() for kind in ("timer", "service")}
        fixtures |= overrides or {}
        _stub(bin_dir, "busctl", _bus_answers(fixtures))
        if journal:
            _stub(bin_dir, "journalctl", {f"-u {unit}.service": str(FIXTURES / f"{name}.journal.json")
                                          for name, unit in UNITS.items()})
        return bin_dir

    return _install


def _view(unit: str) -> dict:
    return next(u.view for u in systemd.read_units() if u.view["unit"] == unit)


def test_a_stopped_timer_reads_off_with_no_next_run_and_no_window(host):
    host()

    daily = _view("applypilot-daily")

    assert (daily["installed"], daily["enabled"], daily["nextAt"], daily["window"]) == (True, False, None, None)


def test_the_daily_window_runs_from_nine_to_five_new_york_time_on_the_next_calendar_day(host):
    host({"applypilot-daily timer": "daily-enabled"})

    daily = _view("applypilot-daily")

    assert daily["window"] == {"start": "2026-12-11T14:00:00+00:00", "end": "2026-12-11T22:00:00+00:00"}
    assert daily["nextAt"] == "2026-12-11T17:00:00+00:00"


def test_the_never_value_of_the_next_elapse_reads_as_no_next_run(host):
    host({"applypilot-daily timer": "daily-enabled"})
    infinite = '{"type":"t","data":18446744073709551615}\n'
    enabled = (FIXTURES / "daily-enabled.timer.Timer.json").read_text().splitlines(keepends=True)
    patched = Path(systemd.shutil.which("busctl")).parent / "never.timer.Timer.json"
    patched.write_text(infinite + "".join(enabled[1:]))
    answers_file = patched.parent / "busctl.json"
    answers = json.loads(answers_file.read_text())
    answers[f"{systemd.bus_path('applypilot-daily.timer')} {systemd.TIMER_INTERFACE}"] = str(patched)
    answers_file.write_text(json.dumps(answers))

    assert _view("applypilot-daily")["nextAt"] is None


def test_a_running_crawl_reads_step_one_of_one_since_its_start(host):
    host({"applypilot-discover service": "discover-running"})

    discover = _view("applypilot-discover")

    assert discover["running"] == {"since": "2026-12-10T23:08:44+00:00", "step": 1, "steps": 1, "label": "Crawl"}
    assert (discover["last"]["finishedAt"], discover["last"]["result"]) == (None, None)


def test_a_step_that_failed_behind_an_ignoring_prefix_shows_its_exit_status_while_the_run_succeeded(host):
    host()

    last = _view("applypilot-track")["last"]

    assert last["result"] == "success"
    assert [(s["label"], s["exitStatus"], s["ignored"]) for s in last["steps"]] == [
        ("Track emails", 1, True), ("Sheet sync", 0, False)]


def test_a_crawl_killed_at_its_timeout_reads_timeout_and_its_step_the_kill_signal(host):
    host()

    last = _view("applypilot-discover")["last"]

    assert (last["result"], last["finishedAt"]) == ("timeout", "2026-12-10T21:07:58+00:00")
    assert [(s["label"], s["exitStatus"]) for s in last["steps"]] == [("Crawl", 15)]


def test_the_daily_run_labels_its_tailor_and_its_xvfb_wrapped_apply_step(host):
    host()

    assert [s["label"] for s in _view("applypilot-daily")["last"]["steps"]] == ["Tailor", "Apply"]


def test_steps_from_before_the_last_start_are_dropped():
    yesterday, today = 1796760000000000, 1796846400000000
    first = ["/bin/x", ["/bin/x", "track"], True, today - 63, 0, today + 9_000_000, 0, 1, 1, 0]
    second_from_yesterday = ["/bin/y", ["/bin/y"], False, yesterday, 0, yesterday + 60_000_000, 0, 2, 1, 0]

    run = systemd.steps([first, second_from_yesterday], started_us=today)

    assert [s["label"] for s in run] == ["Track emails"]


def test_journal_pairing_gives_finished_runs_newest_first_with_the_timeout_from_the_unit_result():
    lines = [json.loads(line) for line in (FIXTURES / "discover.journal.json").read_text().splitlines()]

    runs = systemd.pair_runs(lines)

    assert [(r["startedAt"], r["result"]) for r in runs] == [
        ("2026-12-09T23:07:57+00:00", "timeout"),
        ("2026-12-08T23:01:45+00:00", "success"),
        ("2026-12-07T22:23:53+00:00", "success"),
    ]


def test_a_start_with_no_end_yet_is_left_out_of_recent_runs():
    lines = [json.loads(line) for line in (FIXTURES / "discover.journal.json").read_text().splitlines()]
    open_start = {"MESSAGE_ID": systemd.MESSAGE_STARTED, "__REALTIME_TIMESTAMP": "1796944124001000"}

    assert systemd.pair_runs([*lines, open_start]) == systemd.pair_runs(lines)


def test_a_run_stopped_by_hand_ends_at_its_stop():
    lines = [json.loads(line) for line in (FIXTURES / "track.journal.json").read_text().splitlines()]

    results = [r["result"] for r in systemd.pair_runs(lines)]

    assert results == ["success", "success", "success", "stopped", "success"]


def test_a_unit_that_is_not_installed_reads_not_installed(host):
    host({"applypilot-track timer": "missing", "applypilot-track service": "missing"})

    track = _view("applypilot-track")

    assert (track["installed"], track["last"], track["recent"]) == (False, None, [])


def test_no_busctl_on_the_host_reads_as_no_timers(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))

    assert systemd.read_units() is None


def test_a_failing_busctl_raises(host):
    bin_dir = host()
    (bin_dir / "busctl.json").write_text("{}")

    with pytest.raises(Exception, match="returned non-zero exit status 1"):
        systemd.read_units()


def test_no_journalctl_on_the_host_reads_as_no_recent_runs(host):
    host(journal=False)

    assert _view("applypilot-discover")["recent"] == []
