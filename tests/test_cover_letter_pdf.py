"""Cover-letter PDFs are laid out as a letter, one paragraph per block, not through the resume template."""

import re
from html.parser import HTMLParser

from applypilot.scoring import cover_letter as cl
from applypilot.scoring import pdf

GREETING = "Dear Hiring Manager,"
PARAGRAPHS = [
    "I built a streaming pipeline that moved sensor data from 40 rigs into one store.",
    "At Acme I cut build times from 20 minutes to 4 by caching the toolchain & tests.",
    "Your team ships flight software <in Rust>, which is the stack I used for the rig.",
]
SIGN_OFF = "Jane Doe"
LETTER = "\n\n".join([GREETING, *PARAGRAPHS, SIGN_OFF])

PROFILE = {"personal": {"full_name": "Jane Doe", "preferred_name": "Jane"}}
JOB = {
    "url": "https://example.com/job/1",
    "title": "Software Engineer",
    "site": "greenhouse",
    "company": "Acme",
    "full_description": "Acme builds flight software.",
}


class _Paragraphs(HTMLParser):
    """Collects the text of each <p> and every class attribute seen."""

    def __init__(self):
        super().__init__()
        self.paragraphs: list[str] = []
        self.classes: list[str] = []
        self._in_p = False

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "class":
                self.classes.append(value)
        if tag == "p":
            self._in_p = True
            self.paragraphs.append("")

    def handle_endtag(self, tag):
        if tag == "p":
            self._in_p = False

    def handle_data(self, data):
        if self._in_p:
            self.paragraphs[-1] += data


def _parse(html: str) -> _Paragraphs:
    parser = _Paragraphs()
    parser.feed(html)
    return parser


def test_letter_html_has_one_paragraph_per_letter_paragraph_in_order():
    parsed = _parse(pdf.build_letter_html(LETTER))
    assert parsed.paragraphs == [GREETING, *PARAGRAPHS, SIGN_OFF]


def test_letter_html_has_no_resume_header_or_centered_text():
    html = pdf.build_letter_html(LETTER)
    parsed = _parse(html)
    assert "name" not in parsed.classes
    assert "title" not in parsed.classes
    assert not re.search(r"text-align:\s*center", html)


def test_cover_one_job_renders_the_letter_layout_to_pdf(monkeypatch, tmp_path):
    rendered: list[str] = []

    def fake_render_pdf(html, output_path, metadata=None):
        rendered.append(html)
        open(output_path, "wb").close()

    monkeypatch.setattr(pdf, "render_pdf", fake_render_pdf)
    monkeypatch.setattr(cl, "COVER_LETTER_DIR", tmp_path)
    monkeypatch.setattr(
        cl, "generate_cover_letter",
        lambda *a, **kw: (LETTER, {"passed": True, "errors": [], "warnings": []}),
    )

    result = cl._cover_one_job(JOB, "RESUME", PROFILE)

    assert result["pdf_path"].endswith("_CL.pdf")
    assert _parse(rendered[0]).paragraphs == [GREETING, *PARAGRAPHS, SIGN_OFF]


def test_cover_letter_of_an_accented_title_shares_the_resume_file_prefix(monkeypatch, tmp_path):
    from applypilot.scoring.tailor import _file_prefix

    monkeypatch.setattr(pdf, "render_pdf", lambda html, output_path, metadata=None: open(output_path, "wb").close())
    monkeypatch.setattr(cl, "COVER_LETTER_DIR", tmp_path)
    monkeypatch.setattr(
        cl, "generate_cover_letter",
        lambda *a, **kw: (LETTER, {"passed": True, "errors": [], "warnings": []}),
    )
    job = {**JOB, "title": "Développeur Backend"}

    result = cl._cover_one_job(job, "RESUME", PROFILE)

    assert result["pdf_path"] == str(tmp_path / f"{_file_prefix(job, PROFILE)}_CL.pdf")
    assert result["pdf_path"].isascii()
