# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An approval records a yes, and covers only the draft the user saw."""
from __future__ import annotations

import pytest

from ltcore import approvals


@pytest.mark.parametrize("quote", [
    "No. Do not write it.", "no", "Don't write p3-12.", "Don\u2019t.", "Do not write it",
    "\"Never\"", "Stop", "wait, not yet", "Skip it.", "Not yet", "Please don't write it."])
def test_a_refusal_is_not_an_approval(tmp_path, quote):
    path = tmp_path / "approvals.json"
    with pytest.raises(approvals.ApprovalError, match="one.*refusal.*ask the user again"):
        approvals.append(path, "demo", "one", quote, question_digest="a" * 64)
    assert not path.exists()


@pytest.mark.parametrize("quote", ["Yes, but do not submit it.", "Note 3 is fine, write it.", "ok"])
def test_a_yes_is_still_recorded(tmp_path, quote):
    rec = approvals.append(tmp_path / "a.json", "demo", "one", quote, question_digest="a" * 64)
    assert rec["quote"] == quote
