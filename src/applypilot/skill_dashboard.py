"""Skill-match dashboard: JD skills highlighted against the tailored resume, with connectors and gaps."""

from __future__ import annotations

import re
import webbrowser
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html import escape
from pathlib import Path

from rich.console import Console

from applypilot import config
from applypilot.database import get_connection
from applypilot.scoring.master_resume import load_master
from applypilot.scoring.tailor import display_company
from applypilot.skill_match import (
    ABSENT, BULLET_PREFIX, DROPPED, IMPLIED, JOB_SUFFIX, MATCHED, SKILLS_SUFFIX,
    JobMatch, jd_body, load_or_extract_skills, match_job, segments, sibling,
)

console = Console()

OUTPUT_DIR_NAME = "skill_match"
INDEX_NAME = "index.html"
PIPELINE_DASHBOARD_LINK = "../dashboard.html"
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
    def page(self) -> str:
        return self.tailored_txt.stem + ".html"

    @property
    def company(self) -> str:
        return display_company(self.job) or self.job["site"]


def _tailored_jobs() -> list[dict]:
    rows = get_connection().execute("""
        SELECT url, title, company, site, strategy, application_url, fit_score, state, tailored_resume_path
        FROM jobs
        WHERE tailored_resume_path LIKE '%.txt'
        ORDER BY fit_score DESC NULLS LAST, title
    """).fetchall()
    return [dict(row) for row in rows]


def _skill_classes(match: JobMatch) -> dict[int, str]:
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


def _skill_ids(indexes) -> str:
    return " ".join(f"s{i}" for i in sorted(indexes))


def _highlight(text: str, patterns: list[re.Pattern], classes: dict[int, str]) -> str:
    out = []
    for run, tags in segments(text, patterns):
        if not tags:
            out.append(escape(run))
            continue
        # A run covered by several skills takes a matched skill's colour over a gap style.
        lead = min(tags, key=lambda i: (classes[i] in GAP_CLASS.values(), i))
        out.append(f'<mark class="hl {classes[lead]}" data-s="{_skill_ids(tags)}">{escape(run)}</mark>')
    return "".join(out)


def _blocks(items: list[tuple[str, str]]) -> str:
    """Join (kind, html) items, wrapping consecutive bullets in one list."""
    out, in_list = [], False
    for kind, html in items:
        if kind == "li" and not in_list:
            out.append("<ul>")
        elif kind != "li" and in_list:
            out.append("</ul>")
        in_list = kind == "li"
        out.append(html)
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _render_jd(view: JobView, classes: dict[int, str]) -> str:
    patterns = view.match.jd_patterns
    items = []
    for line in (raw.strip() for raw in view.jd_text.splitlines()):
        if not line:
            continue
        if line.startswith(BULLET_PREFIX):
            items.append(("li", f"<li>{_highlight(line[len(BULLET_PREFIX):], patterns, classes)}</li>"))
        elif len(line) <= HEADING_MAX_CHARS and not line.endswith((".", ",", ";", "!", "?")):
            items.append(("h", f"<h4>{_highlight(line.rstrip(':'), patterns, classes)}</h4>"))
        else:
            items.append(("p", f"<p>{_highlight(line, patterns, classes)}</p>"))
    return _blocks(items)


def _render_resume(view: JobView, classes: dict[int, str]) -> str:
    match = view.match
    patterns = match.resume_patterns
    items = []
    for index, line in enumerate(match.resume_lines):
        if index == 0:
            items.append(("name", f'<h3 class="cv-name">{escape(line)}</h3>'))
        elif line.startswith(BULLET_PREFIX):
            body = _highlight(line[len(BULLET_PREFIX):], patterns, classes)
            implied = match.implied.get(index)
            if implied:
                dots = "".join(f'<i class="{classes[i]}"></i>' for i in sorted(implied))
                items.append(("li", f'<li class="implied" data-s="{_skill_ids(implied)}"><span class="dots">{dots}</span>{body}</li>'))
            else:
                items.append(("li", f"<li>{body}</li>"))
        elif _SECTION_RE.match(line):
            items.append(("h", f"<h4>{escape(line)}</h4>"))
        elif _ROW_SEPARATOR in line or _ENTRY_DASH in line:
            left, _, right = line.rpartition(_ROW_SEPARATOR) if _ROW_SEPARATOR in line else (line, "", "")
            items.append(("row", f'<div class="row"><span>{_highlight(left, patterns, classes)}</span><span class="r">{escape(right)}</span></div>'))
        else:
            items.append(("p", f"<p>{_highlight(line, patterns, classes)}</p>"))
    return _blocks(items)


