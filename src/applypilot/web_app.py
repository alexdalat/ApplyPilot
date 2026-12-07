"""Serve the Next.js dashboard (`web/`) in the foreground, bound to this machine's Tailscale IP only."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

from rich.console import Console

from applypilot import web_export

console = Console()

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
PREFERRED_PORT = 3110
BUILD_ID = Path(".next") / "BUILD_ID"
SOURCE_DIRS = ("app", "components", "lib")
SOURCE_FILES = ("instrumentation.ts", "next.config.ts", "package.json", "pnpm-lock.yaml", "tsconfig.json")
INSTALL_MARKER = Path("node_modules") / ".modules.yaml"
LOCKFILE = "pnpm-lock.yaml"
NEXT_BIN = Path("node_modules") / ".bin" / "next"
SHUTDOWN_TIMEOUT_S = 10
SNAPSHOT_FILES = (web_export.PIPELINE_FILE, web_export.SKILL_INDEX_FILE)
# Read by web/instrumentation.ts.
REFRESH_ON_START_ENV = "APPLYPILOT_REFRESH_ON_START"


class TailscaleUnavailable(RuntimeError):
    pass


class RefreshFailed(RuntimeError):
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
    build_id = web_dir / BUILD_ID
    return not build_id.exists() or _newest_source(web_dir) > build_id.stat().st_mtime


def snapshot_is_stale(data_dir: Path, web_dir: Path) -> bool:
    """True with no complete snapshot, or one written before the web code that reads it last changed."""
    files = [data_dir / name for name in SNAPSHOT_FILES]
    if not all(f.exists() for f in files):
        return True
    return _newest_source(web_dir) > min(f.stat().st_mtime for f in files)


def install_is_stale(web_dir: Path) -> bool:
    marker = web_dir / INSTALL_MARKER
    return not marker.exists() or (web_dir / LOCKFILE).stat().st_mtime > marker.stat().st_mtime


def _pnpm(*args: str) -> None:
    subprocess.run(["pnpm", *args], cwd=WEB_DIR, check=True)


def serve(min_score: int) -> None:
    host = tailscale_ip()
    data_dir = web_export.default_dir()
    # A snapshot the current web code can read is served at once; the app refreshes it after it starts.
    refresh_first = snapshot_is_stale(data_dir, WEB_DIR)
    export = None
    if refresh_first:
        console.print("[dim]Refreshing dashboard data...[/dim]")
        export = subprocess.Popen([sys.executable, "-m", web_export.__name__, str(data_dir)])
    try:
        if install_is_stale(WEB_DIR):
            _pnpm("install", "--frozen-lockfile")
        if build_is_stale(WEB_DIR):
            console.print("[dim]Building the web app...[/dim]")
            _pnpm("build")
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

    port = free_port(host)
    env = {
        **os.environ,
        "APPLYPILOT_WEB_DATA": str(data_dir),
        "APPLYPILOT_PYTHON": sys.executable,
        "APPLYPILOT_MIN_SCORE": str(min_score),
        REFRESH_ON_START_ENV: "0" if refresh_first else "1",
    }
    console.print(f"[green]Dashboard at http://{host}:{port}[/green]  [dim](Ctrl+C to stop)[/dim]")
    server = subprocess.Popen([str(WEB_DIR / NEXT_BIN), "start", "-H", host, "-p", str(port)], cwd=WEB_DIR, env=env)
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
