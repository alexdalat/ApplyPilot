"""ApplyPilot never sends, drafts, replies to or forwards mail from the owner's account.

The claude CLI and the Gmail MCP server are the external boundaries. The claude
launch is captured; the Gmail server is replaced by a fake with the real
server's tool names (tests/fixtures/gmail_mcp/fake_server.py), reached through
a fake `npx` on PATH, so the MCP servers the launcher configures run for real.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError

import test_apply_loop_faults
from test_apply_loop_faults import _FakeClaude, _run_worker, _text

apply_env = test_apply_loop_faults.apply_env

FAKE_SERVER = Path(__file__).parent / "fixtures" / "gmail_mcp" / "fake_server.py"
sys.path.insert(0, str(FAKE_SERVER.parent))
from fake_server import FAKE_GMAIL_CALLS_ENV, SERVER_TOOLS  # noqa: E402

GMAIL_READ_TOOLS = {"search_emails", "read_email"}
NON_READ_TOOLS = sorted(set(SERVER_TOOLS) - GMAIL_READ_TOOLS)
SESSION_TIMEOUT_S = 60


@pytest.fixture
def fake_npx(tmp_path):
    """A PATH whose `npx` starts the fake Gmail server, and the file its calls land in."""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    npx = bin_dir / "npx"
    npx.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_SERVER}"\n', encoding="utf-8")
    npx.chmod(0o755)
    calls = tmp_path / "gmail_calls.txt"
    calls.touch()
    return {"path": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "calls": calls}


def _configured_servers(cmd: list[str]) -> dict:
    config_path = Path(cmd[cmd.index("--mcp-config") + 1])
    return json.loads(config_path.read_text(encoding="utf-8"))["mcpServers"]


async def _session_with(server: dict, fake_npx: dict, action):
    params = StdioServerParameters(
        command=server["command"],
        args=server.get("args", []),
        env={
            **server.get("env", {}),
            "PATH": fake_npx["path"],
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            FAKE_GMAIL_CALLS_ENV: str(fake_npx["calls"]),
        },
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        return await action(session)


def _run_session(server: dict, fake_npx: dict, action):
    return asyncio.run(asyncio.wait_for(_session_with(server, fake_npx, action), SESSION_TIMEOUT_S))


def _listed_tools(server: dict, fake_npx: dict) -> set[str]:
    async def list_names(session):
        return {tool.name for tool in (await session.list_tools()).tools}
    return _run_session(server, fake_npx, list_names)


def _call_succeeds(server: dict, fake_npx: dict, tool: str) -> bool:
    """Whether the server ran the tool; a protocol error and an error result both count as refused."""
    async def call(session):
        try:
            return not (await session.call_tool(tool, {})).is_error
        except MCPError:
            return False
    return _run_session(server, fake_npx, call)


def _gmail_servers(servers: dict) -> dict:
    return {name: server for name, server in servers.items()
            if "playwright" not in " ".join([server["command"], *server.get("args", [])])}


@pytest.fixture
def apply_command(apply_env, monkeypatch):
    """The argv of the `claude` process the worker loop starts for one job."""
    from applypilot.apply import launcher

    launched: list[list[str]] = []

    def popen(cmd, *_a, **_kw):
        launched.append(cmd)
        return _FakeClaude([_text("Submitted.\nRESULT:APPLIED")])

    url = apply_env["make_job"]()["url"]
    with monkeypatch.context() as patched:
        patched.setattr(launcher.subprocess, "Popen", popen)
        _run_worker(target_url=url)
    return launched[0]


@pytest.fixture
def takeover_command(apply_env, monkeypatch):
    """The argv of the `claude` process a popup takeover task starts."""
    from applypilot.apply import launcher

    launched: list[list[str]] = []

    class _Proc:
        stdin = type("Stdin", (), {"write": lambda self, data: None, "close": lambda self: None})()

    def popen(cmd, *_a, **_kw):
        launched.append(cmd)
        return _Proc()

    with monkeypatch.context() as patched:
        patched.setattr(launcher.subprocess, "Popen", popen)
        launcher._run_mini_task(0, 9222, "Fill in the phone field.")
    return launched[0]


@pytest.fixture(params=["apply", "takeover"])
def agent_command(request):
    return request.getfixturevalue(f"{request.param}_command")


def test_agent_loads_no_mcp_server_outside_its_config(agent_command):
    assert "--strict-mcp-config" in agent_command


def test_agent_gmail_server_lists_only_read_tools(agent_command, fake_npx):
    gmail = _gmail_servers(_configured_servers(agent_command))
    assert gmail, "the agent reads verification codes through a Gmail server"
    for server in gmail.values():
        assert _listed_tools(server, fake_npx) == GMAIL_READ_TOOLS


@pytest.mark.parametrize("tool", NON_READ_TOOLS)
def test_agent_gmail_server_never_forwards_a_non_read_tool(apply_command, fake_npx, tool):
    for server in _gmail_servers(_configured_servers(apply_command)).values():
        assert not _call_succeeds(server, fake_npx, tool)
    assert fake_npx["calls"].read_text(encoding="utf-8") == ""


def test_agent_gmail_server_forwards_a_search(apply_command, fake_npx):
    for server in _gmail_servers(_configured_servers(apply_command)).values():
        assert _call_succeeds(server, fake_npx, "search_emails")
    assert fake_npx["calls"].read_text(encoding="utf-8").split() == ["search_emails"]


@pytest.fixture
def apply_prompt(apply_env):
    from applypilot.apply import prompt as prompt_mod

    job = apply_env["make_job"]()
    return prompt_mod.build_prompt(job=job, tailored_resume="Test User\nSoftware Engineer",
                                   worker_id=0, doc_format="pdf")


def test_prompt_names_no_gmail_tool_but_search_and_read(apply_prompt):
    named = {tool for tool in NON_READ_TOOLS if tool in apply_prompt}
    assert named == set()


def test_prompt_routes_email_only_postings_to_the_email_only_result(apply_prompt):
    from applypilot.apply.result_handlers import EMAIL_ONLY_FAILURE

    assert f"RESULT:FAILED:{EMAIL_ONLY_FAILURE}" in apply_prompt


def test_email_only_posting_is_parked_for_a_manual_application(apply_env, monkeypatch):
    from applypilot.apply import launcher
    from applypilot.apply.result_handlers import EMAIL_ONLY_FAILURE

    url = apply_env["make_job"]()["url"]
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **kw: _FakeClaude(
        [_text(f"The posting says to email a resume.\nRESULT:FAILED:{EMAIL_ONLY_FAILURE}")]))

    _run_worker(target_url=url)

    row = apply_env["row"](url)
    assert (row["apply_status"], row["state"], row["agent_id"]) == ("manual", "manual_only", None)


def test_email_only_posting_is_not_taken_again(apply_env, monkeypatch):
    from applypilot.apply import launcher
    from applypilot.apply.result_handlers import EMAIL_ONLY_FAILURE

    url = apply_env["make_job"]()["url"]
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **kw: _FakeClaude(
        [_text(f"RESULT:FAILED:{EMAIL_ONLY_FAILURE}")]))
    _run_worker(target_url=url)

    assert launcher.acquire_job(min_score=0, max_age_days=0, worker_id=0) is None