def _importance_tag(importance: str) -> str:
    return f'<span class="imp {importance}">{importance}</span>'


def _legend(match: JobMatch, classes: dict[int, str]) -> str:
    chips = [
        f'<button class="chip {classes[i]}{" implied" if r.status == IMPLIED else ""}" data-s="s{i}">'
        f'<span class="sw"></span>{escape(r.skill.name)}{_importance_tag(r.skill.importance)}</button>'
        for i, r in enumerate(match.results) if r.status not in GAP_CLASS
    ]
    return "".join(chips)


def _gap_list(match: JobMatch, status: str) -> str:
    items = []
    for i, result in enumerate(match.results):
        if result.status != status:
            continue
        sources = f'<div class="src">{escape(" · ".join(result.master_sources))}</div>' if result.master_sources else ""
        items.append(
            f'<li class="gap {GAP_CLASS[status]}" data-s="s{i}"><div class="gap-top">'
            f'<span class="gap-name">{escape(result.skill.name)}</span>{_importance_tag(result.skill.importance)}'
            f"</div>{sources}</li>"
        )
    return "".join(items)


def _ring(percent: int) -> str:
    return (
        f'<svg class="ring" viewBox="0 0 36 36"><circle class="track" cx="18" cy="18" r="15.9"/>'
        f'<circle class="fill" cx="18" cy="18" r="15.9" pathLength="100" stroke-dasharray="{percent} 100"/>'
        f'<text x="18" y="20.5">{percent}%</text></svg>'
    )


def _kpi(value: int, label: str, cls: str) -> str:
    return f'<div class="kpi {cls}"><b>{value}</b><span>{label}</span></div>'


def _job_page(view: JobView) -> str:
    match, job = view.match, view.job
    classes = _skill_classes(match)
    score = job["fit_score"] if job["fit_score"] is not None else "–"
    dropped, absent = match.count(DROPPED), match.count(ABSENT)
    body = f"""
<header class="top">
  <a class="back" href="{INDEX_NAME}">← Jobs</a>
  <div class="ttl">
    <h1>{escape(job["title"])}</h1>
    <div class="meta"><span>{escape(view.company)}</span><span>Fit {score}</span><span>{escape(job["state"] or "")}</span><a href="{escape(job["url"])}" target="_blank" rel="noopener">Posting ↗</a></div>
  </div>
  <div class="kpis">
    {_ring(match.match_percent)}
    {_kpi(match.count(MATCHED), "Matched", "k-m")}
    {_kpi(match.count(IMPLIED), "Implied", "k-i")}
    {_kpi(dropped, "Dropped", "k-d")}
    {_kpi(absent, "Missing", "k-a")}
  </div>
</header>
<nav class="legend">{_legend(match, classes)}</nav>
<main class="board">
  <section class="pane jd" id="jd"><h2>Job description</h2>{_render_jd(view, classes)}</section>
  <div class="gutter"></div>
  <section class="pane cv" id="resume"><h2>Tailored resume</h2><div class="paper">{_render_resume(view, classes)}</div></section>
  <aside class="pane gaps">
    <h2>Gaps</h2>
    <h3 class="gd-h">Dropped by tailoring <b>{dropped}</b></h3><ul>{_gap_list(match, DROPPED)}</ul>
    <h3 class="ga-h">Not in background <b>{absent}</b></h3><ul>{_gap_list(match, ABSENT)}</ul>
  </aside>
  <svg class="wires"></svg>
</main>"""
    return _page(job["title"], "job", body, JOB_JS)


