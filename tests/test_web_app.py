"""Launcher for the web dashboard: Tailscale binding, port choice, and when to install or rebuild."""

import os
import socket
import stat

import pytest

from applypilot import web_app

LOOPBACK = "127.0.0.1"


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
    _touch(tmp_path / ".next" / "BUILD_ID", 100)
    _touch(tmp_path / "lib" / "nested" / "data.ts", 200)
    assert web_app.build_is_stale(tmp_path)


def test_build_is_fresh_when_newer_than_every_source(tmp_path):
    _touch(tmp_path / "app" / "page.tsx", 100)
    _touch(tmp_path / "package.json", 100)
    _touch(tmp_path / ".next" / "BUILD_ID", 200)
    assert not web_app.build_is_stale(tmp_path)


def test_install_is_stale_when_lockfile_changed(tmp_path):
    _touch(tmp_path / "node_modules" / ".modules.yaml", 100)
    _touch(tmp_path / "pnpm-lock.yaml", 200)
    assert web_app.install_is_stale(tmp_path)


def test_install_is_fresh_after_installing_the_lockfile(tmp_path):
    _touch(tmp_path / "pnpm-lock.yaml", 100)
    _touch(tmp_path / "node_modules" / ".modules.yaml", 200)
    assert not web_app.install_is_stale(tmp_path)
