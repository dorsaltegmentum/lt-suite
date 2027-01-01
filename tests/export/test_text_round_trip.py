# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answer text survives the Markdown page and the PDF character for character.

``export_module.literal`` escapes the text and ``pdf_base.spans`` reads it back. The page
stays one outline block per segment, and QC tells text that holds a marker from Markdown
that the renderer failed to apply.
"""
from __future__ import annotations

import html
import json
import re

import pytest


HOSTILE = [
    "Abacavir needs HLA-B*57:01 testing and allopurinol needs HLA-B*58:01 testing.",
    "CYP2D6*4/*4 and *2A", "**not bold** and *not italic*", "*", "**", "a * b * c",
    "Platelets 50 x 10^9/L", "INR <0.5", "p<b>0.05</b>", "AT&T, &lt; and &copy 5",
    "a_b_c and __init__ and _x_", "2**n and 3**m", "[[1, 2]", "[[1, 2], [3, 4]]",
    "[[Tessin]]", "[x](https://example.invalid/a)", "![x](../assets/a.png)",
    "key:: value", "lt-module:: c9-r999", "std::vector", "DNA is read 5` to 3 prime", "`code`",
    "# heading", "## heading", "#tag", "- item", "---", "+ item", "> quote", "| a | b |",
    "1. first", "C:\\new\\*", "ends in a backslash \\", "\\alpha \\* \\\\",
    "a\n- b\nlt-run:: c\n\n# d\n| e | f |\n---",
]
LEAK = re.compile("[\x0b\x0c\x85\u2028]")


def squash(text):
    return re.sub(r"\s+", "", text)


@pytest.mark.parametrize("text", HOSTILE)
@pytest.mark.parametrize("wrap", ["{}", "**{}**", "*{}*", "{} (this module, page 2)"])
def test_escaped_text_reads_back_exactly(export_module, need_fonts, text, wrap):
    import module_pdf
    import pdf_base

    for line, source in zip(export_module.literal(text).split("\n"), text.split("\n")):
        shown = wrap.replace("{}", line) if line else ""
        want = wrap.strip("*").replace("{}", source) if line else ""
        assert module_pdf.plain(shown) == want
        markup = module_pdf._mk(shown, pdf_base.LIGHT)
        assert html.unescape(re.sub(r"<[^>]*>", "", markup)) == want
        assert ("<b>" in markup) == (wrap[:2] == "**" and bool(line))


def test_markdown_still_renders_and_word_internal_asterisks_do_not(need_fonts):
    import pdf_base as B

    assert B.to_pdf_markup("**a `b` c** and *d*", B.LIGHT).count("<") == 6
    assert B.plain("**a `b` c** and *d*, (**e**)") == "a b c and d, (e)"
    for text in ("HLA-B*57:01 and HLA-B*58:01", "2**n and 3**m", "5 * 4 * 3"):
        assert B.plain(text) == B.to_pdf_markup(text, B.LIGHT) == text


@pytest.fixture
def export_segments(run, fixtures, tmp_path, make_config):
    """Export c1-r101 with the given texts as the segments of its first drafted item."""
    def go(texts, *extra, **outputs):
        answers = json.loads((fixtures / "answers" / "answers-c1-r101.json").read_text(encoding="utf-8"))
        answers["source_module"]["path"] = str(fixtures / "modules" / "module-c1-r101.json")
        item = next(a for a in answers["items"] if a["status"] == "drafted" and a["segments"])
        model = next(s for s in item["segments"] if s["kind"] != "connective")
        # The filler keeps the untagged connective under the validator's 25 percent cap.
        item["segments"] = [dict(model, text=text) for text in [*texts, "Cited filler. " * 20]]
        item["segments"].append({"kind": "connective", "text": texts[-1]})
        path = tmp_path / "answers" / "answers-c1-r101.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(answers), encoding="utf-8", newline="\n")
        rc, out, err = run("--config", make_config(export__outputs={"pdf": False, **outputs}),
                           "--module", fixtures / "modules" / "module-c1-r101.json",
                           "--media-dir", fixtures / "media", "--out-dir", tmp_path / "out",
                           "--answers", path, *extra)
        return rc, out + err, tmp_path / "out"
    return go


def outline_shape(page):
    return [re.match(r"\t*-?", line)[0] for line in page.split("\n") if not line.startswith("\t\t")]


def test_a_line_break_in_an_answer_adds_no_block_or_property(export_segments):
    rc, log, out = export_segments(["plain"])
    assert rc == 0, log
    plain = (out / "module-page.md").read_text(encoding="utf-8")
    rc, log, out = export_segments(["a\n- b\nlt-run:: c\x0b# d\u2028- e"], "--overwrite")
    assert rc == 0, log
    page = (out / "module-page.md").read_text(encoding="utf-8")
    assert outline_shape(page) == outline_shape(plain)
    assert not LEAK.search(page)
    assert page.count("\t\t- ") == plain.count("\t\t- ")
    assert r"		  lt-run:\: c" in page.split("\n")


def test_hostile_answers_reach_the_pdf_unchanged(export_segments, need_fonts):
    import pypdfium2 as pdfium

    rc, log, out = export_segments(HOSTILE, pdf=True)
    assert rc == 0, log
    pdfs = sorted(out.rglob("*.pdf"))
    assert pdfs
    for path in pdfs:
        with pdfium.PdfDocument(path) as pdf:
            text = squash("".join(page.get_textpage().get_text_bounded() for page in pdf))
        for want in HOSTILE:
            for line in want.split("\n"):
                assert squash(line) in text, line


def test_a_hostile_table_cell_stays_on_its_line(export_module):
    lines = export_module.render_table_cells(
        {"table_cells": [{"row": 1, "col": 0, "text": "HLA-B*57:01\n- b"}]},
        {"constraints": {"rows": 2, "column_headers": ["2**n"]}})
    assert lines[1] == r"**row 2 · 2\*\*n** — HLA-B\*57:01 - b"


def test_an_escaped_page_name_still_links(export_module):
    link = export_module.build_autolinker({"HLA-B*57:01": None})
    assert link(export_module.literal("Test HLA-B*57:01 first."), set()) == (
        "Test [[HLA-B*57:01]] first.", ["HLA-B*57:01"])


@pytest.fixture
def build_page(tmp_path, make_config, need_fonts, capsys):
    """Build one drafted page and return (exit code, output, QC report)."""
    def go(body):
        import module_pdf
        from ltcore import config

        page = tmp_path / "page.md"
        page.write_text("title:: Lt/2**n and 5` [[1, 2]\ntype:: **Lt Module Output**\n"
                        "lt-module:: c1-r101\n\n- # Page 1\n\t- ## Q1\n" + body,
                        encoding="utf-8", newline="\n")
        cfg = config.load(make_config(style={"palettes": ["tol-bright"]}))
        rc = module_pdf.build_pdfs(page, tmp_path / "pdf", cfg, final=False)
        report = json.loads((tmp_path / "pdf" / ".qc.json").read_text(encoding="utf-8"))
        return rc, capsys.readouterr().out, report["tol-bright"]
    return go


def test_qc_fails_a_marker_the_renderer_left_in(build_page, monkeypatch):
    import module_pdf

    body = "\t\t- An escaped 2\\*\\*n stays and **this** is bold.\n"
    assert build_page(body)[0] == 0
    render = module_pdf._mk
    monkeypatch.setattr(module_pdf, "_mk",
                        lambda t, theme: render(t, theme).replace("<b>this</b>", "**this**"))
    rc, _, report = build_page(body)
    assert rc == 1 and report["bad"] == [["literal markdown", "**"]]


def test_short_bullets_before_a_tall_image_pass(build_page, tmp_path):
    from PIL import Image

    (tmp_path / "assets").mkdir()
    Image.new("RGB", (900, 1400), (200, 220, 240)).save(tmp_path / "assets" / "tall.png")
    rc, out, report = build_page("".join(f"\t\t- Short label {i:02d}\n" for i in range(38))
                                 + "\t\t- ![Figure](assets/tall.png)\n")
    assert rc == 0 and report["pages"] == 2 and "full:" not in out, out


def test_a_short_page_before_a_unit_that_cannot_fit_is_a_note(build_page):
    short = "".join(f"\t\t- Short label {i:02d}\n" for i in range(7))
    rc, out, report = build_page(short + "\t\t- " + "One long paragraph. " * 270 + "\n")
    assert rc == 0 and report["thin"] == [], out
    assert "note: page 1 is" in out, out


def test_a_page_cut_short_without_cause_is_thin(build_page, monkeypatch):
    import module_pdf
    from reportlab.platypus import PageBreak

    story = module_pdf.make_story

    def cut(*args):
        flows = story(*args)
        return [*flows[:-1], PageBreak(), flows[-1]]

    monkeypatch.setattr(module_pdf, "make_story", cut)
    rc, _, report = build_page("\t\t- One.\n\t\t- Two.\n")
    assert rc == 1 and report["thin"][0][0] == 1