def _gap_ranking(views: list[JobView]) -> str:
    counts: dict[str, Counter] = defaultdict(Counter)
    names: dict[str, Counter] = defaultdict(Counter)
    for view in views:
        for result in view.match.results:
            if result.status in GAP_CLASS:
                key = result.skill.name.casefold()
                counts[key][result.status] += 1
                names[key][result.skill.name] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))[:TOP_GAPS]
    if not ranked:
        return ""
    peak = sum(ranked[0][1].values())
    rows = []
    for key, by_status in ranked:
        total = sum(by_status.values())
        name = names[key].most_common(1)[0][0]
        bars = "".join(
            f'<i class="{GAP_CLASS[status]}" style="width:{100 * by_status[status] / peak:.1f}%"></i>'
            for status in GAP_CLASS if by_status[status]
        )
        rows.append(
            f'<li><span class="gname" title="{escape(name)}">{escape(name)}</span>'
            f'<span class="gbar">{bars}</span><b>{total}</b></li>'
        )
    return "".join(rows)


def _index_page(views: list[JobView]) -> str:
    rows = []
    for view in views:
        match, job = view.match, view.job
        score = job["fit_score"] if job["fit_score"] is not None else -1
        rows.append(f"""<tr data-href="{escape(view.page)}" data-company="{escape(view.company.casefold())}" data-title="{escape(job["title"].casefold())}" data-fit="{score}" data-match="{match.match_percent}" data-matched="{match.matched_count}" data-dropped="{match.count(DROPPED)}" data-missing="{match.count(ABSENT)}" data-state="{escape(job["state"] or "")}">
  <td><a href="{escape(view.page)}"><b>{escape(view.company)}</b><span>{escape(job["title"])}</span></a></td>
  <td class="num">{score if score >= 0 else "–"}</td>
  <td><div class="mbar"><i style="width:{match.match_percent}%"></i></div><span class="mval">{match.match_percent}%</span></td>
  <td class="num">{match.matched_count}/{len(match.results)}</td>
  <td class="num d">{match.count(DROPPED)}</td>
  <td class="num a">{match.count(ABSENT)}</td>
  <td class="st">{escape(job["state"] or "")}</td>
</tr>""")
    average = round(sum(v.match.match_percent for v in views) / len(views)) if views else 0
    headers = [("company", "Job"), ("fit", "Fit"), ("match", "Match"), ("matched", "Skills"),
               ("dropped", "Dropped"), ("missing", "Missing"), ("state", "State")]
    head = "".join(f'<th data-key="{key}">{label}</th>' for key, label in headers)
    body = f"""
<header class="top idx">
  <div class="ttl"><h1>Skill match</h1><div class="meta"><span>{len(views)} tailored jobs</span><span>Avg match {average}%</span><a href="{PIPELINE_DASHBOARD_LINK}">Pipeline dashboard</a></div></div>
</header>
<main class="overview">
  <section class="card"><table id="jobs"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></section>
  <aside class="card"><h2>Most common gaps</h2>
    <div class="glegend"><span><i class="gd"></i>Dropped by tailoring</span><span><i class="ga"></i>Not in background</span></div>
    <ol class="granks">{_gap_ranking(views)}</ol></aside>
</main>"""
    return _page("Skill match", "index", body, INDEX_JS)


