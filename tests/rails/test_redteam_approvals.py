# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Single-attempt writes need an approval recorded before the write."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ltcore import approvals, validate
from ltcore.digest import question_digest

EX = Path(__file__).resolve().parents[1] / "fixtures" / "examples"


def load(name):
    return json.loads((EX / f"{name}.example.json").read_text(encoding="utf-8"))


def fill_errors(doc, module, appr=None):
    res = validate.validate_doc(doc, "fill-report.schema.json", module=module, approvals=appr,
                                base_dir=EX)
    return res.schema_errors + res.rail_errors


def single_attempt(recorded_at, **changes):
    """A report that wrote one single-attempt item, with an approval recorded at recorded_at."""
    module, doc = load("module"), load("fill-report")
    it = next(i for i in doc["items"] if i["result"] == "filled")
    iid = it["item_id"]
    cap = next(c for p in module["pages"] for c in p["items"] if c["item_id"] == iid)
    cap["attempts"] = it["attempts"] = "single"
    args = {"question_digest": question_digest(module)}
    aid = approvals.approval_id(module["module_id"], iid, "Yes", recorded_at, **args)
    rec = {"approval_id": aid, "kind": "single-attempt", "item_id": iid, "approved_by": "user",
           "quote": "Yes", "recorded_at": recorded_at, **args}
    it.update({"approval_id": aid, **changes})
    if it["approval_id"] is None:
        del it["approval_id"]
    appr = {"schema_version": 1, "module_id": module["module_id"], "approvals": [rec]}
    assert approvals.problems(appr) == []
    return iid, [e for e in fill_errors(doc, module, appr) if e.startswith(iid) and "approv" in e]


# Rule 8 and AGENTS.md: a single-attempt write needs the user's approval before the write.
def test_an_approval_recorded_before_the_run_passes():
    assert single_attempt("2000-01-01T00:00:00Z")[1] == []


def test_an_approval_recorded_after_the_run_does_not_cover_the_write():
    iid, errs = single_attempt("2099-01-01T00:00:00Z")
    assert any("after the" in e for e in errs), errs


def test_an_attempted_single_item_cannot_hide_behind_skipped():
    iid, errs = single_attempt("2000-01-01T00:00:00Z", result="skipped", verified=False,
                               attempted=True, approval_id=None)
    assert errs


def handoff(tmp_path, schema, **digest):
    """A document naming one recorded approval, its capture and approvals.json, in tmp_path."""
    for src in EX.glob("*.json"):
        shutil.copyfile(src, tmp_path / src.name)
    module, answers, doc = load("module"), load("answers"), load(schema)
    iid = "i-text-1"
    next(c for p in module["pages"] for c in p["items"] if c["item_id"] == iid)["attempts"] = "single"
    draft = next(a for a in answers["items"] if a["item_id"] == iid)
    rec = approvals.append(tmp_path / "approvals.json", module["module_id"], iid, "Yes, write it.",
                           question_digest=question_digest(module), recorded_at="2000-01-01T00:00:00Z",
                           draft_digest=digest.get("draft", approvals.draft_digest(draft)))
    row = next(i for i in doc["items"] if i["item_id"] == iid)
    if schema == "answers":
        row["single_attempt_approval"] = {"approved_by": "user", "approval_id": rec["approval_id"]}
    else:
        row["approval_id"] = rec["approval_id"]
    return doc, module, [iid, rec["approval_id"]]


def approval_errors(tmp_path, schema, doc, module):
    res = validate.validate_doc(doc, schema, module=module, base_dir=tmp_path)
    return res.schema_errors + [e for e in res.rail_errors if "approv" in e]


@pytest.mark.parametrize("schema", ["answers", "fill-report"])
def test_approvals_beside_the_document_are_read_and_their_absence_fails(tmp_path, schema):
    doc, module, (iid, aid) = handoff(tmp_path, schema)
    assert approval_errors(tmp_path, schema, doc, module) == []
    (tmp_path / "approvals.json").unlink()
    errs = approval_errors(tmp_path, schema, doc, module)
    assert any(iid in e and aid in e and "no approvals.json was named" in e for e in errs), errs


@pytest.mark.parametrize("schema", ["answers", "fill-report"])
def test_an_approval_of_another_draft_covers_nothing(tmp_path, schema):
    doc, module, (iid, _) = handoff(tmp_path, schema, draft="a" * 64)
    errs = approval_errors(tmp_path, schema, doc, module)
    assert any(iid in e and "drafted answer changed after approval" in e for e in errs), errs


def test_an_approval_dated_in_the_future_covers_nothing(tmp_path):
    module = {"module_id": "demo", "pages": [{"items": [
        {"item_id": "one", "attempts": "single", "type": "text-response", "prompt_text": "Q"}]}]}
    rec = approvals.append(tmp_path / "a.json", "demo", "one", "Yes.", recorded_at="2999-01-01T00:00:00Z",
                           question_digest=question_digest(module))
    answers = {"module_id": "demo", "items": [{"item_id": "one", "single_attempt_approval": {
        "approved_by": "user", "approval_id": rec["approval_id"]}}]}
    with pytest.raises(approvals.ApprovalError, match="in the future"):
        approvals.check(module, answers, tmp_path / "a.json")
