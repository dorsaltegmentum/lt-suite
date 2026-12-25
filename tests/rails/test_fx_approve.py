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


def test_approve_needs_a_draft(kit):
    kit.write("module.json", _module())
    kit.write("answers.json", fk.answers([]))
    r = kit.emit("approve", "--module", "module.json", "--answers", "answers.json",
                 "--item", "p4-10", "--quote", "Yes.")
    assert r.returncode == 3 and "no draft" in r.stderr, r.stderr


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
