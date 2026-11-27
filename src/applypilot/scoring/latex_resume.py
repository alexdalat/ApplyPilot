from __future__ import annotations

import glob
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from applypilot.scoring.master_resume import (
    _TOOLS_RE,
    EDUCATION_TITLE,
    ENTRY_SEPARATOR,
    Master,
)

MIN_ENTRY_LINES = 3
MAX_ENTRY_LINES = 6
MAX_PAGES = 1

TINYTEX_BIN_GLOB = "~/.TinyTeX/bin/*"
LATEXMK_ARGS = ["-lualatex", "-interaction=nonstopmode", "-file-line-error"]
LOG_TAIL_LINES = 30
LOG_ERROR_CONTEXT_LINES = 4
INDENT_TOLERANCE_PT = 3.0
LINE_Y_TOLERANCE_PT = 2.0

_MARKDOWN_PACKAGE_RE = re.compile(r"^\\usepackage(\[[^\]]*\])?\{markdown\}[ \t]*\n", re.MULTILINE)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MATH_RE = re.compile(r"\$[^$]*\$")
# An even run of backslashes escapes nothing: `\\%` is a line break followed by a comment.
_BARE_SPECIAL_RE = re.compile(r"(?<!\\)(?:\\\\)*[&%#_*]")
_ESCAPED_BRACE_RE = re.compile(r"\\[{}]")
_LOG_ERROR_RE = re.compile(r"^\S+\.tex:\d+:")


@dataclass
class EntrySelection:
    entry_id: str
    bullets: list[str]


@dataclass
class Selection:
    """Chosen content. `sections` maps a master section title to its ordered entries."""

    sections: dict[str, list[EntrySelection]]
    coursework: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)


@dataclass
class Layout:
    pages: int
    entry_lines: dict[str, int]


@dataclass
class Violation:
    entry_id: str | None
    message: str


class LatexCompileError(RuntimeError):
    pass


def bullet_to_latex(text: str) -> str:
    """Convert a master/markdown bullet to LaTeX: `**x**` becomes `\\textbf{x}`; bare special characters raise."""
    converted = _BOLD_RE.sub(r"\\textbf{\1}", text)
    bare = _BARE_SPECIAL_RE.findall(_MATH_RE.sub("", converted))
    if bare:
        raise ValueError(f"unescaped LaTeX special character {bare[0]!r} in bullet: {text!r}")
    if not _braces_balanced(_ESCAPED_BRACE_RE.sub("", converted)):
        raise ValueError(f"unbalanced braces in bullet: {text!r}")
    return converted


def _braces_balanced(text: str) -> bool:
    depth = 0
    for char in text:
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth < 0:
            return False
    return depth == 0


def render_resume(master: Master, selection: Selection) -> str:
    """Render a tailored .tex reusing the master preamble, header and spacing; bullets become itemize lists."""
    parts = [
        _MARKDOWN_PACKAGE_RE.sub("", master.preamble),
        "\\begin{document}\n",
        master.header,
        f"\n\\section{{{EDUCATION_TITLE}}}\n",
        master.education,
    ]
    if selection.coursework:
        parts.append(f"\n\n{ENTRY_SEPARATOR}\n\\textit{{Coursework}}: {', '.join(selection.coursework)}")
    for section in master.sections:
        chosen = selection.sections.get(section.title, [])
        if not chosen:
            continue
        rendered = [_render_entry(master, item) for item in chosen]
        parts.append(f"\n\n\\section{{{section.title}}}\n")
        parts.append(f"\n{section.separator}\n".join(rendered))
    parts.append("\n\n\\section{ADDITIONAL}\n")
    parts.append(_render_additional(master, selection.tools))
    parts.append("\n\n\\end{document}\n")
    return "".join(parts)


def _render_entry(master: Master, item: EntrySelection) -> str:
    entry = master.entry(item.entry_id)
    lines = [entry.heading]
    if item.bullets:
        lines.append("\\begin{itemize}")
        lines += [f"  \\item {bullet_to_latex(bullet)}" for bullet in item.bullets]
        lines.append("\\end{itemize}")
    return "\n".join(lines) + "\n"


def _render_additional(master: Master, tools: list[str]) -> str:
    if tools:
        return _TOOLS_RE.sub(lambda m: f"{m.group(1)} {', '.join(tools)}", master.additional)
    return _TOOLS_RE.sub("", master.additional).lstrip("\n")


