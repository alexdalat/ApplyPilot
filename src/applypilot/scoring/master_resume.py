from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

EDUCATION_TITLE = "EDUCATION"
ADDITIONAL_TITLE = "ADDITIONAL"
ENTRY_SEPARATOR = r"\vspace{\entryskip}"

_BEGIN_DOCUMENT = r"\begin{document}"
_END_DOCUMENT = r"\end{document}"
_SECTION_RE = re.compile(r"^\\section\{(.+)\}\s*$")
_COURSEWORK_RE = re.compile(r"^%?\s*\\textit\{Coursework\}:\s*(.*)$")
_ENTRY_SEPARATOR_RE = re.compile(r"^%?\s*\\vspace\{\\entryskip\}\s*$")
_TOOLS_RE = re.compile(r"^(\\textbf\{Tools[^}]*:\})\s*(.*)$", re.MULTILINE)
_ANNOTATION_RE = re.compile(r"^%\s*(skills|note|optional):\s*(.*)$")
_BULLET_RE = re.compile(r"^-\s+(.*)$")
_SKILL_DELIMITER = ";"


@dataclass
class Bullet:
    text: str
    skills: list[str] = field(default_factory=list)
    note: str | None = None


@dataclass
class Entry:
    id: str
    name: str
    heading: str
    bullets: list[Bullet] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class Section:
    title: str
    entries: list[Entry] = field(default_factory=list)
    separator: str = ""


@dataclass
class Master:
    preamble: str
    header: str
    education: str
    coursework: list[str]
    sections: list[Section]
    additional: str
    tools: list[str]

    def entry(self, entry_id: str) -> Entry:
        for section in self.sections:
            for entry in section.entries:
                if entry.id == entry_id:
                    return entry
        raise KeyError(f"no entry with id {entry_id!r}")


def load_master(path: Path) -> Master:
    return parse_master(path.read_text(encoding="utf-8"))


def parse_master(tex: str) -> Master:
    preamble, _, body = tex.partition(_BEGIN_DOCUMENT)
    if not body:
        raise ValueError(f"master has no {_BEGIN_DOCUMENT}")
    body, _, _ = body.partition(_END_DOCUMENT)

    header, bodies = _split_sections(body)
    if EDUCATION_TITLE not in bodies or ADDITIONAL_TITLE not in bodies:
        raise ValueError(f"master needs {EDUCATION_TITLE} and {ADDITIONAL_TITLE} sections")

    education, coursework = _split_coursework(bodies.pop(EDUCATION_TITLE))
    additional = _strip_trailing_filler(bodies.pop(ADDITIONAL_TITLE))
    sections = [_parse_section(title, lines) for title, lines in bodies.items()]
    _check_unique_ids(sections)

    return Master(
        preamble=preamble.rstrip() + "\n",
        header=header.strip("\n"),
        education=education,
        coursework=coursework,
        sections=sections,
        additional=additional,
        tools=_parse_tools(additional),
    )


def _split_sections(body: str) -> tuple[str, dict[str, list[str]]]:
    header: list[str] = []
    bodies: dict[str, list[str]] = {}
    current = header
    for line in body.splitlines():
        match = _SECTION_RE.match(line)
        if match:
            current = bodies.setdefault(match.group(1), [])
        else:
            current.append(line)
    return "\n".join(header), bodies


def _strip_trailing_filler(lines: list[str]) -> str:
    kept = list(lines)
    while kept and (not kept[-1].strip() or kept[-1].lstrip().startswith("%")):
        kept.pop()
    while kept and not kept[0].strip():
        kept.pop(0)
    return "\n".join(kept)


def _split_coursework(lines: list[str]) -> tuple[str, list[str]]:
    kept = list(lines)
    courses: list[str] = []
    for index, line in enumerate(kept):
        match = _COURSEWORK_RE.match(line.strip())
        if not match:
            continue
        courses = [name.strip() for name in match.group(1).split(",") if name.strip()]
        del kept[index]
        previous = index - 1
        while previous >= 0 and not kept[previous].strip():
            previous -= 1
        if previous >= 0 and _ENTRY_SEPARATOR_RE.match(kept[previous].strip()):
            del kept[previous]
        break
    return _strip_trailing_filler(kept), courses


