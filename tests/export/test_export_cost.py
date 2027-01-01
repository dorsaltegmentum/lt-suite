# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The export loads PDF packages only for PDFs and reports only the PDFs it built."""
from __future__ import annotations

import json
import subprocess
import sys

from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "lt-module-export" / "scripts"


def test_page_export_loads_no_pdf_package():
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import export_module as m; "
            "loaded = {'reportlab', 'PIL', 'fontTools', 'pypdfium2'} & set(sys.modules); "
            "import pdf_base; assert m.SELF_REFERENCE_TEXT == pdf_base.SELF_REFERENCE_TEXT; "
            "print(sorted(loaded))")
    done = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)],
                          capture_output=True, encoding="utf-8", check=True)
    assert done.stdout.strip() == "[]"


def test_report_omits_a_pdf_left_by_an_earlier_export(
        run, make_config, fixtures, tmp_path, monkeypatch):
    import module_pdf

    out = tmp_path / "out"
    stale, fresh = out / "pdf" / "old title.pdf", out / "pdf" / "new title.pdf"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")

    def build(page, folder, cfg, assets):
        fresh.write_bytes(b"new")
        (folder / ".build.json").write_text(
            json.dumps({"tol-bright": {"path": str(fresh)}}), encoding="utf-8", newline="\n")
        return 0

    monkeypatch.setattr(module_pdf, "build_pdfs", build)
    rc, stdout, err = run(
        "--config", make_config(), "--module", fixtures / "modules" / "module-c1-r102.json",
        "--out-dir", out, "--pdf", "--overwrite", "--json")
    assert rc == 0, err
    report = json.loads(stdout)
    assert report["pdf"]["files"] == [str(fresh)]
    assert str(stale) not in report["wrote"]


def test_symbol_font_coverage_reads_each_font_once(monkeypatch):
    import pdf_base
    from ltcore import fonts

    reads = []
    monkeypatch.setattr(fonts, "resolve", lambda *a, **kw: "symbols.ttf")
    monkeypatch.setattr(fonts, "pdf_embeddable", lambda path: (True, ""))
    monkeypatch.setattr(pdf_base, "_readable", lambda path: True)
    monkeypatch.setattr(pdf_base, "_cmap", lambda path: reads.append(path) or {ord(c) for c in "→⚠●"})
    assert pdf_base.find_symbol_font(set("→⚠●")) == "symbols.ttf"
    assert reads == ["symbols.ttf"]
