"""Serve the Next.js dashboard (`web/`) in the foreground, bound to this machine's Tailscale IP only."""

from __future__ import annotations

import fcntl
import os
import signal
import socket
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from rich.console import Console

from applypilot.dashboard import paths

console = Console()

WEB_DIR = Path(__file__).resolve().parents[3] / "web"
PREFERRED_PORT = 3110
# `next build` empties .next first and writes BUILD_ID before the prerender manifest, so BUILD_ID alone can belong to
# an interrupted build. This marker is written only after `pnpm build` exits 0.
BUILD_MARKER = Path(".next") / "applypilot-build-complete"
# Held shared by every serving dashboard and exclusively while one installs or builds, which would pull files from
# under a running `next start` (ENOENT on .next/prerender-manifest.json).
SERVE_LOCK = Path(".next-serve.lock")
SOURCE_DIRS = ("app", "features", "server", "shared", "ui")
SOURCE_FILES = ("instrumentation.ts", "next.config.ts", "package.json", "pnpm-lock.yaml", "tsconfig.json")
INSTALL_MARKER = Path("node_modules") / ".modules.yaml"
LOCKFILE = "pnpm-lock.yaml"
NEXT_BIN = Path("node_modules") / ".bin" / "next"
SHUTDOWN_TIMEOUT_S = 10
DASHBOARD_MODULE = "applypilot.dashboard"
REFRESH_COMMAND = "refresh"
STATS_COMMAND = "stats"
STATS_INTERVAL_S = 60
STATS_TIMEOUT_S = 120
# Read by web/instrumentation.ts.
REFRESH_ON_START_ENV = "APPLYPILOT_REFRESH_ON_START"


class TailscaleUnavailable(RuntimeError):
    pass


class RefreshFailed(RuntimeError):
    pass


class DashboardBusy(RuntimeError):
    pass


def tailscale_ip() -> str:
    """This machine's tailnet IPv4 address; the dashboard never binds anywhere else."""
    try:
        result = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, check=True)
    except FileNotFoundError as error:
        raise TailscaleUnavailable("the `tailscale` CLI is not installed") from error
    except subprocess.CalledProcessError as error:
        raise TailscaleUnavailable(f"`tailscale ip -4` failed: {error.stderr.strip()}") from error
    lines = result.stdout.split()
    if not lines:
        raise TailscaleUnavailable("`tailscale ip -4` printed no address; is Tailscale up?")
    return lines[0]


def free_port(host: str, preferred: int = PREFERRED_PORT) -> int:
    """The preferred port if nothing listens on it at `host`, otherwise any free one."""
    for port in (preferred, 0):
        with socket.socket() as probe:
            try:
                probe.bind((host, port))
            except OSError:
                continue
            return probe.getsockname()[1]
    raise OSError(f"no free port on {host}")


def _newest_mtime(paths) -> float:
    return max((p.stat().st_mtime for p in paths if p.is_file()), default=0.0)


def _newest_source(web_dir: Path) -> float:
    sources = [f for d in SOURCE_DIRS for f in (web_dir / d).rglob("*")]
    sources += [web_dir / name for name in SOURCE_FILES]
    return _newest_mtime(sources)


def build_is_stale(web_dir: Path) -> bool:
    marker = web_dir / BUILD_MARKER
    return not marker.exists() or _newest_source(web_dir) > marker.stat().st_mtime


def snapshot_is_stale(data_dir: Path, web_dir: Path) -> bool:
    """True with no complete snapshot, or one written before the web code that reads it last changed."""
    files = [data_dir / name for name in paths.SNAPSHOT_FILES]
    if not all(f.exists() for f in files):
        return True
    return _newest_source(web_dir) > min(f.stat().st_mtime for f in files)


def install_is_stale(web_dir: Path) -> bool:
    marker = web_dir / INSTALL_MARKER
    return not marker.exists() or (web_dir / LOCKFILE).stat().st_mtime > marker.stat().st_mtime


def _pnpm(*args: str) -> None:
    subprocess.run(["pnpm", *args], cwd=WEB_DIR, check=True)