def _split_top_level(text: str, delimiter: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in text:
        if char in "({":
            depth += 1
        elif char in ")}":
            depth -= 1
        if char == delimiter and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    parts.append("".join(current).strip())
    return [part for part in parts if part]


def _parse_tools(additional: str) -> list[str]:
    match = _TOOLS_RE.search(additional)
    if not match:
        raise ValueError(r"ADDITIONAL has no \textbf{Tools...:} line")
    return _split_top_level(match.group(2), ",")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _heading_name(heading: str) -> str:
    start = heading.index(r"\textbf{") + len(r"\textbf{")
    depth = 1
    for index in range(start, len(heading)):
        depth += {"{": 1, "}": -1}.get(heading[index], 0)
        if depth == 0:
            return heading[start:index]
    raise ValueError(f"unbalanced braces in heading: {heading!r}")


def _check_unique_ids(sections: list[Section]) -> None:
    seen: set[str] = set()
    for section in sections:
        for entry in section.entries:
            if entry.id in seen:
                raise ValueError(f"duplicate entry id {entry.id!r}")
            seen.add(entry.id)


def _parse_section(title: str, lines: list[str]) -> Section:
    section = Section(title=title)
    heading: list[str] = []
    entry: Entry | None = None
    in_bullets = False
    pending_note: str | None = None

    def open_entry() -> None:
        nonlocal entry, heading
        text = "\n".join(heading)
        name = _heading_name(text)
        entry = Entry(id=_slug(name), name=name, heading=text)
        section.entries.append(entry)
        heading = []

    for raw in lines:
        line = raw.strip()
        if in_bullets:
            assert entry is not None
            if line.startswith(r"\end{markdown}"):
                if pending_note:
                    raise ValueError(f"note with no following bullet in {entry.name}: {pending_note}")
                in_bullets = False
            elif line.startswith("%"):
                pending_note = _apply_annotation(entry, line, pending_note)
            elif _BULLET_RE.match(line):
                entry.bullets.append(Bullet(text=_BULLET_RE.match(line).group(1), note=pending_note))
                pending_note = None
            elif line:
                entry.bullets[-1].text += " " + line
        elif line.startswith(r"\textbf{"):
            if heading:
                open_entry()
            heading = [raw.rstrip()]
        elif heading and line.startswith(r"\begin{markdown}"):
            open_entry()
            in_bullets = True
        elif heading and line and not line.startswith("%"):
            heading.append(raw.rstrip())
        elif line == ENTRY_SEPARATOR:
            section.separator = ENTRY_SEPARATOR
    if heading:
        open_entry()
    return section


def _apply_annotation(entry: Entry, line: str, pending_note: str | None) -> str | None:
    match = _ANNOTATION_RE.match(line)
    if not match:
        return pending_note
    kind, value = match.group(1), match.group(2).strip()
    if kind == "skills":
        entry.bullets[-1].skills = [s.strip() for s in value.split(_SKILL_DELIMITER) if s.strip()]
    elif kind == "optional":
        entry.notes.append(value)
    else:
        return value
    return pending_note


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_COMMAND_WITH_ARG_RE = re.compile(r"\\(?:textbf|textit|emph)\*?\{([^{}]*)\}")
_DROPPED_RE = re.compile(r"\\(?:begin|end|vspace)\*?\{[^{}]*\}(?:\{[^{}]*\})?")
_HREF_RE = re.compile(r"\\href\{[^{}]*\}\{([^{}]*)\}")
_MATH_REPLACEMENTS = {r"$\sim$": "about ", r"$\times$": "x"}
_TEX_REPLACEMENTS = {
    "---": "—",
    "--": "–",
    r"\&": "&",
    r"\%": "%",
    r"\$": "$",
    r"\_": "_",
    r"\#": "#",
    "~": " ",
}


def _strip_latex(text: str) -> str:
    for source, target in _MATH_REPLACEMENTS.items():
        text = text.replace(source, target)
    text = _BOLD_RE.sub(r"\1", text)
    text = re.sub(r"\\\\(\[[^\]]*\])?", "\n", text)
    text = text.replace(r"\hfill", " | ")
    text = _DROPPED_RE.sub("", text)
    text = _HREF_RE.sub(r"\1", text)
    text = _COMMAND_WITH_ARG_RE.sub(r"\1", text)
    for source, target in _TEX_REPLACEMENTS.items():
        text = text.replace(source, target)
    text = re.sub(r"[{}]|\\(?:LARGE|large|\w+)\b\s*", "", text)
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _strip_latex_lines(block: str) -> str:
    uncommented = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("%"))
    return _strip_latex(uncommented)


def to_plain_text(master: Master) -> str:
    """Plain-text resume for scoring and cover letters: all entries and bullets, no skills comments."""
    blocks = [_strip_latex_lines(master.header), EDUCATION_TITLE, _strip_latex_lines(master.education)]
    if master.coursework:
        blocks.append("Coursework: " + ", ".join(_strip_latex(c) for c in master.coursework))
    for section in master.sections:
        blocks.append(section.title)
        for entry in section.entries:
            lines = [_strip_latex_lines(entry.heading)]
            lines += [f"- {_strip_latex(bullet.text)}" for bullet in entry.bullets]
            blocks.append("\n".join(lines))
    blocks.append(ADDITIONAL_TITLE)
    blocks.append(_strip_latex_lines(_TOOLS_RE.sub("", master.additional)))
    blocks.append("Tools: " + ", ".join(master.tools))
    return "\n\n".join(block for block in blocks if block) + "\n"
