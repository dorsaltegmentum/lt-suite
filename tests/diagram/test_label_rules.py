# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""textrules.label_problems: filler and hedge words, vague arrow verbs, repeated labels, crowded stages."""
import pathlib
import runpy

import pytest

import textrules as T

SKILL = pathlib.Path(__file__).resolve().parents[2] / "skills" / "mechanistic-diagram"


def node(text, cluster="mech"):
    return dict(role="mech", text=text, bold=False, cluster=cluster)


def pair(label=None, a="Renin rises", b="Angiotensin II rises"):
    return T.label_problems({"a": node(a), "b": node(b)}, [dict(a="a", b="b", kind="stim", label=label)])


@pytest.mark.parametrize("text,word", [
    ("Potentially reduced clearance", "Potentially"),
    ("Clearance basically stops", "basically"),
    ("Very\u00a0high potassium", "Very"),
    ("Various cytokines released", "Various"),
])
def test_filler_and_hedge_words_in_a_box(text, word):
    (line,) = T.label_problems({"n1": node(text)}, [])
    assert line.startswith("n1: ") and repr(word) in line


@pytest.mark.parametrize("text", [
    "Very low-density lipoprotein rises", "Very long-chain fatty acids build up",
    "Very-low-density lipoprotein rises", "Very\u2011low\u2011density lipoprotein", "Very low birth weight",
    "Very short-chain acyl-CoA dehydrogenase", "Essential hypertension", "Possible sepsis", "May cause drowsiness",
])
def test_clinical_terms_and_calibrated_doubt_stay(text):
    assert T.label_problems({"n1": node(text)}, []) == []


@pytest.mark.parametrize("label", ["affects", "leads to", "Leads\u00a0to", "impacts", "involves"])
def test_vague_arrow_verb(label):
    (line,) = pair(label)
    assert line.startswith("a -> b: ") and "mechanism verb" in line


@pytest.mark.parametrize("label", [None, "", "converts", "inhibits", "migrates"])
def test_mechanism_verb_or_no_label_is_clean(label):
    assert pair(label) == []


def test_hedge_on_an_arrow_names_the_arrow():
    (line,) = pair("possibly blocks")
    assert line.startswith("a -> b: ") and "'possibly'" in line


def test_box_that_repeats_its_neighbour():
    (line,) = pair(a="Low blood pressure", b="low blood\u00a0pressure.")
    assert line.startswith("b: ") and "repeats a" in line


def test_opposite_neighbours_are_not_repeats():
    assert pair(a="K+ \u2191", b="K+ \u2193") == []
    assert pair(a="Na+ in", b="Na+ out") == []


def test_arrow_label_that_repeats_a_box():
    (line,) = pair("renin rises")
    assert line.startswith("a -> b: ") and "repeats a" in line


def test_arrow_label_that_names_what_moves_is_clean():
    assert pair("Ca2+", a="Low Ca2+", b="PTH release") == []


def test_more_than_seven_boxes_in_one_stage():
    seven = {f"n{i}": node(f"Step {i}") for i in range(7)}
    assert T.label_problems(seven, []) == []
    (line,) = T.label_problems({**seven, "n7": node("Step 7")}, [])
    assert "stage mech" in line and "8 boxes" in line and "n7" in line


def test_toy_case_is_clean():
    toy = runpy.run_path(str(SKILL / "examples" / "toy-case" / "content.py"))
    assert T.label_problems(toy["NODES"], toy["EDGES"]) == []


def test_build_calls_the_check():
    src = (SKILL / "engine" / "build.py").read_text(encoding="utf-8")
    assert "textrules.label_problems(case.content.NODES, case.content.EDGES)" in src
