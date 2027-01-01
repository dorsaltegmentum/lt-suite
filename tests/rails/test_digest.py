# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ltcore.digest: the question digest moves with questions only, and
tools/fix_pins.py keeps the schema examples bound to each other."""
from __future__ import annotations

import copy
import importlib.util
import json
import shutil
from pathlib import Path

from ltcore import digest

REPO = Path(__file__).resolve().parents[2]
EX = REPO / "tests" / "fixtures" / "examples"
_spec = importlib.util.spec_from_file_location("fix_pins_under_test", REPO / "tools" / "fix_pins.py")
fixer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixer)


def module():
    return json.loads((EX / "module.example.json").read_text(encoding="utf-8"))


def item(d, iid):
    return next(it for p in d["pages"] for it in p["items"] if it["item_id"] == iid)


def test_state_changes_keep_the_digest():
    m = module()
    before = digest.question_digest(m)
    m2 = copy.deepcopy(m)
    for p in m2["pages"]:
        for it in p["items"]:
            it["answered"] = True
            it["read_only"] = True
            it["automation"] = "degrade-todo"
    item(m2, "i-table-1")["constraints"]["note"] = "presentedRatio=0.88 locations=3"
    item(m2, "i-upann-1")["target_geometry"]["presented_ratio"] = 0.5
    item(m2, "i-text-1")["prompt_text"] = "Explain why  immersion oil improves resolution at high magnification."
    assert digest.question_digest(m2) == before


def test_question_changes_move_the_digest():
    base = digest.question_digest(module())
    for change in (
        lambda d: item(d, "i-text-1").update(prompt_text="Something else entirely."),
        lambda d: item(d, "i-rat-1")["options"].reverse(),
        lambda d: item(d, "i-table-1")["constraints"].update(rows=4),
        lambda d: item(d, "i-text-2").update(type="multiple-choice"),
        lambda d: item(d, "i-table-1")["constraints"].update(authored_cells=[{"row": 0, "col": 0, "text": "Cap"}]),
        lambda d: d.update(module_id="c1-r999"),
    ):
        m = module()
        change(m)
        assert digest.question_digest(m) != base


def test_diff_names_the_item():
    old, new = module(), module()
    item(new, "i-text-1")["prompt_text"] = "A different question."
    out = digest.question_diff(old, new)
    assert len(out) == 1 and out[0].startswith("i-text-1: prompt_text")
    assert digest.question_diff(old, old) == []


# The digest of the demo module before table cells joined the fields.
DEMO_DIGEST = "d6a00e0b679563752a8313a264ffb78925c7fe55e0e221767bc716fc5e6cdedb"


def test_a_module_without_author_cells_keeps_its_earlier_digest():
    assert digest.digest_of_file(EX.parent / "modules" / "module-demo.json") == DEMO_DIGEST


def test_a_changed_table_label_refuses_the_draft_and_an_earlier_digest_says_why(run_py, tmp_path):
    for kind in ("modules", "answers"):
        (tmp_path / kind).mkdir()
    name = "module-c1-r102.json"
    path, answers = tmp_path / "modules" / name, tmp_path / "answers" / "answers-c1-r102.json"
    for p in (path, answers):
        shutil.copy(EX.parent / p.relative_to(tmp_path), p)

    def check():
        return run_py("-m", "ltcore.validate", str(answers), "--module", str(path))
    r = check()
    assert r.returncode == 0, r.stdout + r.stderr
    m = json.loads(path.read_text(encoding="utf-8"))
    cells = next(c["authored_cells"] for p in m["pages"] for i in p["items"]
                 for c in [i.get("constraints") or {}] if c.get("authored_cells"))
    old = json.loads(answers.read_text(encoding="utf-8"))
    cells[0]["text"] = "Membrane"
    path.write_text(json.dumps(m), encoding="utf-8", newline="\n")
    r = check()
    assert r.returncode == 1 and "QUESTIONS this draft answers have changed" in r.stdout, r.stdout + r.stderr
    r = run_py("-m", "ltcore.digest", str(EX.parent / "modules" / name), "--diff", str(path))
    assert r.returncode == 1 and "Membrane" in r.stdout
    old["source_module"]["question_digest"] = digest.digest_before_cells(m)
    answers.write_text(json.dumps(old), encoding="utf-8", newline="\n")
    r = check()
    assert r.returncode == 1 and "did not cover the author's table cells" in r.stdout, r.stdout + r.stderr
    assert "QUESTIONS this draft answers have changed" not in r.stdout
    assert "the questions changed" not in r.stdout


def test_a_changed_page_text_is_named_as_not_compared(run_py, tmp_path):
    m = module()
    m["pages"][0]["title"] = "Another title"
    new = tmp_path / "new.json"
    new.write_text(json.dumps(m), encoding="utf-8", newline="\n")
    r = run_py("-m", "ltcore.digest", str(EX / "module.example.json"), "--diff", str(new))
    assert r.returncode == 0 and "Page text and images are not compared" in r.stdout


def test_examples_are_pinned():
    assert fixer.plan_pins(EX)[0] == {}
    ans = json.loads((EX / "answers.example.json").read_text(encoding="utf-8"))
    assert ans["source_module"]["question_digest"] == digest.digest_of_file(EX / "module.example.json")


def test_fix_pins_rewrites_a_stale_copy(tmp_path):
    d = tmp_path / "ex"
    shutil.copytree(EX, d)
    ans_path = d / "answers.example.json"
    ans = json.loads(ans_path.read_text(encoding="utf-8"))
    ans["source_module"]["sha256"] = "0" * 64
    ans["source_module"]["question_digest"] = "1" * 64
    ans_path.write_text(json.dumps(ans, indent=1) + "\n", encoding="utf-8", newline="\n")
    assert fixer.fix_pins(d, check=True) == 1
    assert fixer.fix_pins(d) == 0
    assert fixer.fix_pins(d, check=True) == 0
    assert ans_path.read_bytes() == (EX / "answers.example.json").read_bytes()
    assert (d / "fill-report.example.json").read_bytes() == (EX / "fill-report.example.json").read_bytes()


def test_fix_pins_reports_an_unresolvable_path(tmp_path):
    d = tmp_path / "ex"
    shutil.copytree(EX, d)
    (d / "module.example.json").unlink()
    assert fixer.fix_pins(d, check=True) == 3


def test_cli(run_py, tmp_path):
    r = run_py("-m", "ltcore.digest", str(EX / "module.example.json"))
    assert r.returncode == 0 and r.stdout.strip() == digest.digest_of_file(EX / "module.example.json")
    r = run_py(str(REPO / "tools" / "fix_pins.py"), "--check", str(EX))
    assert r.returncode == 0, r.stdout + r.stderr
    new = module()
    item(new, "i-text-1")["prompt_text"] = "A different question."
    np = tmp_path / "new.json"
    np.write_text(json.dumps(new), encoding="utf-8", newline="\n")
    r = run_py("-m", "ltcore.digest", str(EX / "module.example.json"), "--diff", str(np))
    assert r.returncode == 1 and "i-text-1: prompt_text" in r.stdout
    r = run_py("-m", "ltcore.digest", str(EX / "module.example.json"), "--view")
    assert r.returncode == 0 and json.loads(r.stdout)["digest_version"] == digest.DIGEST_VERSION
    r = run_py("-m", "ltcore.digest", "--fix-pins", str(EX))
    assert r.returncode == 2
    r = run_py("-m", "ltcore.digest", str(tmp_path / "absent.json"))
    assert r.returncode == 3


def test_files_that_are_not_objects_exit_3(run_py, tmp_path):
    listed = tmp_path / "answers-list.json"
    listed.write_text("[]", encoding="utf-8", newline="\n")
    good = str(EX / "module.example.json")
    for args in (["-m", "ltcore.digest", str(listed)], ["-m", "ltcore.digest", good, "--diff", str(listed)],
                 [str(REPO / "tools" / "fix_pins.py"), str(tmp_path), "--check"]):
        r = run_py(*args)
        assert r.returncode == 3 and "not a JSON object" in r.stderr, r.stdout + r.stderr
        assert "Traceback" not in r.stderr


def test_fix_pins_reports_a_capture_or_report_that_is_not_an_object(tmp_path, capsys):
    d = tmp_path / "ex"
    shutil.copytree(EX, d)
    for name in ("module.example.json", "fill-report.example.json"):
        (d / name).write_text("[]", encoding="utf-8", newline="\n")
    assert fixer.fix_pins(d, check=True) == 3
    assert capsys.readouterr().err.count("not a JSON object") == 2


def test_a_byte_order_mark_keeps_the_digest(tmp_path):
    marked = tmp_path / "module.json"
    marked.write_bytes(b"\xef\xbb\xbf" + (EX / "module.example.json").read_bytes())
    assert digest.digest_of_file(marked) == digest.digest_of_file(EX / "module.example.json")
