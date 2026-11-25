"""Skill-match view data: per tailored job, the JD and resume split into skill-highlighted runs, plus gap rankings."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console

from applypilot import config
from applypilot.database import get_connection
from applypilot.scoring.master_resume import load_master
from applypilot.scoring.tailor import display_company
from applypilot.skill_match import (
    ABSENT,
    BULLET_PREFIX,
    DROPPED,
    JOB_SUFFIX,
    SKILLS_SUFFIX,
    JobMatch,
    jd_body,
    load_or_extract_skills,
    match_job,
    segments,
    sibling,
)

console = Console()

PALETTE_SIZE = 8
HEADING_MAX_CHARS = 48
TOP_GAPS = 15
EXTRACT_WORKERS = 4
GAP_CLASS = {DROPPED: "gd", ABSENT: "ga"}

_SECTION_RE = re.compile(r"^[A-Z][A-Z &/]+$")
_ROW_SEPARATOR = " | "
_ENTRY_DASH = " — "


@dataclass
class JobView:
    job: dict
    tailored_txt: Path
    jd_text: str
    match: JobMatch

    @property
    def company(self) -> str:
        return display_company(self.job) or self.job["site"]


def tailored_jobs() -> list[dict]:
    rows = get_connection().execute("""
        SELECT url, title, company, site, strategy, application_url, fit_score, state, tailored_resume_path
        FROM jobs
        WHERE tailored_resume_path LIKE '%.txt'
        ORDER BY fit_score DESC NULLS LAST, title
    """).fetchall()
    return [dict(row) for row in rows]


def skill_classes(match: JobMatch) -> dict[int, str]:
    """Highlighter colour per matched skill, numbered in JD order so neighbours differ; gap style otherwise."""
    classes: dict[int, str] = {}
    color = 0
    for index, result in enumerate(match.results):
        if result.status in GAP_CLASS:
            classes[index] = GAP_CLASS[result.status]
        else:
            classes[index] = f"c{color % PALETTE_SIZE}"
            color += 1
    return classes


@dataclass(frozen=True)
class Run:
    text: str
    skills: tuple[int, ...] = ()
    cls: str | None = None


@dataclass(frozen=True)
class Block:
    kind: str
    runs: tuple[Run, ...]
    right: str = ""
    implied: tuple[int, ...] = ()


def highlight_runs(text: str, patterns: list[re.Pattern], classes: dict[int, str]) -> tuple[Run, ...]:
    out = []
    for run, tags in segments(text, patterns):
        if not tags:
            out.append(Run(run))
            continue
        # A run covered by several skills takes a matched skill's colour over a gap style.
        lead = min(tags, key=lambda i: (classes[i] in GAP_CLASS.values(), i))
        out.append(Run(run, tuple(sorted(tags)), classes[lead]))
    return tuple(out)


def jd_blocks(jd_text: str, match: JobMatch, classes: dict[int, str]) -> list[Block]:
    patterns = match.jd_patterns
    blocks = []
    for line in (raw.strip() for raw in jd_text.splitlines()):
        if not line:
            continue
        if line.startswith(BULLET_PREFIX):
            blocks.append(Block("li", highlight_runs(line[len(BULLET_PREFIX):], patterns, classes)))
        elif len(line) <= HEADING_MAX_CHARS and not line.endswith((".", ",", ";", "!", "?")):
            blocks.append(Block("h", highlight_runs(line.rstrip(":"), patterns, classes)))
        else:
            blocks.append(Block("p", highlight_runs(line, patterns, classes)))
    return blocks


def resume_blocks(match: JobMatch, classes: dict[int, str]) -> list[Block]:
    patterns = match.resume_patterns
    blocks = []
    for index, line in enumerate(match.resume_lines):
        if index == 0:
            blocks.append(Block("name", (Run(line),)))
        elif line.startswith(BULLET_PREFIX):
            implied = tuple(sorted(match.implied.get(index, ())))
            blocks.append(Block("li", highlight_runs(line[len(BULLET_PREFIX):], patterns, classes), implied=implied))
        elif _SECTION_RE.match(line):
            blocks.append(Block("h", (Run(line),)))
        elif _ROW_SEPARATOR in line or _ENTRY_DASH in line:
            left, _, right = line.rpartition(_ROW_SEPARATOR) if _ROW_SEPARATOR in line else (line, "", "")
            blocks.append(Block("row", highlight_runs(left, patterns, classes), right=right))
        else:
            blocks.append(Block("p", highlight_runs(line, patterns, classes)))
    return blocks


def gap_ranking(views: list[JobView]) -> list[tuple[str, Counter]]:
    """Most frequent gap skills across jobs: (display name, count per gap status)."""
    counts: dict[str, Counter] = defaultdict(Counter)
    names: dict[str, Counter] = defaultdict(Counter)
    for view in views:
        for result in view.match.results:
            if result.status in GAP_CLASS:
                key = result.skill.name.casefold()
                counts[key][result.status] += 1
                names[key][result.skill.name] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))[:TOP_GAPS]
    return [(names[key].most_common(1)[0][0], by_status) for key, by_status in ranked]


def build_views(jobs: list[dict], client=None) -> list[JobView]:
    """Match every tailored job, extracting JD skills with one fast-tier LLM call per uncached job."""
    master = load_master(config.MASTER_RESUME_PATH)
    paths = [Path(job["tailored_resume_path"]) for job in jobs]
    missing = [p for p in paths if not sibling(p, SKILLS_SUFFIX).exists()]
    if missing and client is None:
        from applypilot.llm import get_client

        client = get_client(quality=False)
    if missing:
        console.print(f"[dim]Extracting JD skills for {len(missing)} tailored jobs...[/dim]")
    with ThreadPoolExecutor(max_workers=EXTRACT_WORKERS) as pool:
        skill_lists = list(pool.map(lambda p: load_or_extract_skills(p, lambda: client), paths))
    views = []
    for job, path, skills in zip(jobs, paths, skill_lists):
        jd_text = jd_body(sibling(path, JOB_SUFFIX).read_text(encoding="utf-8"))
        match = match_job(skills, path.read_text(encoding="utf-8"), master)
        views.append(JobView(job=job, tailored_txt=path, jd_text=jd_text, match=match))
    return views
