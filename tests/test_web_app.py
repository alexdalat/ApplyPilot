"""Launcher for the web dashboard: Tailscale binding, port choice, when to install, rebuild or refresh first."""

import fcntl
import json
import os
import shutil
import socket
import stat
import subprocess
from pathlib import Path

import pytest

from typer.testing import CliRunner

from applypilot import cli, config, web_app, web_export

LOOPBACK = "127.0.0.1"
MASTER = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
SOURCES_AT = 100
PREVIOUS_SNAPSHOT = {"jobs": [], "from": "the previous launch"}
# Stands in for `next start`: records the snapshot and the refresh flag it was started with, then exits.
FAKE_NEXT = """#!/bin/sh
read -r snapshot < "$APPLYPILOT_WEB_DATA/pipeline.json"
echo "$snapshot" > "$APPLYPILOT_WEB_DATA/../snapshot_at_start.json"
echo "$APPLYPILOT_REFRESH_ON_START" > "$APPLYPILOT_WEB_DATA/../refresh_on_start.txt"
echo "$APPLYPILOT_MIN_SCORE" > "$APPLYPILOT_WEB_DATA/../min_score.txt"
"""


@pytest.fixture
def fake_tailscale(tmp_path, monkeypatch):
    def _install(script_body: str) -> None:
        exe = tmp_path / "tailscale"
        exe.write_text(f"#!/bin/sh\n{script_body}\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("PATH", str(tmp_path))

    return _install


def test_tailscale_ip_is_the_first_address_printed(fake_tailscale):
    fake_tailscale("echo 100.98.196.62; echo 100.64.0.9")
    assert web_app.tailscale_ip() == "100.98.196.62"


def test_tailscale_ip_fails_when_no_address_is_printed(fake_tailscale):
    fake_tailscale("true")
    with pytest.raises(web_app.TailscaleUnavailable, match="no address"):
        web_app.tailscale_ip()


def test_tailscale_ip_fails_when_tailscale_errors(fake_tailscale):
    fake_tailscale("echo 'not logged in' >&2; exit 1")
    with pytest.raises(web_app.TailscaleUnavailable, match="not logged in"):
        web_app.tailscale_ip()


def test_tailscale_ip_fails_without_the_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(web_app.TailscaleUnavailable, match="not installed"):
        web_app.tailscale_ip()


def test_free_port_keeps_the_preferred_port_when_free():
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        port = probe.getsockname()[1]
    assert web_app.free_port(LOOPBACK, preferred=port) == port


def test_free_port_moves_off_a_taken_port():
    with socket.socket() as taken:
        taken.bind((LOOPBACK, 0))
        taken.listen()
        busy = taken.getsockname()[1]
        port = web_app.free_port(LOOPBACK, preferred=busy)
    assert port not in (busy, 0)


def _touch(path, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    os.utime(path, (mtime, mtime))


def test_build_is_stale_without_a_build(tmp_path):
    _touch(tmp_path / "app" / "page.tsx", 100)
    assert web_app.build_is_stale(tmp_path)


def test_build_is_stale_after_a_source_edit(tmp_path):
    _touch(tmp_path / web_app.BUILD_MARKER, 100)
    _touch(tmp_path / "lib" / "nested" / "data.ts", 200)
    assert web_app.build_is_stale(tmp_path)


def test_build_is_fresh_when_newer_than_every_source(tmp_path):
    _touch(tmp_path / "app" / "page.tsx", 100)
    _touch(tmp_path / "package.json", 100)
    _touch(tmp_path / web_app.BUILD_MARKER, 200)
    assert not web_app.build_is_stale(tmp_path)


def test_build_is_stale_after_an_interrupted_build(tmp_path):
    _touch(tmp_path / "app" / "page.tsx", 100)
    _touch(tmp_path / ".next" / "BUILD_ID", 200)
    assert web_app.build_is_stale(tmp_path)


def test_install_is_stale_when_lockfile_changed(tmp_path):
    _touch(tmp_path / "node_modules" / ".modules.yaml", 100)
    _touch(tmp_path / "pnpm-lock.yaml", 200)
    assert web_app.install_is_stale(tmp_path)


def test_install_is_fresh_after_installing_the_lockfile(tmp_path):
    _touch(tmp_path / "pnpm-lock.yaml", 100)
    _touch(tmp_path / "node_modules" / ".modules.yaml", 200)
    assert not web_app.install_is_stale(tmp_path)


def _snapshot(data_dir, mtime: float) -> None:
    for name in web_app.SNAPSHOT_FILES:
        _touch(data_dir / name, mtime)


def test_snapshot_is_stale_without_one(tmp_path):
    assert web_app.snapshot_is_stale(tmp_path / "web_data", tmp_path / "web")


def test_snapshot_is_stale_when_a_first_refresh_wrote_only_the_job_list(tmp_path):
    _touch(tmp_path / "web_data" / web_export.PIPELINE_FILE, 200)
    assert web_app.snapshot_is_stale(tmp_path / "web_data", tmp_path / "web")


def test_snapshot_is_stale_when_the_web_code_changed_after_it(tmp_path):
    _snapshot(tmp_path / "web_data", 100)
    _touch(tmp_path / "web" / "components" / "JobCardView.tsx", 200)
    assert web_app.snapshot_is_stale(tmp_path / "web_data", tmp_path / "web")


def test_snapshot_is_stale_when_one_of_its_files_predates_the_web_code(tmp_path):
    _touch(tmp_path / "web_data" / web_export.PIPELINE_FILE, 300)
    _touch(tmp_path / "web_data" / web_export.SKILL_INDEX_FILE, 100)
    _touch(tmp_path / "web" / "lib" / "types.ts", 200)
    assert web_app.snapshot_is_stale(tmp_path / "web_data", tmp_path / "web")


def test_snapshot_is_current_when_newer_than_the_web_code(tmp_path):
    _touch(tmp_path / "web" / "app" / "page.tsx", 100)
    _snapshot(tmp_path / "web_data", 200)
    assert not web_app.snapshot_is_stale(tmp_path / "web_data", tmp_path / "web")


@pytest.fixture
def dashboard(tmp_db, tmp_path, monkeypatch):
    """An installed, built web dir with a stand-in `next`, and an APPLYPILOT_DIR the export can run against."""
    tmp_db()
    shutil.copy(MASTER, tmp_path / "master_resume.tex")
    web = tmp_path / "web"
    _touch(web / "app" / "page.tsx", SOURCES_AT)
    _touch(web / "pnpm-lock.yaml", SOURCES_AT)
    _touch(web / "node_modules" / ".modules.yaml", SOURCES_AT + 1)
    _touch(web / web_app.BUILD_MARKER, SOURCES_AT + 1)
    fake_next = web / web_app.NEXT_BIN
    fake_next.parent.mkdir(parents=True, exist_ok=True)
    fake_next.write_text(FAKE_NEXT)
    fake_next.chmod(fake_next.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(web_app, "WEB_DIR", web)
    monkeypatch.setattr(web_app, "tailscale_ip", lambda: LOOPBACK)
    monkeypatch.setenv("APPLYPILOT_DIR", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(Path(web_export.__file__).parents[1]))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write_previous_snapshot(app_dir, mtime: float | None = None) -> None:
    data_dir = app_dir / web_export.WEB_DATA_DIR_NAME
    data_dir.mkdir()
    for name in web_app.SNAPSHOT_FILES:
        (data_dir / name).write_text(json.dumps(PREVIOUS_SNAPSHOT))
        if mtime is not None:
            os.utime(data_dir / name, (mtime, mtime))


def _started_with(app_dir) -> tuple[dict, str]:
    snapshot = json.loads((app_dir / "snapshot_at_start.json").read_text())
    return snapshot, (app_dir / "refresh_on_start.txt").read_text().strip()


def test_serve_starts_the_app_on_the_previous_snapshot_and_leaves_the_refresh_to_it(dashboard):
    _write_previous_snapshot(dashboard)

    web_app.serve(0)

    assert _started_with(dashboard) == (PREVIOUS_SNAPSHOT, "1")
    assert json.loads((dashboard / "web_data" / web_export.PIPELINE_FILE).read_text()) == PREVIOUS_SNAPSHOT


def _dashboard_min_score(app_dir, monkeypatch, *args: str) -> str:
    """The min score `applypilot dashboard <args>` hands the web app."""
    monkeypatch.setattr(cli, "_bootstrap", lambda: None)
    _write_previous_snapshot(app_dir)

    result = CliRunner().invoke(cli.app, ["dashboard", *args])

    assert result.exit_code == 0, result.output
    return (app_dir / "min_score.txt").read_text().strip()


def test_dashboard_starts_at_the_configured_min_score(dashboard, monkeypatch):
    assert _dashboard_min_score(dashboard, monkeypatch) == str(config.DEFAULTS["min_score"])


def test_dashboard_min_score_flag_overrides_the_configured_one(dashboard, monkeypatch):
    assert _dashboard_min_score(dashboard, monkeypatch, "--min-score", "0") == "0"


def test_serve_refreshes_before_starting_the_app_without_a_snapshot(dashboard):
    web_app.serve(0)

    snapshot, refresh_on_start = _started_with(dashboard)
    assert snapshot["jobs"] == []
    assert "generatedAt" in snapshot
    assert refresh_on_start == "0"


def test_serve_refreshes_first_when_the_web_code_changed_since_the_snapshot(dashboard):
    _write_previous_snapshot(dashboard, mtime=SOURCES_AT - 1)

    web_app.serve(0)

    snapshot, refresh_on_start = _started_with(dashboard)
    assert "generatedAt" in snapshot
    assert refresh_on_start == "0"


def test_serve_does_not_start_the_app_when_the_refresh_fails(dashboard):
    (dashboard / "master_resume.tex").unlink()

    with pytest.raises(web_app.RefreshFailed):
        web_app.serve(0)

    assert not (dashboard / "snapshot_at_start.json").exists()


SLOW_EXPORT = """#!/bin/sh
echo $$ > "{pid_file}"
exec sleep 60
"""
# Fails the build, once the export it should stop has started.
FAILING_PNPM = """#!/bin/sh
while [ ! -s "{pid_file}" ]; do sleep 0.05; done
exit 1
"""


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_serve_stops_the_export_and_starts_no_app_when_the_build_fails(dashboard, monkeypatch):
    pid_file = dashboard / "export.pid"
    bin_dir = dashboard / "bin"
    _script(bin_dir / "pnpm", FAILING_PNPM.format(pid_file=pid_file))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(web_app.sys, "executable", str(_script(dashboard / "export", SLOW_EXPORT.format(pid_file=pid_file))))
    _touch(web_app.WEB_DIR / web_app.BUILD_MARKER, SOURCES_AT - 1)

    with pytest.raises(subprocess.CalledProcessError):
        web_app.serve(0)

    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert not (dashboard / "snapshot_at_start.json").exists()


# Interrupts serve() while it waits for the export, as a SIGINT sent to the dashboard process alone does.
INTERRUPTING_EXPORT = """#!/bin/sh
echo $$ > "{pid_file}"
sleep {delay}
kill -INT $PPID
exec sleep 60
"""
INTERRUPT_DELAY_S = 0.5


def test_serve_stops_the_export_when_interrupted_while_waiting_for_it(dashboard, monkeypatch):
    pid_file = dashboard / "export.pid"
    export = _script(dashboard / "export", INTERRUPTING_EXPORT.format(pid_file=pid_file, delay=INTERRUPT_DELAY_S))
    monkeypatch.setattr(web_app.sys, "executable", str(export))

    with pytest.raises(KeyboardInterrupt):
        web_app.serve(0)

    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert not (dashboard / "snapshot_at_start.json").exists()


PASSING_PNPM = "#!/bin/sh\nexit 0\n"


def _stale_build_with_pnpm(dashboard, monkeypatch, pnpm_body: str) -> None:
    bin_dir = dashboard / "bin"
    _script(bin_dir / "pnpm", pnpm_body)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    _touch(web_app.WEB_DIR / web_app.BUILD_MARKER, SOURCES_AT - 1)


@pytest.fixture
def running_dashboard(dashboard):
    """Another dashboard serving from the same web dir."""
    with open(web_app.WEB_DIR / web_app.SERVE_LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        yield dashboard


def test_serve_marks_the_build_complete_after_a_successful_build(dashboard, monkeypatch):
    _write_previous_snapshot(dashboard)
    _stale_build_with_pnpm(dashboard, monkeypatch, PASSING_PNPM)

    web_app.serve(0)

    assert not web_app.build_is_stale(web_app.WEB_DIR)


def test_serve_refuses_to_rebuild_under_a_running_dashboard(running_dashboard, monkeypatch):
    _write_previous_snapshot(running_dashboard)
    built = running_dashboard / "built"
    _stale_build_with_pnpm(running_dashboard, monkeypatch, f'#!/bin/sh\ntouch "{built}"\n')

    with pytest.raises(web_app.DashboardBusy):
        web_app.serve(0)

    assert not built.exists()
    assert not (running_dashboard / "snapshot_at_start.json").exists()


def test_serve_starts_beside_a_running_dashboard_when_the_build_is_current(running_dashboard):
    _write_previous_snapshot(running_dashboard)

    web_app.serve(0)

    assert _started_with(running_dashboard) == (PREVIOUS_SNAPSHOT, "1")


def test_serve_never_builds_under_a_running_dashboard_when_sources_change_after_it_takes_the_lock(
    running_dashboard, monkeypatch
):
    _write_previous_snapshot(running_dashboard)
    built = running_dashboard / "built"
    _script(running_dashboard / "bin" / "pnpm", f'#!/bin/sh\ntouch "{built}"\n')
    monkeypatch.setenv("PATH", f"{running_dashboard / 'bin'}{os.pathsep}{os.environ['PATH']}")
    snapshot_is_stale = web_app.snapshot_is_stale

    # Stands in for a source edit (a git pull) landing just after serve() chose a shared lock.
    def edit_sources_then_check(data_dir, web_dir):
        _touch(web_dir / "app" / "page.tsx", SOURCES_AT + 2)
        return snapshot_is_stale(data_dir, web_dir)

    monkeypatch.setattr(web_app, "snapshot_is_stale", edit_sources_then_check)

    web_app.serve(0)

    assert not built.exists()


def test_serve_leaves_the_build_stale_when_a_source_changes_during_it(dashboard, monkeypatch):
    _write_previous_snapshot(dashboard)
    _stale_build_with_pnpm(dashboard, monkeypatch, f'#!/bin/sh\ntouch "{web_app.WEB_DIR / "app" / "page.tsx"}"\n')

    web_app.serve(0)

    assert web_app.build_is_stale(web_app.WEB_DIR)
