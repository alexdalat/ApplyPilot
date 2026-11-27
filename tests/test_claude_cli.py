import json

import pytest

from applypilot.claude_cli import ClaudeCliError, build_command, parse_output, render_prompt


def test_single_user_turn_passes_through_with_system_prompt():
    system, prompt = render_prompt([
        {"role": "system", "content": "Return JSON."},
        {"role": "user", "content": "Tailor this."},
    ])
    assert system == "Return JSON."
    assert prompt == "Tailor this."


def test_retry_conversation_is_rendered_as_transcript_ending_on_assistant():
    _, prompt = render_prompt([
        {"role": "system", "content": "S"},
        {"role": "user", "content": "first ask"},
        {"role": "assistant", "content": "{bad}"},
        {"role": "user", "content": "fix the ids"},
    ])
    assert prompt == "[USER]\nfirst ask\n\n[ASSISTANT]\n{bad}\n\n[USER]\nfix the ids\n\n[ASSISTANT]\n"


def test_command_disables_tools_mcp_and_user_settings():
    cmd = build_command("sonnet", "S")
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == "S"


def test_parse_output_returns_result_text():
    assert parse_output(json.dumps({"is_error": False, "result": '{"ok": true}'})) == '{"ok": true}'


def test_parse_output_raises_on_cli_error():
    with pytest.raises(ClaudeCliError, match="usage limit"):
        parse_output(json.dumps({"is_error": True, "result": "usage limit reached"}))
