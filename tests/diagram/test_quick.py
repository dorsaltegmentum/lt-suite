# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The quick route: one text file in, one A4 figure out (engine/quick.py)."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from diagram_testkit import ENGINE

sys.path.insert(0, str(ENGINE))
import quick  # noqa: E402

SKILL = ENGINE.parent
TOY = SKILL / "examples" / "quick-toy.txt"
PLAYWRIGHT = Path("/opt/pw-browsers/chromium")
BROWSER = str(PLAYWRIGHT) if PLAYWRIGHT.exists() else quick.find_browser()
needs_browser = pytest.mark.skipif(not BROWSER, reason="needs Chrome, Edge or Chromium")
SMALL = """title: T
source: notes
[a] FIRST
x: Cause of it | risk
[b] SECOND
y: Finding | sign
x -> y
"""


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(text, *flags) -> (exit code, printed text); the case is tmp_path/case.txt."""
    if BROWSER:
        monkeypatch.setattr(quick, "find_browser", lambda: BROWSER)

    def go(text, *flags):
        (tmp_path / "case.txt").write_text(text, encoding="utf-8", newline="\n")
        code = quick.main([str(tmp_path / "case.txt"), *flags])
        return code, capsys.readouterr().out
    return go


def made(folder):
    return sorted(p.name for p in folder.iterdir() if p.name != "case.txt")


def test_the_worked_example_uses_the_whole_grammar():
    case, errors = quick.parse(TOY.read_text(encoding="utf-8"))
    boxes = [b for s in case["stages"] for b in s["boxes"]]
    assert errors == [] and len(boxes) == 11 and len(case["arrows"]) == 11
    assert {b["role"] for b in boxes} == set(quick.themes.ROLES)
    assert {a["kind"] for a in case["arrows"]} == set(quick.themes.EDGE_KINDS)
    assert all(b["source"] for b in boxes)


@pytest.mark.parametrize("old, new, line, expected", [
    ("| risk", "| cause", 4, "risk, mech, anat, sign, inv, dx, tx"),
    ("| sign", "| sign loud", 6, "key, urgent, pitfall, high_yield"),
    ("| sign", "| sign pitfall", 6, "= reason"),
    ("x -> y", "x -> z", 7, "no box 'z'"),
    ("x -> y", "x => y", 7, "a -> b"),
    ("x -> y", "x .. y", 7, "anat"),
    ("x -> y", "x -x y", 7, "dx"),
    ("x -> y", "x -> x", 7, "two different boxes"),
    ("x -> y", "x -> y\nx -| y", 8, "line 7"),
    ("y: Finding", "x: Finding", 6, "line 4"),
    ("source: notes\n", "", 3, "= source"),
    ("title: T", "# no title", 1, "title:"),
    ("[b] SECOND", "[b] SECOND\n[c] THIRD", 5, "no box"),
])
def test_an_error_names_the_line_and_what_was_expected(run, tmp_path, old, new, line, expected):
    code, out = run(SMALL.replace(old, new))
    assert code == 2 and made(tmp_path) == []
    assert any(ln.startswith(f"line {line}:") and expected in ln for ln in out.splitlines()), out


def test_the_text_shown_in_the_skill_is_a_valid_case():
    skill = (quick.ENGINE.parent / "SKILL.md").read_text(encoding="utf-8")
    case, errors = quick.parse(re.search(r"```text\n(.*?)```", skill, re.S)[1])
    assert errors == [] and quick.problems(case) == []


@pytest.mark.parametrize("palette", quick.themes.final_palettes())
def test_the_up_and_down_arrows_read_on_every_box(palette):
    theme = quick.themes.THEMES[palette]
    for direction in quick.themes.LAB_MARK:
        colour = quick.lab_colour(direction, theme)
        assert min(quick.themes.contrast(colour, theme["roles"][r][0]) for r in quick.themes.ROLES) >= 4.5


def test_a_finding_without_an_arrow_into_it_is_a_problem():
    case, errors = quick.parse(SMALL.replace("x -> y", "y -> x"))
    assert not errors
    assert [(n, "no arrow" in text) for n, text in quick.problems(case)] == [(6, True)]


def test_no_browser_is_exit_3_and_names_the_full_route(run, tmp_path, monkeypatch):
    monkeypatch.setattr(quick, "find_browser", lambda: None)
    code, out = run(SMALL)
    assert code == 3 and "full-route.md" in out and made(tmp_path) == []


@pytest.mark.skipif(os.name == "nt", reason="uses /bin/false as the browser")
def test_a_browser_that_fails_is_exit_4(run, tmp_path, monkeypatch):
    monkeypatch.setattr(quick, "find_browser", lambda: "/bin/false")
    code, _ = run(SMALL)
    assert code == 4 and made(tmp_path) == []


def test_another_file_of_the_same_name_is_kept(run, tmp_path):
    (tmp_path / "case.pdf").write_text("my notes", encoding="utf-8", newline="\n")
    code, out = run(SMALL)
    assert code == 2 and "--out" in out and (tmp_path / "case.pdf").read_text(encoding="utf-8") == "my notes"


def test_the_page_policy_allows_no_network_and_escapes_the_text():
    page = quick.layout_page({"title": "</script><script>alert(1)</script>"})
    assert "default-src 'none'" in page and "http" not in page.split("<script", 1)[0].replace("http-equiv", "")
    assert "alert(1)</script>" not in page


def test_the_bundled_elkjs_is_the_published_file():
    digest = hashlib.sha256((ENGINE / "elk.bundled.js").read_bytes()).hexdigest()
    assert digest == "f17e0d78eb2b7262907c4503376399f75a4c6e78cfbc6ad677c94a3def5cd54c"


@needs_browser
def test_the_worked_example_is_drawn_on_one_page(run, tmp_path):
    code, out = run(TOY.read_text(encoding="utf-8"))
    assert code == 0, out
    assert made(tmp_path) == ["case.pdf", "case.png", "case.svg"] and len(out.encode()) <= 600
    assert "0 crossings" in out and float(re.search(r"([\d.]+) pt", out)[1]) >= 7
    svg = (tmp_path / "case.svg").read_text(encoding="utf-8")
    words = "".join(ElementTree.fromstring(svg).itertext())
    for word in quick.themes.ROLE_NAME.values():
        assert word in words, word
    assert svg.count('class="box"') == 11 and svg.count('class="arrow ') == 9
    assert svg.count('class="act inh"') == 3, "the two drugs on the step they act on, and the key"
    assert svg.count('stroke-dasharray="6 3.5"') == 3, "the normal function, its key entry and the rejected diagnosis"
    assert re.findall(rb"/Count (\d+)", (tmp_path / "case.pdf").read_bytes()) == [b"1"]
    assert (tmp_path / "case.png").read_bytes()[:4] == b"\x89PNG"
    assert run(TOY.read_text(encoding="utf-8"))[0] == 0, "a second run replaces its own files"


@needs_browser
def test_the_reason_of_a_flag_is_printed_in_its_box(run, tmp_path):
    code, out = run(SMALL.replace("Finding | sign", "Finding | sign pitfall = looks like something else"))
    assert code == 0, out
    svg = ElementTree.fromstring((tmp_path / "case.svg").read_text(encoding="utf-8"))
    words = " ".join(t.text for t in svg.iter("{http://www.w3.org/2000/svg}text"))
    assert "looks like something else" in words and "notes" not in words
    assert "Source: notes" in "".join(svg.itertext())


@pytest.mark.parametrize("pt, code", [(6.96, 0), (6.94, 1)])
def test_the_size_limit_agrees_with_the_printed_size(run, monkeypatch, pt, code):
    monkeypatch.setattr(quick, "find_browser", lambda: "a browser")
    monkeypatch.setattr(quick, "draw", lambda *_: {"pt": pt, "page": "portrait", "crossings": 0, "hits": []})
    got, out = run(SMALL, "--check")
    assert got == code and ("smallest text 7.0 pt" in out) == (code == 0), out


PANEL = re.compile(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([-\d.]+)" height="([-\d.]+)" rx="10"')


@needs_browser
def test_the_treatments_stand_last_and_panels_share_their_edges(run, tmp_path):
    assert run(TOY.read_text(encoding="utf-8"))[0] == 0
    panels = [tuple(map(float, m)) for m in PANEL.findall((tmp_path / "case.svg").read_text(encoding="utf-8"))][:4]
    first, last = panels[:3], panels[3]
    assert len({(y, h) for _, y, _, h in first}) == 1, "one top and one bottom"
    assert last[0] >= max(x + w for x, _, w, _ in first) or last[1] >= first[0][1] + first[0][3]


@needs_browser
def test_a_drug_in_a_mixed_stage_or_joined_to_a_drug_keeps_its_line(run, tmp_path):
    case = ("title: T\nsource: s\n[a] A\nm: Step one | mech\nd: Drug one | tx\n[b] B\nf: Finding one | sign\n"
            "m -> f\nd -| m\n")
    assert run(case)[0] == 0
    assert (tmp_path / "case.svg").read_text(encoding="utf-8").count('class="arrow inh"') == 1
    two = ("title: T\nsource: s\n[a] A\nm: Step one | mech\nf: Finding one | sign\n[b] B\nd: Drug one | tx\ne: Drug two | tx\n"
           "m -> f\nd -| m\ne -> d\n")
    assert run(two)[0] == 0
    assert (tmp_path / "case.svg").read_text(encoding="utf-8").count('class="act') == 0


@needs_browser
def test_the_key_says_what_a_step_does_to_a_drug(run, tmp_path):
    case = ("title: T\nsource: s\n[a] A\nm: Step one | mech\nf: Finding one | sign\n[b] B\nd: Drug one | tx\n"
            "m -> f\nd -| m\nf -| d\n")
    assert run(case)[0] == 0
    svg = (tmp_path / "case.svg").read_text(encoding="utf-8")
    assert "Blocks or reduces this treatment" in svg and "Leads to this treatment" not in svg


@needs_browser
def test_arrow_heads_on_one_box_stay_apart(run, tmp_path):
    findings = "".join(f"f{i}: Finding {i} | inv\n" for i in range(8))
    arrows = "".join(f"m -> f{i}\nf{i} -> d\n" for i in range(8))
    code, out = run(f"title: T\nsource: s\n[a] A\nm: Step | mech\n[b] B\n{findings}[c] C\nd: The one | dx\n{arrows}")
    assert code == 0, out
    svg = (tmp_path / "case.svg").read_text(encoding="utf-8")
    heads = [tuple(map(float, m)) for m in re.findall(r'L([-\d.]+) ([-\d.]+)L[-\d. ]+z" fill', svg)]
    gaps = [abs(a[0] - b[0]) + abs(a[1] - b[1]) for i, a in enumerate(heads) for b in heads[i + 1:]]
    assert len(heads) == 17 and min(gaps) >= 12


@needs_browser
def test_a_long_title_word_is_not_cut(run, tmp_path):
    word = "Pseudopseudohypoparathyreoidismusforschung"
    assert run(f"title: {word}\nsource: s\n[a] A\nm: Step | mech\nf: Finding | sign\nm -> f\n")[0] == 0
    svg = (tmp_path / "case.svg").read_text(encoding="utf-8")
    assert float(re.search(r'viewBox="-2 -2 ([\d.]+)', svg)[1]) >= float(re.search(rf'textLength="([\d.]+)"[^>]*>{word}', svg)[1])


@needs_browser
def test_a_folder_that_cannot_be_written_is_exit_2(run, tmp_path):
    (tmp_path / "taken").write_text("x", encoding="utf-8", newline="\n")
    code, out = run(TOY.read_text(encoding="utf-8"), "--out", str(tmp_path / "taken"))
    assert code == 2 and "--out" in out and "Traceback" not in out


def test_the_reason_of_a_flag_is_not_its_source():
    text = "title: T\n[a] A\nm: Step | mech = notes\nd: Gout | dx pitfall = looks alike\nm -> d\n"
    assert [e for e in quick.parse(text)[1] if e.startswith("line 4: no source")]
    case, errors = quick.parse("source: notes\n" + text)
    assert not errors and case["stages"][0]["boxes"][1]["source"] == "notes"


def test_a_diagnosis_joined_to_a_drug_that_has_its_target_is_a_problem():
    case, errors = quick.parse(SMALL + "d: Disease | dx\nt: Drug | tx\nr: Rest | tx\ny -> d\nt -| x\nd -> t\nd -> r\n")
    assert errors == []
    assert [text for _, text in quick.problems(case)] == ["t already points at the step it acts on; delete this arrow"]


@needs_browser
def test_markup_in_the_text_is_drawn_as_text(run, tmp_path):
    code, out = run(SMALL.replace("Cause of it", "K < 3 & <script>alert(1)</script>"))
    assert code == 0, out
    root = ElementTree.parse(tmp_path / "case.svg").getroot()
    assert not [e for e in root.iter() if e.tag.endswith("script")]
    assert "<script>" in "".join(root.itertext()).replace(" ", "")


@needs_browser
def test_a_case_too_big_for_a4_names_where_to_split_and_check_writes_nothing(run, tmp_path):
    stages = "".join(f"[s{s}] STAGE {s}\n" + "".join(
        f"b{s}x{i}: A long label that says what happens in step {i} | mech\n" for i in range(20)) for s in range(4))
    arrows = "".join(f"b{s}x{i} -> b{s + 1}x{i}\n" for s in range(3) for i in range(20))
    code, out = run(f"title: Big\nsource: notes\n{stages}{arrows}", "--check")
    assert code == 1 and made(tmp_path) == [] and len(out.encode()) <= 600
    assert re.search(r"[\d.]+ pt.*split the case after stage 2", out, re.S), out


def test_it_runs_without_any_installed_package(tmp_path):
    (tmp_path / "case.txt").write_text("nothing\n", encoding="utf-8", newline="\n")
    r = subprocess.run([sys.executable, "-S", str(ENGINE / "quick.py"), str(tmp_path / "case.txt")],
                       capture_output=True, encoding="utf-8", text=True, timeout=60)
    assert r.returncode == 2 and "line 1:" in r.stdout, r.stderr