@contextmanager
def _serve_lock(rebuild: bool):
    with open(WEB_DIR / SERVE_LOCK, "a") as lock:
        try:
            fcntl.flock(lock, (fcntl.LOCK_EX if rebuild else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            if rebuild:
                raise DashboardBusy(
                    f"Another dashboard is running from {WEB_DIR}; stop it before this one rebuilds the web app."
                ) from error
            raise DashboardBusy("Another dashboard is building the web app; start this one after it is up.") from error
        yield lock


def stats_command(data_dir: Path) -> list[str]:
    return [sys.executable, "-m", DASHBOARD_MODULE, str(data_dir), STATS_COMMAND]


def stats_tick(data_dir: Path, command: list[str] | None = None) -> None:
    """Rewrite stats.json once; a failure goes to stats-error.json, which the Stats tab shows, and a success clears it."""
    error_file = data_dir / paths.STATS_ERROR_FILE
    try:
        result = subprocess.run(command or stats_command(data_dir), capture_output=True, text=True,
                                timeout=STATS_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        error = f"Stats timed out after {STATS_TIMEOUT_S} s"
    else:
        if result.returncode == 0:
            error_file.unlink(missing_ok=True)
            return
        lines = result.stderr.strip().splitlines()
        error = lines[-1] if lines else f"stats exited {result.returncode}"
    console.print(f"[red]Stats update failed:[/red] {error}")
    paths.write_json(error_file, {"at": paths.now_iso(), "error": error})


def _stats_ticker(data_dir: Path, stop: threading.Event) -> None:
    while True:
        stats_tick(data_dir)
        if stop.wait(STATS_INTERVAL_S):
            return


def serve(min_score: int) -> None:
    host = tailscale_ip()
    # Decided once: a source edit after the lock is taken must not start a build under a shared lock.
    install = install_is_stale(WEB_DIR)
    build = build_is_stale(WEB_DIR)
    with _serve_lock(rebuild=install or build) as lock:
        _serve(host, min_score, lock, install, build)


def _serve(host: str, min_score: int, lock, install: bool, build: bool) -> None:
    data_dir = paths.default_dir()
    # A snapshot the current web code can read is served at once; the app refreshes it after it starts.
    refresh_first = snapshot_is_stale(data_dir, WEB_DIR)
    export = None
    if refresh_first:
        console.print("[dim]Refreshing dashboard data...[/dim]")
        export = subprocess.Popen([sys.executable, "-m", DASHBOARD_MODULE, str(data_dir), REFRESH_COMMAND])
    try:
        if install:
            _pnpm("install", "--frozen-lockfile")
        if build:
            console.print("[dim]Building the web app...[/dim]")
            # Stamped with the build's start, read off the filesystem clock, so a source edited mid-build stays stale.
            os.utime(lock.fileno())
            started = os.stat(lock.fileno()).st_mtime_ns
            _pnpm("build")
            (WEB_DIR / BUILD_MARKER).touch()
            os.utime(WEB_DIR / BUILD_MARKER, ns=(started, started))
        if export and export.wait():
            raise RefreshFailed("The dashboard data could not be refreshed; the error is above.")
    except BaseException:
        if export:
            export.terminate()
            try:
                export.wait(timeout=SHUTDOWN_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                export.kill()
                export.wait()
        raise
    fcntl.flock(lock, fcntl.LOCK_SH)

    port = free_port(host)
    env = {
        **os.environ,
        "APPLYPILOT_WEB_DATA": str(data_dir),
        "APPLYPILOT_PYTHON": sys.executable,
        "APPLYPILOT_MIN_SCORE": str(min_score),
        REFRESH_ON_START_ENV: "0" if refresh_first else "1",
    }
    console.print(f"[green]Dashboard at http://{host}:{port}[/green]  [dim](Ctrl+C to stop)[/dim]")
    # Next inherits the lock so it guards the build for as long as the server lives, even past this process.
    server = subprocess.Popen(
        [str(WEB_DIR / NEXT_BIN), "start", "-H", host, "-p", str(port)], cwd=WEB_DIR, env=env, pass_fds=(lock.fileno(),)
    )
    stop_stats = threading.Event()
    threading.Thread(target=_stats_ticker, args=(data_dir, stop_stats), daemon=True).start()
    try:
        server.wait()
    except KeyboardInterrupt:
        # A terminal Ctrl+C already reached Next; forwarding covers a SIGINT sent to this process alone.
        server.send_signal(signal.SIGINT)
        try:
            server.wait(timeout=SHUTDOWN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    finally:
        stop_stats.set()
