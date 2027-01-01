# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rule 4: check-url output never carries a login from a URL."""
from __future__ import annotations

import json

import pytest

from ltcore import ltjs

ORIGIN = "https://lt.example.invalid"
LOGIN = "student:hunter2"
RUN = "/i/demo/student/courses/1/runs/2/run"
PLAN = {"origin": ORIGIN, "instance": "demo", "course_id": 1, "run_id": 2,
        "route_source": "datakey+location", "stop_before_page": 11,
        "pages": [{"page_index": n, "page_no": n} for n in range(1, 13)]}


# Rule 4: credentials never reach output that a host logs.
@pytest.mark.parametrize("args", [
    [f"https://{LOGIN}@lt.example.invalid{RUN}/page/2", "--from", ORIGIN],
    [f"{ORIGIN}{RUN}/page/2", "--from", f"https://{LOGIN}@[bad"],
    [f"https://{LOGIN}@lt.example.invalid{RUN}/page/2", "--from", ORIGIN,
     "--plan", "/nonexistent/plan.json"],
])
def test_check_url_never_prints_credentials(args, tmp_path, capsys):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(PLAN), encoding="utf-8", newline="\n")
    assert ltjs.main(["check-url", "--plan", str(plan), *args]) != 0
    out = capsys.readouterr()
    assert "hunter2" not in out.out + out.err


def test_bad_plan_origin_error_hides_credentials():
    code, res = ltjs.check_url(f"{ORIGIN}{RUN}/page/2",
                               {**PLAN, "origin": f"https://{LOGIN}@lt.example.invalid"})
    assert code == 2 and "hunter2" not in json.dumps(res)