def _latexmk_path() -> str:
    found = shutil.which("latexmk")
    if found:
        return found
    for directory in glob.glob(str(Path(TINYTEX_BIN_GLOB).expanduser())):
        candidate = Path(directory) / "latexmk"
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError("latexmk not found on PATH or under ~/.TinyTeX/bin")


def _log_excerpt(log: Path) -> str:
    if not log.exists():
        return f"no log produced at {log}"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    excerpt: list[str] = []
    for index, line in enumerate(lines):
        if _LOG_ERROR_RE.match(line):
            excerpt += lines[index : index + LOG_ERROR_CONTEXT_LINES] + ["..."]
    return "\n".join(excerpt or lines[-LOG_TAIL_LINES:])


def compile_resume(tex: str, out_dir: Path, stem: str) -> Path:
    """Compile `tex` with latexmk/lualatex into `out_dir` and return the PDF path; raises LatexCompileError."""
    out_dir.mkdir(parents=True, exist_ok=True)
    source = out_dir / f"{stem}.tex"
    source.write_text(tex, encoding="utf-8")
    command = [_latexmk_path(), *LATEXMK_ARGS, f"-outdir={out_dir}", str(source)]
    result = subprocess.run(command, check=False, capture_output=True, text=True, cwd=out_dir)
    pdf = out_dir / f"{stem}.pdf"
    if result.returncode != 0 or not pdf.exists():
        raise LatexCompileError(
            f"latexmk failed ({result.returncode}) for {stem}:\n{_log_excerpt(out_dir / f'{stem}.log')}"
        )
    return pdf


def _pdf_lines(page) -> list[tuple[float, float, str]]:
    """Return (y, min_x, text) per rendered text line on a page, top to bottom."""
    chunks: list[tuple[float, float, str]] = []

    def visit(text, cm, tm, _font, _size):
        if text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            chunks.append((y, x, text))

    page.extract_text(visitor_text=visit)
    chunks.sort(key=lambda c: -c[0])
    lines: list[tuple[float, float, list[tuple[float, str]]]] = []
    for y, x, text in chunks:
        if lines and abs(lines[-1][0] - y) <= LINE_Y_TOLERANCE_PT:
            _, min_x, parts = lines[-1]
            lines[-1] = (lines[-1][0], min(min_x, x), parts + [(x, text)])
        else:
            lines.append((y, x, [(x, text)]))
    return [(y, min_x, "".join(t for _, t in sorted(parts))) for y, min_x, parts in lines]


def measure(pdf: Path, selection: Selection) -> Layout:
    """Count rendered bullet-block lines per entry (titles and dates excluded) and pages.

    Bullet lines are the lines indented past the left margin after the EDUCATION heading; consecutive
    indented lines form one entry's block, matched in order to the selection's entries that have bullets.
    """
    reader = PdfReader(pdf)
    lines = [line for page in reader.pages for line in _pdf_lines(page)]
    titles = [text.replace(" ", "") for _, _, text in lines]
    if EDUCATION_TITLE not in titles:
        raise ValueError(f"{EDUCATION_TITLE} heading not found in {pdf}")
    body = lines[titles.index(EDUCATION_TITLE) :]
    margin = min(x for _, x, _ in body)

    blocks: list[int] = []
    previous_indented = False
    for _, x, _ in body:
        indented = x > margin + INDENT_TOLERANCE_PT
        if indented:
            blocks.append(blocks.pop() + 1 if previous_indented else 1)
        previous_indented = indented

    with_bullets = [item for items in selection.sections.values() for item in items if item.bullets]
    if len(blocks) != len(with_bullets):
        raise ValueError(
            f"found {len(blocks)} bullet blocks in {pdf} but selection has {len(with_bullets)} entries with bullets"
        )
    entry_lines = {item.entry_id: 0 for items in selection.sections.values() for item in items}
    entry_lines.update({item.entry_id: count for item, count in zip(with_bullets, blocks)})
    return Layout(pages=len(reader.pages), entry_lines=entry_lines)


def violations(layout: Layout) -> list[Violation]:
    found = []
    if layout.pages > MAX_PAGES:
        found.append(Violation(None, f"{layout.pages} pages, max {MAX_PAGES}"))
    for entry_id, count in layout.entry_lines.items():
        if count < MIN_ENTRY_LINES:
            found.append(Violation(entry_id, f"{count} lines, min {MIN_ENTRY_LINES}"))
        elif count > MAX_ENTRY_LINES:
            found.append(Violation(entry_id, f"{count} lines, max {MAX_ENTRY_LINES}"))
    return found
