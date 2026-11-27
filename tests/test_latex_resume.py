import shutil
from pathlib import Path

import pytest

from applypilot.scoring.latex_resume import (
    MAX_ENTRY_LINES,
    MIN_ENTRY_LINES,
    EntrySelection,
    LatexCompileError,
    Layout,
    Selection,
    bullet_to_latex,
    compile_resume,
    measure,
    render_resume,
    violations,
)
from applypilot.scoring.master_resume import load_master, parse_master

FIXTURE = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
needs_tex = pytest.mark.skipif(shutil.which("latexmk") is None, reason="latexmk (TeX Live) not installed")

SHORT_BULLET = "Shipped a **small** tool"
WRAPPING_BULLET = (
    "Built an evaluation harness with open-loop multi-step rollouts, counterfactual action tests, "
    "and confidence intervals over 2,550 held-out windows to compare **model variants** fairly"
)


@pytest.fixture
def master():
    return load_master(FIXTURE)


def selection_of(*entries: EntrySelection, coursework=(), tools=("Python", "Docker")) -> Selection:
    return Selection({"PROJECTS": list(entries)}, list(coursework), list(tools))


def write_pdf(path: Path, pages: list[list[tuple[float, float, str]]]) -> Path:
    """Handcrafted PDF: each page is a list of (x, y, text) Helvetica 11pt runs."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    font_id = 3 + 2 * len(pages)
    for i, runs in enumerate(pages):
        content = "".join(f"BT /F1 11 Tf {x} {y} Td ({text}) Tj ET\n" for x, y, text in runs)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}endstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    body = "%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(body.encode("latin-1"))
    return path


def test_bold_markdown_becomes_textbf():
    assert bullet_to_latex("Cut **latency 40\\%** and **cost**") == r"Cut \textbf{latency 40\%} and \textbf{cost}"


def test_math_and_escaped_characters_pass_through():
    text = r"Rendered 1024$\times$1080 scenes, ~$\sim$430 nodes, R\&D at 5\%"
    assert bullet_to_latex(text) == text


@pytest.mark.parametrize("bad", ["R&D", "50% faster", "snake_case", "issue #4", "*italic*", r"accuracy 16\\%", r"R\\&D"])
def test_bare_latex_specials_raise(bad):
    with pytest.raises(ValueError, match="unescaped"):
        bullet_to_latex(bad)


@pytest.mark.parametrize("bad", [r"Built \textbf{fast pipelines", r"Cut cost} by half", r"Shipped {a}}"])
def test_unbalanced_braces_raise(bad):
    with pytest.raises(ValueError, match="unbalanced"):
        bullet_to_latex(bad)


def test_escaped_braces_do_not_count_toward_balance():
    assert bullet_to_latex(r"Parsed \{json\} keys") == r"Parsed \{json\} keys"


def test_render_reuses_preamble_and_header_and_drops_markdown_package(master):
    tex = render_resume(master, selection_of(EntrySelection("sessionmaxxing", ["One"])))
    assert r"\usepackage[margin=0.5in]{geometry}" in tex
    assert r"\titlespacing*{\section}{0pt}{6pt}{4pt}" in tex
    assert r"{\LARGE \textbf{Jane Doe}}" in tex
    assert "{markdown}" not in tex
    assert r"\begin{markdown}" not in tex


def test_render_orders_entries_and_bullets_as_selected(master):
    tex = render_resume(
        master,
        selection_of(
            EntrySelection("path-tracer", ["Second **bold**", "Third"]),
            EntrySelection("sessionmaxxing", ["First"]),
        ),
    )
    assert tex.index("Path Tracer") < tex.index("SessionMaxxing")
    assert tex.index(r"\item Second \textbf{bold}") < tex.index(r"\item Third")
    assert "PerfAnno-VSCode" not in tex
    assert r"\section{EXPERIENCE}" not in tex


def test_render_omits_coursework_when_empty_and_includes_when_given(master):
    entry = EntrySelection("sessionmaxxing", ["One"])
    assert "Coursework" not in render_resume(master, selection_of(entry))
    tex = render_resume(master, selection_of(entry, coursework=["Machine Learning", "Web Systems"]))
    assert r"\textit{Coursework}: Machine Learning, Web Systems" in tex


def test_render_replaces_tools_line_and_keeps_rest_of_additional(master):
    tex = render_resume(master, selection_of(EntrySelection("sessionmaxxing", ["One"]), tools=["Rust", "Go"]))
    assert r"\textbf{Tools:} Rust, Go" + "\n" in tex
    assert "PyTorch" not in tex
    assert r"\textbf{Languages:} English (native)" in tex


def test_render_rejects_unknown_entry(master):
    with pytest.raises(KeyError):
        render_resume(master, selection_of(EntrySelection("nope", ["x"])))


def test_violations_flags_pages_and_line_bounds():
    layout = Layout(
        pages=2,
        entry_lines={
            "ok": MIN_ENTRY_LINES,
            "also-ok": MAX_ENTRY_LINES,
            "short": MIN_ENTRY_LINES - 1,
            "long": MAX_ENTRY_LINES + 1,
        },
    )
    found = {v.entry_id: v.message for v in violations(layout)}
    assert set(found) == {None, "short", "long"}
    assert "2 pages" in found[None]


def test_violations_empty_for_compliant_layout():
    assert violations(Layout(pages=1, entry_lines={"a": 3, "b": 6})) == []


def test_measure_counts_wrapped_indented_lines_per_entry(tmp_path):
    margin, indent = 36, 56
    pdf = write_pdf(
        tmp_path / "synthetic.pdf",
        [
            [
                (250, 740, "Jane Doe"),
                (36, 700, "EDUCATION"),
                (margin, 680, "School"),
                (margin, 660, "EXPERIENCE"),
                (margin, 640, "Entry A title"),
                (margin, 626, "Jan 2020"),
                (indent, 610, "first bullet line one"),
                (indent, 596, "first bullet wrapped"),
                (indent, 582, "second bullet"),
                (margin, 560, "Entry B title"),
                (margin, 546, "Feb 2020"),
                (indent, 530, "only bullet"),
            ]
        ],
    )
    selection = Selection({"EXPERIENCE": [EntrySelection("a", ["x", "y"]), EntrySelection("b", ["z"])]})
    layout = measure(pdf, selection)
    assert layout.pages == 1
    assert layout.entry_lines == {"a": 3, "b": 1}


def test_measure_counts_pages(tmp_path):
    pdf = write_pdf(tmp_path / "two.pdf", [[(36, 700, "EDUCATION"), (36, 600, "x")], [(36, 700, "more")]])
    assert measure(pdf, Selection({})).pages == 2


def test_measure_raises_when_block_count_disagrees_with_selection(tmp_path):
    pdf = write_pdf(tmp_path / "one.pdf", [[(36, 700, "EDUCATION"), (36, 680, "Title"), (56, 660, "bullet")]])
    selection = Selection({"EXPERIENCE": [EntrySelection("a", ["x"]), EntrySelection("b", ["y"])]})
    with pytest.raises(ValueError, match="bullet blocks"):
        measure(pdf, selection)


@needs_tex
def test_compile_failure_raises_with_log_excerpt(tmp_path):
    with pytest.raises(LatexCompileError, match="Undefined control sequence"):
        compile_resume(r"\documentclass{article}\begin{document}\nosuchmacro\end{document}", tmp_path, "broken")


@needs_tex
def test_wrapped_bullet_occupies_two_rendered_lines(master, tmp_path):
    one_line = selection_of(EntrySelection("sessionmaxxing", [SHORT_BULLET]))
    two_line = selection_of(EntrySelection("sessionmaxxing", [WRAPPING_BULLET]))
    short_layout = measure(compile_resume(render_resume(master, one_line), tmp_path, "short"), one_line)
    long_layout = measure(compile_resume(render_resume(master, two_line), tmp_path, "long"), two_line)
    assert short_layout.entry_lines == {"sessionmaxxing": 1}
    assert long_layout.entry_lines == {"sessionmaxxing": 2}
    assert long_layout.pages == 1


@needs_tex
def test_measures_each_entry_separately_and_flags_short_entries(master, tmp_path):
    selection = Selection(
        {
            "EXPERIENCE": [
                EntrySelection("connected-traffic-intelligence", [SHORT_BULLET, SHORT_BULLET, SHORT_BULLET])
            ],
            "PROJECTS": [
                EntrySelection("sessionmaxxing", [WRAPPING_BULLET, SHORT_BULLET]),
                EntrySelection("path-tracer", [SHORT_BULLET]),
            ],
        },
        coursework=["Machine Learning"],
        tools=["Python"],
    )
    layout = measure(compile_resume(render_resume(master, selection), tmp_path, "multi"), selection)
    assert layout.entry_lines == {"connected-traffic-intelligence": 3, "sessionmaxxing": 3, "path-tracer": 1}
    assert [v.entry_id for v in violations(layout)] == ["path-tracer"]


def test_render_keeps_a_custom_tools_label():
    tex = FIXTURE.read_text(encoding="utf-8").replace(r"\textbf{Tools:}", r"\textbf{Tools/Skills:}")
    master = parse_master(tex)
    rendered = render_resume(master, selection_of(EntrySelection("sessionmaxxing", ["One"]), tools=["Docker"]))
    assert r"\textbf{Tools/Skills:} Docker" + "\n" in rendered
