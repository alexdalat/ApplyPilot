"""`python -m applypilot.dashboard DATA_DIR <command>`: what the web app runs on the host."""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

from applypilot.dashboard import runs

BAD_ARGS_EXIT = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m applypilot.dashboard")
    parser.add_argument("data_dir", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("refresh", help="rewrite the whole snapshot")
    commands.add_parser("stats", help="rewrite stats.json: the pipeline timers and application analytics")
    for name, help_text in (("preview", "write the master-resume skill page of one job"),
                            ("detail", "print one job's detail as a JSON line")):
        commands.add_parser(name, help=help_text).add_argument("--url", required=True)
    run = commands.add_parser("run", help="do one dashboard action, reporting in runs/RUN_ID.json")
    run.add_argument("run_id")
    run.add_argument("kind", choices=runs.KINDS)
    run.add_argument("--url")
    return parser


def _bad_args(message: str) -> None:
    print(f"python -m applypilot.dashboard: {message}", file=sys.stderr)
    sys.exit(BAD_ARGS_EXIT)


def _redirect_output(log: Path) -> None:
    """Send this process's stdout and stderr, and any child's, to the run's log; the web app reads neither."""
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    for target in (1, 2):
        os.dup2(fd, target)
    os.close(fd)


def _run(args) -> int:
    if not runs.RUN_ID.match(args.run_id):
        _bad_args(f"bad run id {args.run_id!r}")
    if (args.kind in runs.URL_KINDS) != bool(args.url):
        _bad_args(f"{args.kind} {'needs' if args.kind in runs.URL_KINDS else 'takes no'} --url")
    if runs.record_path(args.data_dir, args.run_id).exists():
        _bad_args(f"run {args.run_id} already exists")
    stdin_text = sys.stdin.read() if args.kind == runs.TAILOR else None
    run = runs.Run(args.data_dir, args.run_id, args.kind)
    runs.catch_stop_signals()
    try:
        run.create()
        _redirect_output(runs.log_path(args.data_dir, args.run_id))
        runs.prune(args.data_dir)
        from applypilot import config

        config.load_env()
        from applypilot.dashboard.run_kinds import run_body

        run_body(run, args.data_dir, args.url, stdin_text)
    except runs.Interrupted:
        runs.ignore_stop_signals()
        run.finish(runs.INTERRUPTED, runs.INTERRUPTED_ERROR)
        return 1
    except Exception as e:
        runs.ignore_stop_signals()
        failed = isinstance(e, runs.RunFailed)
        if not failed:
            traceback.print_exc()
        run.finish(runs.FAILED, str(e) if failed else runs.one_line(e))
        return 1
    runs.ignore_stop_signals()
    run.finish(runs.SUCCEEDED)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run":
        return _run(args)
    from applypilot import config

    config.load_env()
    if args.command == "refresh":
        from applypilot.dashboard.snapshot import refresh

        refresh(args.data_dir)
    elif args.command == "stats":
        from applypilot.dashboard.stats import write_stats

        write_stats(args.data_dir)
    elif args.command == "preview":
        from applypilot.dashboard.skill_pages import write_skill_preview

        write_skill_preview(args.data_dir, args.url)
    elif args.command == "detail":
        from applypilot.dashboard.detail import job_detail

        print(json.dumps(job_detail(args.url), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
