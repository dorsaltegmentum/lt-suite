# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The payload step refuses a write that the user or the rails did not clear."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "fx_approve_fillkit", Path(__file__).resolve().parents[1] / "fill" / "fillkit.py")
fk = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fk)


@pytest.fixture
def kit(tmp_path):
    k = fk.Kit(tmp_path)
    k.config(f'[lt]\norigin = "{fk.ORIGIN}"\n')
    return k


def _module(attempts="single"):
    return fk.module([(4, [fk.item("p4-10", "10", "text-response", "text-question", attempts=attempts)])])


def _approve(kit, draft):
    kit.write("module.json", _module())
    kit.write("answers.json", fk.answers([draft]))
    r = kit.emit("approve", "--module", "module.json", "--answers", "answers.json",
                 "--item", "p4-10", "--quote", "Yes, write p4-10.")
    assert r.returncode == 0, r.stderr
    return {"approved_by": "user", "approval_id": r.stdout.split()[0]}


def test_approval_covers_the_draft_it_was_given_for(kit):
    ok = _approve(kit, fk.drafted("p4-10"))
    rc, pay, out = kit.payload(_module(), fk.answers([fk.drafted("p4-10", single_attempt_approval=ok)]))
    assert (rc, fk.jobs(pay)) == (0, ["p4-10"]), out


def test_a_changed_draft_needs_a_new_approval(kit):
    ok = _approve(kit, fk.drafted("p4-10"))
    changed = fk.drafted("p4-10", single_attempt_approval=ok)
    changed["segments"][0]["text"] = "Different text the user never saw"
    rc, _, out = kit.payload(_module(), fk.answers([changed]))
    assert rc == 3 and "ask for approval again" in out, out


def test_an_approval_without_a_draft_note_is_refused(kit):
    from ltcore import approvals
    from ltcore.digest import question_digest
    rec = approvals.append(kit.run_dir() / "approvals.json", "c1-r101", "p4-10", "Yes.",
                           question_digest=question_digest(_module()))
    ok = {"approved_by": "user", "approval_id": rec["approval_id"]}
    rc, _, out = kit.payload(_module(), fk.answers([fk.drafted("p4-10", single_attempt_approval=ok)]))
    assert rc == 3 and "ask for approval again" in out, out


@pytest.mark.parametrize("attempts", [None, "unknown"])
def test_an_unknown_attempt_flag_is_held_like_a_single_attempt(kit, attempts):
    mod, draft = _module(attempts), fk.drafted("p4-10")
    from ltcore import boundaries
    assert [d["class"] for d in boundaries.boundary_map(mod)["doors"]] == ["single-attempt-item"]
    rc, pay, out = kit.payload(mod, fk.answers([draft]))
    assert (rc, fk.jobs(pay)) == (2, []), out
    assert fk.reasons(pay, "refused") == [("p4-10", "refused-single-attempt")]
    assert pay["pages"] == {} or pay["pages"]["4"]["single_attempt_keys"] == ["10"]
    plan = kit.run("plan_fill.py", "module.json", "--answers", "answers.json")
    assert "! p4-10" in plan.stdout and "single-attempt:" in plan.stdout, plan.stdout + plan.stderr


def test_approve_needs_a_draft(kit):
    kit.write("module.json", _module())
    kit.write("answers.json", fk.answers([]))
    r = kit.emit("approve", "--module", "module.json", "--answers", "answers.json",
                 "--item", "p4-10", "--quote", "Yes.")
    assert r.returncode == 3 and "no draft" in r.stderr, r.stderr


def test_approve_refuses_a_draft_of_other_questions(kit):
    kit.write("module.json", _module())
    ans = fk.answers([fk.drafted("p4-10")])
    ans["source_module"]["question_digest"] = "a" * 64
    kit.write("answers.json", ans)
    args = ("approve", "--module", "module.json", "--answers", "answers.json", "--item", "p4-10", "--quote", "Yes.")
    r = kit.emit(*args)
    assert r.returncode == 3 and "a question changed since the draft" in r.stderr, r.stderr
    kit.write("answers.json", fk.answers([fk.drafted("p4-10")], module_id="c1-r102"))
    assert kit.emit(*args).returncode == 3
    assert not (kit.run_dir() / "approvals.json").exists()


