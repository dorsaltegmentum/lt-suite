# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""URL bypass attempts against check-url. Each test names the rule it defends."""
from __future__ import annotations

import pytest

from ltcore import ltjs

ORIGIN = "https://lt.example.invalid"
RUN = "/i/demo/student/courses/1/runs/2/run"
PLAN = {"origin": ORIGIN, "instance": "demo", "course_id": 1, "run_id": 2,
        "route_source": "datakey+location", "stop_before_page": 11,
        "pages": [{"page_index": n, "page_no": n} for n in range(1, 13)]}


# Rules 2 and 3: check-url allows only a mapped page before the stop.
@pytest.mark.parametrize("url", [
    f"{ORIGIN}{RUN}/page/1\u0660",
    f"{ORIGIN}/i/demo/student/courses/\u0661/runs/2/run/page/2",
    f"{ORIGIN}/i/demo/student/courses/1/runs/\uff12/run/page/2",
])
def test_non_ascii_digits_are_not_a_mapped_page(url):
    code, res = ltjs.check_url(url, PLAN)
    assert code == 1 and not res["allowed"], res


@pytest.mark.parametrize("url", [
    f"https://lt.example.invalid.{RUN}/page/2",
    f"{ORIGIN}:8443{RUN}/page/2",
    f"{ORIGIN}{RUN}/Page/2",
    f"{ORIGIN}{RUN}/page%2F2",
    f"{ORIGIN}{RUN}%2Fpage/2",
    f"{ORIGIN}{RUN}/page/2/..;/complete",
    f"{ORIGIN}{RUN}/COMPLETE",
    f"{ORIGIN}{RUN}/page/2?%70review=1",
    f"{ORIGIN}{RUN}/page/11#/run/page/2",
])
def test_url_variants_stay_refused(url):
    code, res = ltjs.check_url(url, PLAN)
    assert code == 1 and not res["allowed"], res
