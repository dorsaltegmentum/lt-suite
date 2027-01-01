# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quarantined references never become drafting evidence, however they are spelled."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ltcore import validate

EX = Path(__file__).resolve().parents[1] / "fixtures" / "examples"


def load(name):
    return json.loads((EX / f"{name}.example.json").read_text(encoding="utf-8"))


# AGENTS.md: never draft from reference.json or reference-*.json.
@pytest.mark.parametrize("source", [
    "reference.json", "runs/c1/reference.json", "Reference-c1.JSON", "runs\\c1\\reference-c1.json",
    "reference-c1.json#item-3", "reference%2Dc1.json", "file:///x/reference-c1.json?x=1",
    "reference-c1.json, item 3",
])
@pytest.mark.parametrize("where", ["corpus", "source_id", "locator"])
def test_quarantined_reference_is_caught_in_every_spelling(source, where):
    doc = load("answers")
    if where == "corpus":
        doc["tier1_corpus"][0]["path"] = source
    else:
        next(a for a in doc["items"] if a.get("provenance"))["provenance"][0][where] = source
    res = validate.validate_doc(doc, "answers.schema.json", module=load("module"), base_dir=EX)
    assert any("quarantined" in e for e in res.rail_errors), (res.schema_errors, res.rail_errors)


@pytest.mark.parametrize("source", ["preference.json", "reference-manual.pdf", "cross-reference-a.json"])
def test_ordinary_sources_are_not_quarantined(source):
    assert not validate.QUARANTINED_SOURCE_RE.search(source)
