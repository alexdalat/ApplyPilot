"""Health of the Google logins the daily runs use, written under web_data for the dashboard header."""

from __future__ import annotations

from pathlib import Path

from applypilot.dashboard.paths import JSON_SUFFIX, LOGINS_DIR, default_dir, now_iso, write_json

# The sheet sync (~/.local/bin/applypilot-sheet-sync) writes logins/sheets.json in this same shape itself.
SERVICES = ("gmail", "sheets")
OK = "ok"
EXPIRED = "expired"


def record_login(service: str, ok: bool, data_dir: Path | None = None) -> None:
    if service not in SERVICES:
        raise ValueError(f"unknown login {service!r}; expected one of {SERVICES}")
    directory = (data_dir or default_dir()) / LOGINS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / f"{service}{JSON_SUFFIX}", {"status": OK if ok else EXPIRED, "at": now_iso()})
