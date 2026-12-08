"""Entry point of a dashboard run under test: the real `python -m applypilot.dashboard`, with the paid services faked.

The Claude CLI that tailors is replaced by a FakeLLM at the ClaudeCliClient boundary, so the real master-resume
tailoring and LaTeX compile run. Environment knobs:
  RUN_CHILD_FIT        "approve" (default) or "fail"
  RUN_CHILD_GATE       a path; each tailoring call waits until it exists
  RUN_CHILD_STARTED    a directory; each tailoring call first writes a file named after this process there
  RUN_CHILD_SLOTS      MAX_TAILOR_RUNS for this process
"""

import json
import os
import re
import sys
import time
from pathlib import Path

GATE_POLL_S = 0.05


def _all_absent(prompt: str) -> str:
    """A valid judge reply for any resume: every skill absent."""
    skills = prompt.split("SKILLS (id.", 1)[1].split("\n\n", 1)[0]
    ids = [int(m) for m in re.findall(r"^(\d+)\. ", skills, re.M)]
    return json.dumps({"verdicts": [{"id": i, "status": "absent", "evidence": [], "sources": [], "note": "test"}
                                    for i in ids]})


def _identity_labels(prompt: str) -> str:
    names = json.loads(prompt.split("NAMES:\n", 1)[1].strip().splitlines()[0])
    return json.dumps({"labels": {name: name for name in names}})


def main() -> int:
    from applypilot import config, llm
    from applypilot.dashboard import __main__ as dashboard_cli
    from applypilot.dashboard import runs
    from applypilot.scoring import tailor
    from test_pasted_job import _approving_llm, _failing_fit_llm
    from test_web_export import LLM_REPLY

    config.load_env = lambda: None
    if os.environ.get("RUN_CHILD_SLOTS"):
        runs.MAX_TAILOR_RUNS = int(os.environ["RUN_CHILD_SLOTS"])

    class Fast:
        """The fast-tier client the dashboard refresh uses for skill extraction, judging and gap labels."""

        def ask(self, prompt: str, **_) -> str:
            if prompt.startswith("Decide which"):
                return _all_absent(prompt)
            if prompt.startswith("Group skill"):
                return _identity_labels(prompt)
            return LLM_REPLY

    llm.get_client = lambda quality=False: Fast()
    inner = _failing_fit_llm() if os.environ.get("RUN_CHILD_FIT") == "fail" else _approving_llm()

    class GatedCli:
        def chat(self, messages, temperature=0.0, max_tokens=4096):
            if started := os.environ.get("RUN_CHILD_STARTED"):
                (Path(started) / str(os.getpid())).touch()
            if gate := os.environ.get("RUN_CHILD_GATE"):
                while not Path(gate).exists():
                    time.sleep(GATE_POLL_S)
            return inner.chat(messages, temperature=temperature, max_tokens=max_tokens)

    tailor.ClaudeCliClient = GatedCli
    return dashboard_cli.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
