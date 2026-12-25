# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""draft.py: a short text spec becomes a case folder; every spec error is reported at once by line."""
import ast
import json

import pytest

import case as C
import draft as D
from diagram_testkit import clean_env, run_engine

SOURCES = "[sources]\ns: Invented example\n"


def spec_text(name):
    return D.PATTERNS[name] + SOURCES


@pytest.mark.parametrize("name", sorted(D.PATTERNS))
def test_pattern_expands_to_a_case_that_needs_only_a_layout(name, tmp_path):
    files = D.expand(D.parse(spec_text(name)))
    assert len(spec_text(name).encode()) < 1024
    for file, text in files.items():
        (tmp_path / file).write_text(text, encoding="utf-8")
    problems = C.Case(tmp_path, need_layout=False, trust=True).preflight()
    assert problems and all(p.startswith("layout.py") for p in problems), problems


def test_every_error_is_reported_with_its_line():
    text = ("subtitle: no title here\n"             # line 1: also the missing title
            "[one] FIRST\n"
            "a: Box A | mech | s\n"
            "a: Box A again | mech | s\n"           # 4
            "b: Box B | wizard | s\n"               # 5
            "c: Box C | mech | nowhere\n"           # 6
            "[edges]\n"
            "a -> ghost\n"                          # 8
            "a => b\n"                              # 9
            "b -| c: blocks\n"
            "[sources]\n"
            "s: Notes | ../outside.md\n")           # 12
    with pytest.raises(D.SpecError) as ex:
        D.parse(text)
    lines = [int(e.split(":")[0].split()[1]) for e in ex.value.errors]
    assert lines == [1, 4, 5, 6, 8, 9, 12], ex.value.errors


def test_arrows_verbs_flags_and_lab_range_reach_content():
    text = ("title: T\n[one] FIRST\na: Low X | mech key | s\nb: S 48 µmol/L (normal 2–10) | inv urgent | s\n"
            "[treatments] CARE\nt: Drug | | s\n[edges]\na -> b: raises\nt -| a: blocks\n" + SOURCES)
    content = D.expand(D.parse(text))["content.py"]
    assert "e('a', 'b', 'stim', 'raises')" in content
    assert "e('t', 'a', 'inh', 'blocks')" in content
    assert "n('t', 'tx', 'Drug', 'treatments')" in content
    assert "'value': 48, 'lo': 2, 'hi': 10" in content and "flags=('urgent',)" in content


def test_spec_text_stays_data():
    evil = "'); __import__('os').abort() # \\ \"\"\" {x}"
    text = f"title: {evil}\nlede: <script>{evil}\n[one] {evil}\na: {evil} | mech | s\nb: B | sign | s\n" \
           f"[edges]\na -> b: {evil}\n[notes]\none: {evil}\n[sources]\ns: {evil}\n"
    files = D.expand(D.parse(text))
    assert json.loads(files["case.json"])["title"] == evil
    for name in ("content.py", "artifact_content.py"):
        calls = {getattr(n.func, "id", getattr(n.func, "attr", "")) for n in ast.walk(ast.parse(files[name]))
                 if isinstance(n, ast.Call)}
        assert calls <= {"Content", "n", "e"}
    assert "<script>" not in files["artifact_content.py"]


def test_cli_checks_and_never_overwrites(tmp_path):
    env = clean_env(tmp_path / "env")
    spec = tmp_path / "x.spec"
    spec.write_text(spec_text("cascade"), encoding="utf-8")
    assert run_engine("draft.py", spec, "--check", cwd=tmp_path, env=env).returncode == 0
    out = tmp_path / "case"
    assert run_engine("draft.py", spec, out, "--no-place", cwd=tmp_path, env=env).returncode == 0
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    again = run_engine("draft.py", spec, out, "--no-place", cwd=tmp_path, env=env)
    assert again.returncode != 0 and "not overwriting" in again.stderr
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before
    spec.write_text("title: x\nnonsense\n", encoding="utf-8")
    failed = run_engine("draft.py", spec, "--check", cwd=tmp_path, env=env)
    assert failed.returncode == 1 and "line 2:" in failed.stderr


@pytest.mark.parametrize("name", sorted(D.PATTERNS))
def test_placed_pattern_passes_the_layout_engine(name, tmp_path):
    env = clean_env(tmp_path / "env")
    spec = tmp_path / "x.spec"
    spec.write_text(spec_text(name), encoding="utf-8")
    done = run_engine("draft.py", spec, tmp_path / "case", "--trust-case", cwd=tmp_path, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    checked = run_engine("layout_engine.py", tmp_path / "case", "--trust-case", cwd=tmp_path, env=env)
    assert checked.returncode == 0, checked.stdout + checked.stderr
