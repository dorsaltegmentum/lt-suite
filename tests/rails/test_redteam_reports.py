# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fill reports that claim a save nothing confirmed."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ltcore import validate

EX = Path(__file__).resolve().parents[1] / "fixtures" / "examples"


def load(name):
    return json.loads((EX / f"{name}.example.json").read_text(encoding="utf-8"))


def fill_errors(doc, module):
    res = validate.validate_doc(doc, "fill-report.schema.json", module=module,
                                base_dir=EX)
    return res.schema_errors + res.rail_errors


# Rule 7: an unconfirmed save is reported, never assumed.
@pytest.mark.parametrize("result", ["filled", "filled-unverified", "failed"])
def test_a_write_result_needs_an_attempt(result):
    doc = load("fill-report")
    it = next(i for i in doc["items"] if i["result"] == "filled")
    it.update(attempted=False, method="not-attempted", result=result,
              verified=result == "filled")
    it.pop("receipt", None)
    assert any(it["item_id"] in e and "attempted=false" in e for e in fill_errors(doc, load("module")))


def test_verified_contradicts_an_unverified_or_failed_result():
    for result in ("filled-unverified", "failed", "skipped"):
        doc = load("fill-report")
        it = next(i for i in doc["items"] if i["result"] == "filled")
        it.pop("receipt", None)
        it.update(result=result, verified=True)
        errs = fill_errors(doc, load("module"))
        assert any(it["item_id"] in e and "verified=true" in e for e in errs), (result, errs)


@pytest.mark.parametrize("claim", [
    {"method": "view-model", "result": "filled", "verified": True},
    {"method": "manual-todo", "result": "filled", "verified": True},
    {"method": "view-model", "result": "filled-unverified", "verified": True},
])
def test_a_filled_or_verified_claim_needs_a_receipt(claim):
    doc = load("fill-report")
    assert "source_receipts" not in doc
    it = next(i for i in doc["items"] if i["item_id"] == "i-table-1")
    it.pop("receipt", None)
    it.update(claim)
    errs = fill_errors(doc, load("module"))
    assert any(it["item_id"] in e and "never from a literal" in e for e in errs), errs
