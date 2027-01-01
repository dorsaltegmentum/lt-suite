# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise PDF rendering, configurable stamps, metadata stripping and visual checks."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


@pytest.fixture
def pdf_modules(need_fonts):
    import module_pdf
    import pdf_base
    return module_pdf, pdf_base


def metadata(path):
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(path) as doc:
        return doc.get_metadata_dict()


def test_template_author_defaults_to_empty(pdf_modules, make_config, tmp_path):
    from ltcore import config
    from reportlab.platypus import Paragraph
    _, base = pdf_modules
    cfg = config.load(make_config())
    base.register_fonts(cfg=cfg)
    path = tmp_path / "template.pdf"
    base.Doc(str(path), base.LIGHT, "Template").build([
        Paragraph("One fictional mechanism.", base.styles(base.LIGHT)["item"])])
    assert metadata(path)["Author"] == ""


def test_every_pdf_text_colour_reaches_45_contrast(pdf_modules, make_config):
    from ltcore import config
    _, base = pdf_modules
    cfg = config.load(make_config(style={"palettes": ["tol-medium-contrast", "catppuccin-frappe"],
                                         "print_palette": "tol-medium-contrast"}))
    for _, _, theme in base.pdf_themes(cfg)[0]:
        for colour in ("text", "sub", "over", "blue", "mauve", "peach", "green", "yellow", "red"):
            for ground in ("base", "mantle"):
                assert base.contrast(theme[colour], theme[ground]) >= 4.5, (colour, ground, theme)


def test_fixture_page_smoke_cleans_metadata_and_preserves_render(
        pdf_modules, page_dir, make_config, tmp_path):
    from ltcore import config
    render, _ = pdf_modules
    cfg = config.load(make_config())
    out = tmp_path / "pdf"
    assert render.build_pdfs(page_dir / "page.md", out, cfg) == 0
    built = json.loads((out / ".build.json").read_text(encoding="utf-8"))
    assert built
    qc = json.loads((out / ".qc.json").read_text(encoding="utf-8"))
    for name, row in built.items():
        path = Path(row["path"])
        assert row["pages"] == qc[name]["pages"] == 1
        assert not qc[name]["bad"] and not qc[name]["missing"]
        assert metadata(path).get("Author", "") == ""
        assert metadata(path).get("Subject", "") == ""
        assert b"/Metadata" not in path.read_bytes()
    assert all(row["status"] in {"cleaned", "unchanged"}
               for row in json.loads((out / ".final.json").read_text(encoding="utf-8")))


def test_custom_namespace_and_stamp_reach_qc(pdf_modules, page_dir, make_config, tmp_path):
    from ltcore import config
    render, _ = pdf_modules
    page = page_dir / "page.md"
    page.write_text(page.read_text(encoding="utf-8").replace("Lt/", "Study/").replace("lt-module::", "worked-module::"), encoding="utf-8", newline="\n")
    cfg = config.load(make_config(notes={"page_namespace": "Study", "stamp_property": "worked-module"},
                                  pdf={"author": "Synthetic author"}))
    out = tmp_path / "draft"
    assert render.build_pdfs(page, out, cfg, final=False) == 0
    for path in out.glob("*.pdf"):
        info = metadata(path)
        assert info["Author"] == "Synthetic author"
        assert info["Title"].startswith("1.1 Demo")
        assert "c1-r101" in info["Subject"]


def test_final_pass_removes_seeded_info_and_xmp(pdf_modules, make_config, tmp_path):
    from ltcore import config
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase.pdfdoc import PDFDictionary, PDFName, PDFStream
    render, _ = pdf_modules
    path = tmp_path / "seeded.pdf"
    canvas = Canvas(str(path))
    canvas.setAuthor("Synthetic author")
    packet = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><synthetic>private marker</synthetic></x:xmpmeta>'
    stream = PDFStream(PDFDictionary({"Type": PDFName("Metadata"), "Subtype": PDFName("XML")}), packet)
    canvas._doc.Catalog.Metadata = canvas._doc.Reference(stream)
    canvas.drawString(72, 720, "Fictional pathway")
    canvas.showPage()
    canvas.save()
    assert b"/Metadata" in path.read_bytes()
    before = render._pages_and_renders(path.read_bytes())
    cfg = config.load(make_config())
    assert render.finalise({"demo": {"path": str(path)}}, tmp_path, cfg)
    assert metadata(path).get("Author", "") == ""
    assert b"/Metadata" not in path.read_bytes()
    assert b"private marker" not in path.read_bytes()
    assert render._same_render(before, render._pages_and_renders(path.read_bytes()))


