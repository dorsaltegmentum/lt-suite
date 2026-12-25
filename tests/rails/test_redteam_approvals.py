# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Single-attempt writes need an approval recorded before the write."""
from __future__ import annotations

import json
from pathlib import Path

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
