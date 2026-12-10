"""The dashboard server's stats ticker: a failed stats run is reported on the page and the next success clears it."""

import json
import sys

from applypilot.dashboard import paths, serve

FAILING = [sys.executable, "-c", "import sys; sys.stderr.write('Traceback...\\nOSError: bus gone\\n'); sys.exit(1)"]
PASSING = [sys.executable, "-c", "pass"]
SLOW = [sys.executable, "-c", "import time; time.sleep(5)"]


def _error(data_dir):
    return json.loads((data_dir / paths.STATS_ERROR_FILE).read_text())


def test_a_failed_stats_run_writes_its_last_stderr_line(tmp_path):
    serve.stats_tick(tmp_path, FAILING)

    assert _error(tmp_path)["error"] == "OSError: bus gone"


def test_a_successful_stats_run_clears_the_previous_error(tmp_path):
    serve.stats_tick(tmp_path, FAILING)

    serve.stats_tick(tmp_path, PASSING)

    assert not (tmp_path / paths.STATS_ERROR_FILE).exists()


def test_a_stats_run_past_its_timeout_writes_the_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(serve, "STATS_TIMEOUT_S", 0.2)

    serve.stats_tick(tmp_path, SLOW)

    assert _error(tmp_path)["error"] == "Stats timed out after 0.2 s"