@pytest.mark.parametrize("change", ["pixels", "pages"])
def test_final_pass_rejects_changed_pdf(pdf_modules, make_config, tmp_path, monkeypatch, change):
    from ltcore import cleaners, config
    from reportlab.pdfgen.canvas import Canvas
    render, _ = pdf_modules
    path = tmp_path / "changed.pdf"

    def write(text, extra=False):
        canvas = Canvas(str(path))
        canvas.drawString(72, 720, text)
        canvas.showPage()
        if extra:
            canvas.drawString(72, 720, "Extra page")
            canvas.showPage()
        canvas.save()

    write("Original content")

    def changed(*args, **kwargs):
        write("Changed content" if change == "pixels" else "Original content", change == "pages")
        return [cleaners.Result("synthetic", "pdf", str(path), "cleaned")]

    monkeypatch.setattr(cleaners, "finalize", changed)
    cfg = config.load(make_config())
    assert not render.finalise({"demo": {"path": str(path)}}, tmp_path, cfg)
    assert any(row["step"] == "verify" for row in json.loads((tmp_path / ".final.json").read_text(encoding="utf-8")))


def test_pdf_output_cannot_write_into_course_or_graph(pdf_modules, page_dir, make_config, tmp_path):
    from ltcore import config
    render, _ = pdf_modules
    for key in ("curriculum", "notes"):
        root = tmp_path / key
        cfg = config.load(make_config(**{key: {"root" if key == "curriculum" else "graph_path": str(root)}}))
        assert render.build_pdfs(page_dir / "page.md", root / "pdf", cfg) == 1
        assert not root.exists()


def test_tables_provenance_and_todos_survive_pdf_qc(pdf_modules, page_dir, make_config, tmp_path):
    from ltcore import config
    render, _ = pdf_modules
    page = page_dir / "page.md"
    page.write_text((Path(__file__).parent / "data" / "page.md").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    cfg = config.load(make_config())
    assert render.build_pdfs(page, tmp_path / "tables", cfg, final=False) == 0


def test_pdf_hooks_run_in_order_and_other_stages_are_ignored(pdf_modules, make_config, tmp_path):
    from ltcore import config
    from reportlab.pdfgen.canvas import Canvas
    render, _ = pdf_modules
    path = tmp_path / "hooks.pdf"
    canvas = Canvas(str(path))
    canvas.drawString(72, 720, "Stable content")
    canvas.showPage()
    canvas.save()
    marker = tmp_path / "order.txt"
    cfg_path = make_config()
    with cfg_path.open("a", encoding="utf-8", newline="\n") as stream:
        for name, stage in (("first", "pdf"), ("ignored", "diagram"), ("last", "pdf")):
            code = ("from pathlib import Path; import sys; "
                    "p=Path(sys.argv[2]); p.write_text((p.read_text(encoding='utf-8') if p.exists() else '')+sys.argv[3], encoding='utf-8', newline='\\n')")
            argv = [sys.executable, "-c", code, "{pdf}" if stage == "pdf" else "{in}", str(marker), name]
            if stage == "diagram":
                argv.append("{out}")
            stream.write("\n[[text_cleaners]]\nname = " + json.dumps(name)
                         + "\nstage = " + json.dumps(stage)
                         + "\nargv = " + json.dumps(argv) + "\ntimeout_s = 20\n")
    cfg = config.load(cfg_path)
    assert render.finalise({"demo": {"path": str(path)}}, tmp_path, cfg)
    assert marker.read_text(encoding="utf-8") == "firstlast"
    rows = json.loads((tmp_path / ".final.json").read_text(encoding="utf-8"))
    assert [row["step"] for row in rows][:2] == ["first", "last"]


def test_full_schema_fill_review_passes_continuation_qc(run, make_config, tmp_path, need_fonts):
    examples = Path(__file__).resolve().parents[1] / "fixtures" / "examples"
    cfg = make_config(export__outputs={"pdf": True})
    rc, out, err = run("--config", cfg, "--week", "1.1", "--module", examples / "module.example.json",
                       "--answers", examples / "answers.example.json",
                       "--fill-report", examples / "fill-report.example.json",
                       "--out", tmp_path / "full-review", "--json")
    assert rc == 0, err
    result = json.loads(out)
    assert result["pdf"]["passed"]


def without_pdf_tools(monkeypatch):
    """Hide every optional PDF tool: what a host with requirements.txt alone has."""
    from ltcore import cleaners
    real = cleaners._optional
    monkeypatch.setattr(cleaners.shutil, "which", lambda name: None)
    monkeypatch.setattr(cleaners, "_optional", lambda name: real(name) if name == "PIL.Image" else None)


def photo(path, orientation):
    """A JPEG with an Exif artist, a GPS position, a comment and a second image after its end."""
    import io
    from PIL import Image
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x013B] = "MARKER-artist"
    exif.get_ifd(0x8825).update({1: "S", 2: (33.0, 53.0, 20.0)})
    image = Image.effect_noise((600, 450), 60).convert("RGB")
    image.paste((255, 0, 0), (0, 0, 300, 225))
    main = io.BytesIO()
    image.save(main, "JPEG", exif=exif, comment=b"MARKER-comment")
    path.write_bytes(main.getvalue() * 2)


