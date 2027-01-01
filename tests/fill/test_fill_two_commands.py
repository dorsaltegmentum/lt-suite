# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A normal fill is two commands: `fill.py plan`, then `fill.py --approval-mode MODE`, which
classifies, records the mode and builds the report. Same fake tab as test_fill_cli.py."""
from __future__ import annotations

import json
import shlex

import pytest
from fillkit import answers, drafted, item, module, text_pages
from test_fill_cli import BrowserError, rig  # noqa: F401  (a fixture)

MEASURED = {"route_source": "datakey+location"}


def single(iid, key):
    return item(iid, key, "text-response", "text-question", attempts="single")


def quiz(page, n=3, **kw):
    return [item(f"p{page}-{page * 10 + k}", str(page * 10 + k), "multiple-choice", "mc",
                 options=[{"option_id": "A", "text": "A"}, {"option_id": "B", "text": "B"}], **kw) for k in range(n)]


def tree(rig):
    return {p: p.read_bytes() for p in rig.kit.tmp.rglob("*") if p.is_file()}


def plan(rig, *extra):
    import fill
    before = tree(rig)
    code = fill.main(["plan", "--module", "module.json", "--answers", "answers.json", *extra])
    got = rig.capsys.readouterr()
    assert tree(rig) == before, "plan wrote a file"
    assert rig.tab.connects == 0
    return code, got.out + got.err


@pytest.fixture
def two(rig, capsys):  # noqa: F811
    rig.capsys = capsys

    def setup(pages, ans=None, **kw):
        rig.kit.write("module.json", module(pages, **{**MEASURED, **kw}))
        rig.kit.write("answers.json", answers(ans if ans is not None else
                                              [drafted(i["item_id"]) for _, its in pages for i in its]))
    rig.setup = setup
    return rig


def notes(rig):
    return rig.kit.read(rig.kit.run_dir() / "fill-notes.json")


# ---- plan ----------------------------------------------------------------------------------------
def test_plan_shows_what_the_user_approves_in_1500_bytes(two):
    pages = text_pages(10, 4)
    pages[2][1].append(single("p3-90", "90"))
    pages[3][1].append(item("p4-91", "91", "unmapped", "widget", capture_note="no write path"))
    pages[4][1].append(item("p5-92", "92", "image-labeling", "lab", options=[{"option_id": "o1", "text": "A"}]))
    its = [drafted(i["item_id"]) for _, page in pages for i in page if i["type"] == "text-response"]
    its.append(drafted("p5-92", label_placements=[{"label": "A", "target": "anchor 0 at 1% across, 2% down"}]))
    two.setup(pages, its, commit_boundaries={"checkpoint_pages": [10], "checkpoints": [],
                                             "checkpoints_container_present": True})
    code, out = plan(two)
    assert code == 0, out
    assert len(out.encode()) <= 1500, out
    assert "page 10 checkpoint-page" in out and "stops before page 10" in out
    assert all(f"p{p}-{p * 10 + k}" in out for p in range(1, 10) for k in range(4)) and 'page 10 "' not in out
    assert "p3-90" in out and "emit_fill.py approve --module module.json --answers answers.json --item p3-90" in out
    assert "p4-91" in out and "no write path" in out
    assert "p5-92" in out and "placement.md" in out
    assert "--manual-pages 3" in out and "--approval-mode manual" in out


def test_plan_asks_about_a_possible_test_with_the_reply_command(two):
    two.setup([*text_pages(1), (2, quiz(2))], [drafted("p1-10")])
    code, out = plan(two)
    assert code == 1, out
    line = next(x for x in out.splitlines() if "page_kinds.py" in x)
    argv = shlex.split(line.split("reply: ", 1)[1])
    assert argv[0] == "python3" and argv[2:8] == ["mark", "--module", "module.json", "--answers", "answers.json", "--mark"]
    assert "page 2" in out and "source" in out and "Team test, individual test or ordinary page?" in out
    for value in argv[8].split("=", 1)[1].split("|"):
        r = two.kit.run("page_kinds.py", *argv[2:8], f"2={value}", "--answer", "the reply")
        assert r.returncode in (0, 1), r.stderr
    assert value == "not-rat"
    assert plan(two)[0] == 0


def test_plan_asks_for_a_fill_choice_with_a_command_that_works(two):
    two.kit.config('[rat]\ntrat = "ask"\n')
    two.setup([*text_pages(1), (2, quiz(2))], [drafted("p1-10")])
    r = two.kit.run("page_kinds.py", "mark", "--module", "module.json", "--answers", "answers.json",
                    "--mark", "2=trat", "--answer", "Team test")
    assert r.returncode == 1, r.stdout + r.stderr
    code, out = plan(two)
    assert code == 1, out
    argv = shlex.split(next(x for x in out.splitlines() if "choose" in x).split("reply: ", 1)[1])
    assert argv[argv.index("--fill") + 1] == "sheet|draft|leave" and argv[argv.index("--page") + 1] == "2"
    argv[argv.index("--fill") + 1] = "leave"
    assert two.kit.run("page_kinds.py", *argv[2:]).returncode == 0
    assert plan(two)[0] == 0


def test_plan_with_nothing_to_fill_and_with_refused_input(two):
    two.setup(text_pages(1), [{"item_id": "p1-10", "status": "skipped", "skip_reason": "user-declined"}])
    assert plan(two)[0] in (2, 3)
    two.setup(text_pages(1))
    ans = two.kit.read("answers.json")
    ans["run_id"] = 102
    two.kit.write("answers.json", ans)
    code, out = plan(two)
    assert code == 3 and "REFUSED" in out
    two.setup(text_pages(1), route_source=None)
    code, out = plan(two)
    assert code == 3 and "REFUSED" in out


# ---- the fill builds the report ------------------------------------------------------------------
def test_one_fill_records_the_mode_and_builds_the_validated_report(two):
    two.setup(text_pages(3))
    code, out = two.run()
    assert code == 0, out
    path = two.kit.run_dir() / "fill-report.json"
    assert f"report: {path}" in out and "3 filled" in out and len(out.encode()) <= 1500
    assert notes(two)["approval_mode"] == two.kit.read(path)["approval_mode"] == "manual"
    assert not (two.kit.run_dir() / "page-kinds.json").exists(), "no page of this run can be a test"
    path.unlink()
    assert two.run()[0] == 0 and path.is_file() and two.tab.connects == 1


def test_a_run_that_stopped_early_builds_no_report(two):
    two.setup(text_pages(2))
    two.tab.fatal[2] = "wrong-page"
    code, out = two.run()
    assert code == 1 and "no report" in out and "stopped early" in out
    assert not list(two.kit.run_dir().glob("fill-report*"))


def test_an_item_without_receipt_or_note_is_listed_and_never_invented(two):
    two.setup(text_pages(2))
    two.tab.server["p1-10"] = 42
    code, out = two.run()
    assert code == 2, out
    assert "no report" in out and "neither a receipt nor a note: p1-10" in out and "fill-notes.json" in out
    assert notes(two)["items"] == {} and not list(two.kit.run_dir().glob("fill-report*"))
    doc = notes(two)
    doc["items"]["p1-10"] = {"result": "skipped", "stopped_reason": "The target held text the user keeps."}
    two.kit.write(two.kit.run_dir() / "fill-notes.json", doc)
    code, out = two.run()
    assert "report: " in out and "1 filled" in out and "1 skipped" in out


def test_a_rejected_report_prints_the_rail_and_fails_the_run(two, monkeypatch):
    import plan_fill
    monkeypatch.setattr(plan_fill, "manual_mode_pages", lambda mod, pl: [])   # else the mode is refused before any write
    pages = text_pages(2)
    two.setup(pages, [drafted("p1-10")], commit_boundaries={"checkpoint_pages": [2], "checkpoints": [],
                                                            "checkpoints_container_present": True})
    code, out = two.run(mode="auto")
    assert code == 1 and "report REJECTED" in out and "approval_mode" in out, out
    assert (two.kit.run_dir() / "fill-report.rejected.json").is_file()
    assert not (two.kit.run_dir() / "fill-report.json").exists()


def test_a_recorded_mode_is_never_replaced_by_another(two):
    two.setup(text_pages(1))
    assert two.run(mode="auto")[0] == 0
    code, out = two.run(mode="manual")
    assert code == 3 and "auto" in out and notes(two)["approval_mode"] == "auto"


def test_an_item_approved_after_the_first_fill_gets_written_and_the_old_receipts_are_not_trusted(two):
    pages = text_pages(2)
    pages[1][1].append(single("p2-90", "90"))
    two.setup(pages)
    code, out = two.run("--manual-pages", "2")
    assert code == 0 and "1 skipped" in out, out
    r = two.kit.emit("approve", "--module", "module.json", "--answers", "answers.json", "--item", "p2-90",
                     "--quote", "Yes, write it.")
    assert r.returncode == 0, r.stderr
    code, out = two.run("--manual-pages", "2")
    assert code == 1 and "p2-90" in two.tab.server and "no report" in out and "repin" in out, out
    r = two.kit.emit("repin", "--module", "module.json", "--answers", "answers.json")
    assert r.returncode == 0, r.stdout + r.stderr
    code, out = two.run("--manual-pages", "2")
    assert code == 0 and "3 filled" in out, out


def test_the_mode_is_required(two):
    two.setup(text_pages(1))
    with pytest.raises(SystemExit):
        two.run(mode=None)
    assert two.tab.connects == 0


# ---- classify runs inside ------------------------------------------------------------------------
def test_an_approval_after_the_classification_needs_no_second_classify(two):
    pages = [(1, [single("p1-10", "10")]), (2, quiz(2))]
    two.setup(pages, [drafted("p1-10")])
    for cmd in (["mark", "--mark", "2=not-rat", "--answer", "Ordinary page"],):
        assert two.kit.run("page_kinds.py", *cmd, "--module", "module.json", "--answers", "answers.json").returncode == 0
    kinds = two.kit.run_dir() / "page-kinds.json"
    mark = two.kit.read(kinds)["marks"]
    r = two.kit.emit("approve", "--module", "module.json", "--answers", "answers.json", "--item", "p1-10",
                     "--quote", "Yes, write it.")
    assert r.returncode == 0, r.stderr
    code, out = two.run("--manual-pages", "1")
    assert code == 0, out
    assert two.kit.read(kinds)["marks"] == mark and list(two.tab.server) == ["p1-10"]
    before = kinds.read_bytes()
    assert two.run("--manual-pages", "1")[0] == 0
    assert kinds.read_bytes() == before, "a current record is the pinned provenance of a fill"


def test_an_unknown_test_page_stays_held_when_fill_classifies(two):
    two.setup([*text_pages(1), (2, [*quiz(2)])],
              [drafted("p1-10")] + [drafted(f"p2-2{k}", segments=[], choice={"option_ids": ["A"]}) for k in range(3)])
    code, out = two.run()
    assert "p2-20" not in two.tab.server, out
    assert json.dumps(two.tab.server).count("p2-") == 0
