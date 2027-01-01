# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rails that a renamed source, a missing receipt or an unchecked approval id got past."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ltcore import validate

EX = Path(__file__).resolve().parents[1] / "fixtures" / "examples"


def load(name):
    return json.loads((EX / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("value", [
    "reference-x.json", "reference.json", "Reference-x.json", r"C:\runs\reference-x.json",
    "reference-x.json#item", "reference-x.json:item", "reference-x.json?item=1",
    "reference%2Dx.json", "reference%252Dx.json", "reference-x.json ", "reference-x.json, item 3",
    "runs/other/answers.json", "answers-x.json", "\uff52eference-x.json",
])
def test_quarantined_names(value, tmp_path):
    doc = load("answers.example.json")
    doc["tier1_corpus"][0]["path"] = value
    res = validate.validate_doc(doc, "answers", base_dir=tmp_path)
    assert any("tier1_corpus[0].path" in e and "quarantined" in e for e in res.rail_errors)


def test_a_marked_file_is_quarantined_under_any_name(tmp_path):
    p = tmp_path / "week3-notes.json"
    p.write_text('{"never_load_into_drafting_context": true}', encoding="utf-8", newline="\n")
    assert validate.quarantined_source("week3-notes.json#a", tmp_path)
    assert validate.quarantined_source(p.as_uri(), tmp_path)
    assert not validate.quarantined_source("week3-notes.json", tmp_path, roots=[tmp_path])
    p.write_text('{"never_load_into_drafting_context": true}', encoding="utf-8-sig", newline="\n")
    assert validate.quarantined_source("week3-notes.json", tmp_path)
    p.write_text('{"never_load_into_drafting_context": false}', encoding="utf-8", newline="\n")
    assert not validate.quarantined_source("week3-notes.json", tmp_path)


@pytest.mark.parametrize("value", [
    "module.json", "preference-x.json", "reference-list.md", "model-answer.json", "10.1000/a:b",
    "reference ranges, p. 4", "", "x" * 5000 + ".json", "a\0.json", None,
])
def test_ordinary_sources_pass(value, tmp_path):
    assert not validate.quarantined_source(value, tmp_path)