def _page(title: str, kind: str, body: str, script: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><style>{CSS}</style></head>
<body class="{kind}">{body}
<script>{script}</script></body></html>"""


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


def generate_skill_dashboard(output_dir: Path | None = None, client=None) -> Path:
    """Write the index and one page per tailored job; returns the index path."""
    out = output_dir or config.APP_DIR / OUTPUT_DIR_NAME
    out.mkdir(parents=True, exist_ok=True)
    views = build_views(_tailored_jobs(), client)
    for view in views:
        (out / view.page).write_text(_job_page(view), encoding="utf-8")
    index = out / INDEX_NAME
    index.write_text(_index_page(views), encoding="utf-8")
    console.print(f"[green]Skill dashboard written to {index}[/green]")
    return index


def open_skill_dashboard() -> None:
    index = generate_skill_dashboard()
    webbrowser.open(index.as_uri())


CSS = """
:root{--bg:#f6f5f1;--panel:#fff;--ink:#1d2127;--muted:#6b7079;--line:#e4e1da;--soft:#efede7;--accent:#3b6fe0;
--gd:#d97706;--ga:#e11d48;--hl-a:.5;--wire-a:.85;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--panel:#1a1d22;--ink:#e7e8ea;--muted:#9097a1;--line:#2a2f37;--soft:#22262c;
--accent:#7ea3ff;--gd:#f59e0b;--ga:#fb7185;--hl-a:.36;--wire-a:.8}}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{font:14px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Inter,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
a{color:var(--accent);text-decoration:none}
.c0{--c:255 214 10;--w:222 170 0}.c1{--c:74 222 128;--w:22 163 74}.c2{--c:255 120 190;--w:219 39 119}.c3{--c:96 165 250;--w:37 99 235}
.c4{--c:251 146 60;--w:234 88 12}.c5{--c:167 139 250;--w:124 58 237}.c6{--c:45 212 191;--w:13 148 136}.c7{--c:190 242 100;--w:101 163 13}
@media (prefers-color-scheme:dark){.c0,.c1,.c2,.c3,.c4,.c5,.c6,.c7{--w:var(--c)}}
.top{display:flex;align-items:center;gap:24px;padding:14px 24px;border-bottom:1px solid var(--line);background:var(--panel)}
.back{font-weight:600;white-space:nowrap}
.ttl{flex:1;min-width:0}
h1{font-size:19px;font-weight:650;letter-spacing:-.01em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.meta{display:flex;gap:14px;color:var(--muted);font-size:13px}
.meta>*+*::before{content:"·";margin-right:14px;color:var(--line)}
.kpis{display:flex;align-items:center;gap:18px}
.ring{width:54px;height:54px}
.ring circle{fill:none;stroke-width:3.4}.ring .track{stroke:var(--soft)}
.ring .fill{stroke:var(--accent);stroke-linecap:round;transform:rotate(-90deg);transform-origin:center}
.ring text{font-size:9px;font-weight:700;text-anchor:middle;fill:var(--ink)}
.kpi{display:flex;flex-direction:column;align-items:center;min-width:52px}
.kpi b{font-size:20px;line-height:1.1}.kpi span{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.k-d b{color:var(--gd)}.k-a b{color:var(--ga)}
.legend{display:flex;flex-wrap:wrap;gap:6px;padding:10px 24px;border-bottom:1px solid var(--line);background:var(--panel)}
.chip{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:12.5px;color:var(--ink);background:var(--soft);
border:1px solid transparent;border-radius:999px;padding:2px 10px 2px 6px;cursor:pointer;transition:opacity .15s,border-color .15s}
.chip .sw{width:14px;height:10px;border-radius:3px 6px 4px 7px;background:rgb(var(--c)/.85)}
.chip.implied .sw{background:repeating-linear-gradient(135deg,rgb(var(--c)/.9) 0 2px,transparent 2px 4px)}
.chip.on{border-color:rgb(var(--w))}
.imp{font-size:10px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.imp.required{color:var(--ink);font-weight:650}
body.job{display:flex;flex-direction:column;overflow:hidden}
.board{flex:1;min-height:0;position:relative;display:grid;grid-template-columns:minmax(0,1fr) 120px minmax(0,1fr) 270px}
.pane{overflow-y:auto;padding:18px 22px 40vh}
.pane h2{font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);margin-bottom:12px;font-weight:650}
.jd{font-size:14px;color:var(--ink)}
.jd p,.jd li{margin-bottom:6px}
.jd h4{font-size:13.5px;margin:16px 0 6px;font-weight:650}
ul{padding-left:18px}
.cv{background:var(--bg)}
.paper{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:26px 28px;box-shadow:0 1px 2px rgb(0 0 0/.04),0 8px 24px rgb(0 0 0/.05);
font-family:Charter,"Iowan Old Style","Palatino Linotype",Georgia,serif;font-size:13.5px;line-height:1.55}
.cv-name{text-align:center;font-size:20px;margin-bottom:4px}
.paper h4{font-size:12.5px;letter-spacing:.08em;border-bottom:1px solid var(--line);margin:14px 0 6px;padding-bottom:2px}
.paper .row{display:flex;justify-content:space-between;gap:12px;font-weight:650;margin-top:6px}
.paper .row .r{font-weight:400;color:var(--muted);white-space:nowrap}
.paper p{color:var(--ink)}
.paper li{margin:3px 0;position:relative}
.dots{position:absolute;left:-30px;top:.45em;display:flex;gap:2px}
.dots i{width:7px;height:7px;border-radius:50%;background:rgb(var(--w))}
.dots i.gd,.dots i.ga{display:none}
li.implied{background:linear-gradient(90deg,var(--soft),transparent 70%);border-radius:4px}
mark.hl{color:inherit;border-radius:.4em .2em .45em .25em;padding:.05em .18em;margin:0 -.06em;
-webkit-box-decoration-break:clone;box-decoration-break:clone;transition:background .15s,opacity .15s}
mark.hl[class*=" c"]{background:linear-gradient(100deg,rgb(var(--c)/calc(var(--hl-a)*.55)),rgb(var(--c)/var(--hl-a)) 12%,rgb(var(--c)/calc(var(--hl-a)*.8)) 88%,rgb(var(--c)/calc(var(--hl-a)*.4)))}
mark.gd{background:none;border-bottom:2px dashed var(--gd);border-radius:0;padding:0}
mark.ga{background:none;text-decoration:underline wavy var(--ga);text-underline-offset:3px;text-decoration-thickness:1.5px;padding:0}
.focus mark.hl:not(.on){--hl-a:.07}
.focus mark.gd:not(.on){border-bottom-color:transparent}
.focus mark.ga:not(.on){text-decoration-color:transparent}
.focus .chip:not(.on){opacity:.45}
.focus li.implied:not(.on){background:none}
mark.on{outline:1.5px solid rgb(var(--w,225 29 72)/.9);outline-offset:1px}
mark.gd.on,mark.ga.on{outline:none;background:rgb(225 29 72/.1)}
.gutter{background:var(--bg);border-left:1px solid var(--line);border-right:1px solid var(--line)}
.gaps{background:var(--panel);border-left:1px solid var(--line)}
.gaps h3{font-size:12.5px;display:flex;justify-content:space-between;margin:14px 0 8px;padding-bottom:4px;border-bottom:2px solid}
.gaps h3.gd-h{border-color:var(--gd)}.gaps h3.ga-h{border-color:var(--ga)}
.gaps ul{list-style:none;padding:0}
.gap{padding:7px 10px;border-radius:8px;margin-bottom:6px;cursor:pointer;background:var(--soft);border-left:3px solid;transition:opacity .15s}
.gap.gd{border-color:var(--gd)}.gap.ga{border-color:var(--ga)}
.gap-top{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.gap-name{font-weight:600;font-size:13px}
.src{font-size:11.5px;color:var(--muted);margin-top:2px}
.focus .gap:not(.on){opacity:.4}
svg.wires{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
svg.wires path{fill:none;stroke:rgb(var(--w)/var(--wire-a));stroke-width:1.75;opacity:.55;transition:opacity .15s,stroke-width .15s}
svg.wires path.dash{stroke-dasharray:5 4}
svg.wires path.off{opacity:.22}
svg.wires path.lead{stroke-width:1.25;stroke-dasharray:2 3;opacity:.9}
svg.wires path.hit{stroke:transparent;stroke-width:12;opacity:1;pointer-events:stroke;cursor:pointer}
svg.wires circle{fill:rgb(var(--w))}
.focus svg.wires path:not(.on):not(.hit),.focus svg.wires circle:not(.on){opacity:.06}
svg.wires path.on{opacity:1;stroke-width:2.75}
body.index{min-height:100%}
.top.idx{padding:18px 32px}
.overview{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:20px;padding:20px 32px;align-items:start}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
aside.card{padding:16px 18px;position:sticky;top:20px}
aside.card h2{font-size:13px;margin-bottom:8px}
table{width:100%;border-collapse:collapse}
th{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);cursor:pointer;user-select:none;white-space:nowrap}
th.asc::after{content:" ▲"}th.desc::after{content:" ▼"}
td{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:middle}
tbody tr{cursor:pointer;transition:background .12s}
tbody tr:hover{background:var(--soft)}
td a{display:flex;flex-direction:column;color:var(--ink)}
td a span{color:var(--muted);font-size:12.5px}
td.num{font-variant-numeric:tabular-nums;text-align:right;width:1%;white-space:nowrap}
td.d{color:var(--gd);font-weight:600}td.a{color:var(--ga);font-weight:600}
td.st{color:var(--muted);font-size:12px;white-space:nowrap}
.mbar{display:inline-block;width:90px;height:7px;border-radius:4px;background:var(--soft);vertical-align:middle;overflow:hidden}
.mbar i{display:block;height:100%;background:linear-gradient(90deg,rgb(255 214 10),rgb(74 222 128));border-radius:4px}
.mval{margin-left:8px;font-variant-numeric:tabular-nums;font-size:12.5px}
.glegend{display:flex;gap:14px;font-size:11.5px;color:var(--muted);margin-bottom:10px}
.glegend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
i.gd{background:var(--gd)}i.ga{background:var(--ga)}
.granks{list-style:none}
.granks li{display:grid;grid-template-columns:170px 1fr 24px;align-items:center;gap:10px;font-size:12.5px;padding:3px 0}
.gname{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gbar{display:flex;height:9px;border-radius:3px;overflow:hidden}
.gbar i{display:block;height:100%}
.granks b{text-align:right;font-variant-numeric:tabular-nums}
"""

JOB_JS = r"""
const board=document.querySelector('.board'),svg=board.querySelector('svg.wires'),
  jd=document.getElementById('jd'),cv=document.getElementById('resume');
const EDGE=6;
let active=null,pinned=null,queued=false;
const colour={};
document.querySelectorAll('.chip[data-s]').forEach(c=>colour[c.dataset.s]=[...c.classList].find(k=>/^c\d$/.test(k)));
const ids=el=>el.dataset.s.split(' ');
const mid=r=>r.top+r.height/2;
function draw(){
  queued=false;
  const b=board.getBoundingClientRect(),J=jd.getBoundingClientRect(),R=cv.getBoundingClientRect();
  const x1=J.right-b.left,x2=R.left-b.left,bend=(x2-x1)*.55;
  const jTop=J.top-b.top+EDGE,jBot=J.bottom-b.top-EDGE,rTop=R.top-b.top+EDGE,rBot=R.bottom-b.top-EDGE;
  const anchors={};
  jd.querySelectorAll('mark[data-s]').forEach(m=>{const r=m.getClientRects()[0];if(!r)return;
    ids(m).forEach(s=>(anchors[s]??=[]).push({x:r.right-b.left,y:mid(r)-b.top}))});
  let out='';
  cv.querySelectorAll('[data-s]').forEach(t=>{
    const r=t.getClientRects()[0];if(!r)return;
    const implied=t.tagName==='LI',ty=implied?r.top-b.top+11:mid(r)-b.top,tx=r.left-b.left;
    ids(t).forEach(s=>{
      const list=anchors[s];if(!list||!colour[s])return;
      const a=list.reduce((p,c)=>Math.abs(c.y-ty)<Math.abs(p.y-ty)?c:p);
      const v1=a.y>=jTop&&a.y<=jBot,v2=ty>=rTop&&ty<=rBot;
      if(!v1&&!v2)return;
      const y1=Math.min(Math.max(a.y,jTop),jBot),y2=Math.min(Math.max(ty,rTop),rBot);
      const on=s===active?' on':'',d=`M${x1} ${y1}C${x1+bend} ${y1} ${x2-bend} ${y2} ${x2} ${y2}`;
      const cls=`${colour[s]}${on}${implied?' dash':''}${v1&&v2?'':' off'}`;
      out+=`<path class="${cls}" d="${d}"/><circle class="${colour[s]}${on}" cx="${x1}" cy="${y1}" r="2.5"/><circle class="${colour[s]}${on}" cx="${x2}" cy="${y2}" r="2.5"/>`;
      if(on&&v1)out+=`<path class="lead ${colour[s]} on" d="M${a.x+2} ${a.y}H${x1}"/>`;
      if(on&&v2)out+=`<path class="lead ${colour[s]} on" d="M${x2} ${ty}H${tx-(implied?34:2)}"/>`;
      out+=`<path class="hit" data-s="${s}" d="${d}"/>`;
    });
  });
  svg.innerHTML=out;
}
const redraw=()=>{if(!queued){queued=true;requestAnimationFrame(draw)}};
function setActive(s){
  if(s===active)return;
  active=s;
  document.body.classList.toggle('focus',!!s);
  document.querySelectorAll('.on').forEach(e=>e.classList.remove('on'));
  if(s)document.querySelectorAll(`[data-s~="${s}"]`).forEach(e=>e.classList.add('on'));
  draw();
}
function reveal(s){
  [jd,cv].forEach(p=>{const el=p.querySelector(`[data-s~="${s}"]`);
    if(el)p.scrollTo({top:p.scrollTop+el.getBoundingClientRect().top-p.getBoundingClientRect().top-p.clientHeight/3,behavior:'smooth'})});
}
document.addEventListener('mouseover',e=>{const el=e.target.closest('[data-s]');setActive(el?ids(el)[0]:pinned)});
document.addEventListener('click',e=>{
  const el=e.target.closest('[data-s]');
  if(!el){pinned=null;setActive(null);return}
  const s=ids(el)[0];
  pinned=pinned===s?null:s;
  setActive(pinned??s);
  if(pinned&&(el.classList.contains('chip')||el.classList.contains('gap')))reveal(s);
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){pinned=null;setActive(null)}});
[jd,cv].forEach(p=>p.addEventListener('scroll',redraw,{passive:true}));
addEventListener('resize',redraw);
document.fonts.ready.then(draw);
draw();
"""

INDEX_JS = r"""
const tbody=document.querySelector('#jobs tbody');
const numeric=new Set(['fit','match','matched','dropped','missing']);
let sortKey=null,dir=1;
document.querySelectorAll('#jobs th').forEach(th=>th.addEventListener('click',()=>{
  const key=th.dataset.key;
  dir=sortKey===key?-dir:(numeric.has(key)?-1:1);sortKey=key;
  document.querySelectorAll('#jobs th').forEach(h=>h.classList.remove('asc','desc'));
  th.classList.add(dir>0?'asc':'desc');
  const val=r=>numeric.has(key)?Number(r.dataset[key]):r.dataset[key];
  [...tbody.rows].sort((a,b)=>{const x=val(a),y=val(b);return (x>y?1:x<y?-1:0)*dir}).forEach(r=>tbody.appendChild(r));
}));
tbody.addEventListener('click',e=>{const tr=e.target.closest('tr');if(tr&&!e.target.closest('a'))location.href=tr.dataset.href});
"""