@pytest.mark.parametrize("orientation", [1, 6])
def test_photo_is_upright_and_loses_its_metadata_without_pdf_tools(
        pdf_modules, page_dir, make_config, tmp_path, monkeypatch, orientation):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    from ltcore import config
    render, _ = pdf_modules
    without_pdf_tools(monkeypatch)
    photo(page_dir / "assets" / "photo.jpg", orientation)
    page = page_dir / "page.md"
    page.write_text("title:: Lt/1.1 Demo\ntype:: x\n\n- # Page 1\n\t- ## Q1\n"
                    "\t\t- ![Photo](../assets/photo.jpg)\n", encoding="utf-8", newline="\n")
    out = tmp_path / "pdf"
    assert render.build_pdfs(page, out, config.load(make_config())) == 0
    pdfs = list(out.glob("*.pdf"))
    assert pdfs
    for path in pdfs:
        assert b"/Info" not in path.read_bytes() and not any(metadata(path).values())
        with pdfium.PdfDocument(path) as doc:
            image, = doc[0].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE])
            data = bytes(image.get_data(decode_simple=True))
            pixels = image.get_bitmap().to_pil().convert("RGB")
        assert data[:2] == b"\xff\xd8" and b"MARKER" not in data and b"Exif" not in data
        w, h = pixels.size
        assert (w > h) == (orientation == 1)
        # Orientation 6 stores the scene turned; its red corner belongs at the top right.
        r, g, b = pixels.getpixel((w // 4 if orientation == 1 else 3 * w // 4, h // 4))
        assert r > 200 and g < 60 and b < 60


def test_long_title_is_cut_in_the_footer(pdf_modules, page_dir, make_config, tmp_path):
    import module_pdf_qc
    import pypdfium2 as pdfium
    from ltcore import config
    render, _ = pdf_modules
    title = ("1.1 " + "Integrated cardiovascular and respiratory physiology in exercise " * 4).strip()
    page = page_dir / "page.md"
    page.write_text(f"title:: Lt/{title}\ntype:: x\n\n- # Page 1\n\t- ## Q1\n"
                    "\t\t- A plain answer.\n", encoding="utf-8", newline="\n")
    out = tmp_path / "pdf"
    assert render.build_pdfs(page, out, config.load(make_config()), final=False) == 0
    with pdfium.PdfDocument(next(out.glob("*.pdf"))) as doc:
        foot = module_pdf_qc.page_texts(doc)[0][1]
    assert "1.1 Integrated cardiovascular" in foot and "…" in foot


@pytest.mark.parametrize("head, front", [
    ("title:: Lt/1.1 Demo\n", ""),
    ("type:: x\n", ""),
    ("title:: Lt/1.1 Demo\ntype:: x\n",
     "- My own note\n\t- a kept child\n- Source: a fictional page\n"),
], ids=["no-type", "no-title", "front-note-with-child"])
def test_edited_graph_page_still_builds(pdf_modules, page_dir, make_config, tmp_path, head, front):
    import pypdfium2 as pdfium
    from ltcore import config
    render, _ = pdf_modules
    page = page_dir / "Lt___1.1 Demo.md"
    page.write_text(head + "\n" + front + "- # Page 1\n\t- ## Q1\n\t\t- A plain answer.\n",
                    encoding="utf-8", newline="\n")
    out = tmp_path / "pdf"
    assert render.build_pdfs(page, out, config.load(make_config()), final=False) == 0
    path = next(out.glob("*.pdf"))
    assert path.name.startswith("1.1 Demo (")
    with pdfium.PdfDocument(path) as doc:
        text = doc[0].get_textpage().get_text_bounded()
    kept = ["My own note", "a kept child", "Source: a fictional page"] if front else []
    assert all(want in text for want in ["A plain answer.", *kept])


def test_no_qc_without_draft_is_a_usage_error(pdf_modules, make_config, tmp_path, monkeypatch, capsys):
    render, _ = pdf_modules
    monkeypatch.setattr(sys, "argv", ["module_pdf.py", str(tmp_path / "x.md"), "--out", str(tmp_path / "y"),
                                      "--no-qc", "--config", str(make_config())])
    assert render.main() == 3
    assert "add --draft" in capsys.readouterr().err
