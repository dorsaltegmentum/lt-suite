# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Approvals, boundaries, pins and run files refuse or survive damaged input."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ltcore import approvals, boundaries, digest, quarantine, store

SHARED = Path(digest.__file__).resolve().parents[1]
TS = "2000-01-01T00:00:00Z"
MODULE = {"module_id": "m1", "pages": [{"page_index": 1, "items": [
    {"item_id": "p1-1", "type": "text", "attempts": "single"}]}]}
QD = digest.question_digest(MODULE)


def waiver(tmp_path, **scope):
    p = tmp_path / "approvals.json"
    rec = approvals.append(p, "m1", scope.pop("item_id", None), "Yes.", kind="waiver",
                           rail="write-past-first-door", recorded_at=TS, question_digest=QD, **scope)
    return approvals.load(p), rec["approval_id"]


@pytest.mark.parametrize("scope", [{"item_id": "p1-1"}, {"item_ids": ["p1-1"]}])
def test_waiver_never_covers_more_than_its_items(tmp_path, scope):
    doc, aid = waiver(tmp_path, **scope)

    def check(ids):
        return approvals.check_waiver(doc, "m1", aid, "write-past-first-door", ids, question_digest=QD)
    assert check(["p1-1"]) == []
    assert check(["p1-2"]) and check(None)


def test_bound_approval_dies_when_the_answer_changes(tmp_path):
    answer = {"item_id": "p1-1", "segments": [{"text": "first"}]}
    af, pf = tmp_path / "answers.json", tmp_path / "approvals.json"
    af.write_text(json.dumps({"module_id": "m1", "items": [answer]}), encoding="utf-8", newline="\n")
    assert approvals.main(["add", "--approvals", str(pf), "--module-id", "m1", "--item", "p1-1",
                           "--quote", "Yes.", "--question-digest", QD, "--answers", str(af)]) == 0
    aid = approvals.load(pf)["approvals"][0]["approval_id"]
    answer["single_attempt_approval"] = {"approved_by": "user", "approval_id": aid}
    answers = {"module_id": "m1", "items": [answer]}
    assert set(approvals.check(MODULE, answers, pf)) == {"p1-1"}
    answer["segments"][0]["text"] = "second"
    with pytest.raises(approvals.ApprovalError, match="answer changed"):
        approvals.check(MODULE, answers, pf)


@pytest.mark.parametrize("cb,want", [
    ({"checkpoint_pages": [2]}, 2),
    ({"checkpoints": [{"index": 0, "page_index": 2, "in_flow": True}]}, 2),
    ({"checkpoints": [{"index": 0, "page_index": None, "in_flow": True}]}, 1),
])
def test_inventory_checkpoint_stops_the_run_without_a_page_flag(cb, want):
    mod = {"pages": [{"page_index": i, "items": []} for i in (1, 2, 3)], "commit_boundaries": cb}
    assert boundaries.first_stop_boundary(mod) == (want, "checkpoint-page", None)


def test_declared_single_attempt_item_is_a_door():
    mod = {"pages": [{"page_index": 1, "items": [{"item_id": "a", "type": "text", "attempts": "multi"}]}],
           "commit_boundaries": {"single_attempt_items": ["a"]}}
    assert [d["class"] for d in boundaries.boundary_map(mod)["doors"]] == ["single-attempt-item"]


def test_failed_replace_keeps_the_old_file(tmp_path, monkeypatch):
    p = tmp_path / "run.json"
    p.write_text("old", encoding="utf-8", newline="\n")

    def fail(*_):
        raise PermissionError("in use")
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError):
        digest.write_atomic(p, "new")
    assert p.read_text(encoding="utf-8") == "old" and os.listdir(tmp_path) == ["run.json"]


def test_files_that_are_not_utf8_are_reported(tmp_path, capsys):
    st = store.Store(data_dir=tmp_path)
    for name, raw in (("a", b'{"x": "\xe9"}'), ("b", b"{}")):
        st.run_dir(name).mkdir(parents=True)
        st.run_path(name).write_bytes(raw)
    assert [p.parent.name for p, _ in st.iter_runs()] == ["b"]
    bad = str(st.run_path("a"))
    assert digest.main([bad]) == 3
    assert approvals.main(["check", "--module", bad, "--answers", bad, "--approvals", bad]) == 3


def test_scan_reads_byte_order_marks_and_upper_case_suffixes(tmp_path):
    (tmp_path / "N.MD").write_bytes(b"\xef\xbb\xbftitle:: Real name\nlt-module:: m1\n")
    assert [f["page"] for f in quarantine.scan(tmp_path)] == ["Real name"]


@pytest.mark.parametrize("name", ["approvals", "digest", "rat", "reconcile"])
def test_import_leaves_cli_only_modules_unloaded(name):
    code = (f"import sys; base=set(sys.modules); import ltcore; pkg=set(sys.modules); import ltcore.{name};"
            "print(sorted({'difflib','tempfile'} & (set(sys.modules)-pkg)))")
    out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(SHARED)},
                         capture_output=True, text=True, encoding="utf-8", check=True)
    assert out.stdout.strip() == "[]"
