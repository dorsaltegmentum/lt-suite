# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An approval records a yes, and covers only the draft the user saw."""
from __future__ import annotations

import pytest

from ltcore import approvals


@pytest.mark.parametrize("quote", [
    "No. Do not write it.", "no", "Don't write p3-12.", "Don\u2019t.", "Do not write it",
    "\"Never\"", "Stop", "wait, not yet", "Skip it.", "Not yet", "Please don't write it.",
    "Absolutely not.", "Hold off.", "Hold on", "Negative", "Nein", "I said no", "I don't want that written.",
    "Leave it blank", "Leave it alone.", "No problem, do not write it.", "No changes until I read it."])
def test_a_refusal_is_not_an_approval(tmp_path, quote):
    path = tmp_path / "approvals.json"
    with pytest.raises(approvals.ApprovalError, match="one.*refusal.*ask the user again"):
        approvals.append(path, "demo", "one", quote, question_digest="a" * 64)
    assert not path.exists()


@pytest.mark.parametrize("quote", ["Yes, but do not submit it.", "Note 3 is fine, write it.", "ok",
    "No problem, go ahead.", "No worries, write it.", "No changes, write it as drafted.",
    "Not a problem, yes", "Leave it as drafted and write it."])
def test_a_yes_is_still_recorded(tmp_path, quote):
    rec = approvals.append(tmp_path / "a.json", "demo", "one", quote, question_digest="a" * 64)
    assert rec["quote"] == quote


def test_a_waiver_may_say_skip(tmp_path):
    def waive(quote):
        return approvals.append(tmp_path / "a.json", "demo", None, quote, kind="waiver",
                                rail="approval-manual-at-boundary", question_digest="a" * 64)
    assert waive("Skip that rail, I watched every click.")["kind"] == "waiver"
    with pytest.raises(approvals.ApprovalError, match="refusal"):
        waive("No, do not skip it.")


def test_cli_add_needs_the_draft_it_approves(run_py, tmp_path):
    path = tmp_path / "approvals.json"
    r = run_py("-m", "ltcore.approvals", "add", "--approvals", str(path), "--module-id", "demo",
               "--item", "one", "--quote", "Yes.", "--question-digest", "a" * 64)
    assert r.returncode == 3 and "--answers" in r.stderr, r.stderr
    assert not path.exists()
