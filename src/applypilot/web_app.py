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
SOURCE_FILES = ("next.config.ts", "package.json", "pnpm-lock.yaml", "tsconfig.json")
INSTALL_MARKER = Path("node_modules") / ".modules.yaml"
LOCKFILE = "pnpm-lock.yaml"
NEXT_BIN = Path("node_modules") / ".bin" / "next"
SHUTDOWN_TIMEOUT_S = 10


class TailscaleUnavailable(RuntimeError):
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


def build_is_stale(web_dir: Path) -> bool:
    build_id = web_dir / BUILD_ID
    if not build_id.exists():
        return True
    sources = [f for d in SOURCE_DIRS for f in (web_dir / d).rglob("*")]
    sources += [web_dir / name for name in SOURCE_FILES]
    return _newest_mtime(sources) > build_id.stat().st_mtime


def install_is_stale(web_dir: Path) -> bool:
    marker = web_dir / INSTALL_MARKER
    return not marker.exists() or (web_dir / LOCKFILE).stat().st_mtime > marker.stat().st_mtime


def _pnpm(*args: str) -> None:
    subprocess.run(["pnpm", *args], cwd=WEB_DIR, check=True)


def serve(min_score: int) -> None:
    host = tailscale_ip()
    data_dir = web_export.default_dir()
    console.print("[dim]Refreshing dashboard data...[/dim]")
    web_export.refresh(data_dir)

    if install_is_stale(WEB_DIR):
        _pnpm("install", "--frozen-lockfile")
    if build_is_stale(WEB_DIR):
        console.print("[dim]Building the web app...[/dim]")
        _pnpm("build")

    port = free_port(host)
    env = {
        **os.environ,
        "APPLYPILOT_WEB_DATA": str(data_dir),
        "APPLYPILOT_PYTHON": sys.executable,
        "APPLYPILOT_MIN_SCORE": str(min_score),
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
