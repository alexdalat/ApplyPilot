"""LLM client that runs prompts through the Claude Code CLI, billed to the user's Max plan."""

import json
import os
import subprocess

DEFAULT_MODEL = "sonnet"
_TIMEOUT_SECONDS = 600
# Env vars that would make the subprocess bill the API key or act as a nested
# Claude Code session instead of a plain Max-plan print run.
_STRIPPED_ENV = ("ANTHROPIC_API_KEY", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")


class ClaudeCliError(RuntimeError):
    pass


def render_prompt(messages: list[dict]) -> tuple[str, str]:
    """Split chat messages into (system prompt, user prompt) for a single print call."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    if len(turns) == 1:
        return system, turns[0]["content"]
    transcript = "\n\n".join(f"[{m['role'].upper()}]\n{m['content']}" for m in turns)
    return system, f"{transcript}\n\n[ASSISTANT]\n"


def build_command(model: str, system: str) -> list[str]:
    # --setting-sources "" keeps the user's hooks and CLAUDE.md out of the prompt,
    # and an explicit --system-prompt replaces Claude Code's agent prompt.
    return [
        "claude", "-p",
        "--model", model,
        "--system-prompt", system,
        "--tools", "",
        "--strict-mcp-config",
        "--setting-sources", "",
        "--no-session-persistence",
        "--output-format", "json",
    ]


def parse_output(stdout: str) -> str:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ClaudeCliError(f"claude CLI output is not JSON: {stdout[:200]!r}") from error
    if payload.get("is_error"):
        raise ClaudeCliError(f"claude CLI returned an error: {payload.get('result')}")
    return payload["result"]


class ClaudeCliClient:
    """Drop-in for LLMClient.chat; temperature and max_tokens have no CLI equivalent and are ignored."""

    def __init__(self, model: str = DEFAULT_MODEL):
        self.model = model

    def chat(self, messages: list[dict], temperature: float = 0.0, max_tokens: int = 4096) -> str:
        system, prompt = render_prompt(messages)
        env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}
        try:
            proc = subprocess.run(
                build_command(self.model, system),
                input=prompt, capture_output=True, text=True, env=env, timeout=_TIMEOUT_SECONDS,
            )
        except FileNotFoundError as error:
            raise ClaudeCliError("claude CLI not found on PATH") from error
        if proc.returncode != 0:
            raise ClaudeCliError(f"claude CLI exited {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}")
        return parse_output(proc.stdout)

    def ask(self, prompt: str, **kwargs) -> str:
        return self.chat([{"role": "user", "content": prompt}], **kwargs)
