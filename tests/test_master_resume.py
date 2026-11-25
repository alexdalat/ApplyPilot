from pathlib import Path

import pytest

from applypilot.scoring.master_resume import parse_master, to_plain_text

FIXTURE = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
COURSEWORK_LINE = r"\textit{Coursework}: Big-Data Processing"


@pytest.fixture
def tex() -> str:
    return FIXTURE.read_text(encoding="utf-8")


@pytest.fixture
def master(tex):
    return parse_master(tex)


def test_preamble_is_everything_before_begin_document(master, tex):
    assert master.preamble.strip() == tex.split(r"\begin{document}")[0].strip()
    assert r"\usepackage[margin=0.5in]{geometry}" in master.preamble


def test_header_is_kept_verbatim(master):
    assert r"{\LARGE \textbf{Jane Doe}}" in master.header
    assert "jane.doe@example.com" in master.header


def test_sections_and_entries_in_document_order(master):
    assert [s.title for s in master.sections] == ["EXPERIENCE", "PROJECTS"]
    assert [e.id for e in master.sections[0].entries] == [
        "connected-traffic-intelligence",
        "peregrine-technologies",
        "autonomous-vehicles-club-msu",
        "canvas-msu-research",
    ]
    assert master.sections[1].entries[-1].id == "path-tracer"


def test_commented_out_entry_is_excluded(master):
    names = [e.name for s in master.sections for e in s.entries]
    assert "Personal F1Tenth" not in names


def test_entry_heading_keeps_title_and_date_lines(master):
    heading = master.entry("peregrine-technologies").heading
    assert heading.splitlines() == [
        r"\textbf{Peregrine Technologies} --- Machine Learning Intern \hfill Berlin, Germany \\",
        "May 2025 -- July 2025",
    ]


def test_bullet_text_skills_and_bold_are_parsed(master):
    first = master.entry("connected-traffic-intelligence").bullets[0]
    assert first.text.startswith(r"Corrected OpenStreetMap signal data across $\sim$430")
    assert "**fixing 340+ errors**" in first.text
    assert first.skills[0] == "data validation & cleaning"
    assert "transportation analytics / traffic signal operations" in first.skills
    assert first.note is None


def test_note_attaches_to_the_bullet_that_follows_it(master):
    bullets = master.entry("autonomous-vehicles-club-msu").bullets
    assert [b.note for b in bullets] == [
        None,
        None,
        "basically same as F1Tenth workshops, pick no more than one",
        "same as F1Tenth RL, pick no more than one",
    ]
    assert bullets[2].text.startswith("Launched an onboarding curriculum")


def test_optional_lines_are_entry_notes(master):
    assert master.entry("path-tracer").notes == ["rewritten across JavaScript, C++, and CUDA between 2020 and 2023"]
    assert master.entry("perfanno-vscode").notes == ["across 10 releases"]


def test_bullets_without_leading_space_are_parsed(master):
    assert len(master.entry("canvas-msu-research").bullets) == 3


def test_entry_separator_follows_master_spacing(master):
    assert master.sections[0].separator == r"\vspace{\entryskip}"
    assert master.sections[1].separator == ""


def test_coursework_is_parsed_into_courses(master):
    assert master.coursework[0] == "Big-Data Processing"
    assert master.coursework[-1] == "Mathematics of Finance"
    assert r"Data Structures \& Algorithms" in master.coursework
    assert len(master.coursework) == 8


def test_commented_out_coursework_is_still_parsed(tex):
    commented = tex.replace(
        r"\vspace{\entryskip}" + "\n" + r"\textit{Coursework}",
        "%" + r"\vspace{\entryskip}" + "\n%" + r"\textit{Coursework}",
    )
    parsed = parse_master(commented)
    assert len(parsed.coursework) == 8
    assert "Coursework" not in parsed.education


def test_missing_coursework_yields_empty_list(tex):
    stripped = "\n".join(line for line in tex.splitlines() if COURSEWORK_LINE not in line)
    assert parse_master(stripped).coursework == []


def test_education_excludes_coursework_but_keeps_degrees(master):
    assert "Master of Management" in master.education
    assert "Coursework" not in master.education


def test_tools_are_split_on_top_level_commas(master):
    assert master.tools == [
        "Python (PyTorch, PySpark, uv)",
        "TypeScript (pnpm)",
        "C++ (CMake, PlatformIO, ROS 2)",
        "Docker",
        "PostgreSQL",
        "GitHub Actions",
    ]


def test_additional_is_kept_verbatim(master):
    assert r"\textbf{Languages:} English (native)" in master.additional
    assert "Hobbies" in master.additional


def test_unknown_entry_id_raises(master):
    with pytest.raises(KeyError):
        master.entry("nope")


def test_trailing_note_without_bullet_raises(tex):
    broken = tex.replace(r"\end{markdown}", "% note: dangling\n" + r"\end{markdown}", 1)
    with pytest.raises(ValueError, match="dangling"):
        parse_master(broken)


def test_plain_text_keeps_bullets_and_drops_latex_and_skills(master):
    text = to_plain_text(master)
    assert "Corrected OpenStreetMap signal data across about 430 intersections" in text
    assert "fixing 340+ errors" in text
    assert "**" not in text
    assert "skills:" not in text
    assert "data quality at scale" not in text
    assert "\\" not in text
    assert "Personal F1Tenth" not in text
    assert "Data Structures & Algorithms" in text
    assert "Tools: Python (PyTorch, PySpark, uv), TypeScript (pnpm)" in text
    assert "Peregrine Technologies — Machine Learning Intern | Berlin, Germany" in text


def test_plain_text_contains_every_bullet(master):
    text = to_plain_text(master)
    bullet_count = sum(len(e.bullets) for s in master.sections for e in s.entries)
    assert text.count("\n- ") == bullet_count