def test_approve_takes_its_time_from_the_clock(kit):
    kit.write("module.json", _module())
    kit.write("answers.json", fk.answers([fk.drafted("p4-10")]))
    r = kit.emit("approve", "--module", "module.json", "--answers", "answers.json", "--item", "p4-10",
                 "--quote", "Yes.", "--recorded-at", "2000-01-01T00:00:00Z")
    assert r.returncode == 2 and "--recorded-at" in r.stderr, r.stderr


def test_payload_refuses_a_quarantined_source(kit):
    draft = fk.drafted("p4-10")
    draft["provenance"][0]["source_id"] = "reference-c1-r101.json"
    rc, _, out = kit.payload(_module("multi"), fk.answers([draft]))
    assert rc == 3 and "answers.json fails validation" in out, out


def test_payload_refuses_a_draft_with_no_cited_claim(kit):
    draft = fk.drafted("p4-10", segments=[{"kind": "connective", "text": "Uncited text."}], provenance=[])
    rc, _, out = kit.payload(_module("multi"), fk.answers([draft]))
    assert rc == 3 and "answers.json fails validation" in out, out


@pytest.mark.parametrize("bounds", [{}, {"checkpoints_container_present": False}])
def test_an_unmeasured_checkpoint_list_stops_the_plan(kit, bounds):
    mod = _module("multi")
    mod["commit_boundaries"] = bounds
    rc, _, out = kit.payload(mod, fk.answers([fk.drafted("p4-10")]))
    assert rc == 3 and "checkpoint list" in out, out
    r = kit.run("plan_fill.py", "module.json", "--answers", "answers.json")
    assert r.returncode == 3 and "checkpoint list" in r.stderr, r.stderr


def test_an_old_approval_blocks_only_its_own_item(kit):
    # A 0.2.4 approval names no draft. Its item may be written already, so other pages still fill.
    from ltcore import approvals
    from ltcore.digest import question_digest
    mod = fk.module([(4, [fk.item("p4-10", "10", "text-response", "text-question", attempts="single")]),
                     (5, [fk.item("p5-20", "20", "text-response", "text-question")])])
    rec = approvals.append(kit.run_dir() / "approvals.json", "c1-r101", "p4-10", "Yes.",
                           question_digest=question_digest(mod))
    ans = fk.answers([fk.drafted("p4-10", single_attempt_approval={
        "approved_by": "user", "approval_id": rec["approval_id"]}), fk.drafted("p5-20")])
    for extra in (["--pages", "5"], ["--exclude", "p4-10"]):
        rc, pay, out = kit.payload(mod, ans, *extra)
        assert (rc, fk.jobs(pay)) == (0, ["p5-20"]), out
    rc, _, out = kit.payload(mod, ans)
    assert rc == 3 and "already written" in out and "--exclude p4-10" in out, out


def _team_test(kit, *extra):
    """One drafted page whose text names both RAT kinds, marked tRAT with its draft chosen."""
    mod = fk.module(fk.text_pages(1, 2))
    mod["pages"][0]["content"] = [{"text": "Readiness iRAT then tRAT"}]
    ans = fk.answers([fk.drafted(i["item_id"]) for i in mod["pages"][0]["items"]])
    kit.write("module.json", mod)
    kit.write("answers.json", ans)
    files = ("--module", "module.json", "--answers", "answers.json", *extra)
    for step in (["classify"], ["mark", "--mark", "1=trat", "--answer", "Team test"],
                 ["choose", "--page", "1", "--fill", "draft", "--answer", "Use the draft"]):
        r = kit.run("page_kinds.py", step[0], *files, *step[1:])
        assert r.returncode in (0, 1), r.stdout + r.stderr
    return mod, ans


def test_payload_reads_the_page_kinds_of_its_data_dir(kit):
    mod, ans = _team_test(kit, "--data-dir", "mydata")
    rc, pay, out = kit.payload(mod, ans, "--data-dir", "mydata")
    assert (rc, len(fk.jobs(pay))) == (0, 2), out


def test_an_edit_after_classify_asks_for_a_new_classification(kit):
    mod, ans = _team_test(kit)
    ans["items"][0]["segments"][0]["text"] = "Edited after classification"
    rc, _, out = kit.payload(mod, ans)
    assert rc == 3 and "run page_kinds.py classify" in out and "cannot be drafted" not in out, out
