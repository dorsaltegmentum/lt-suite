# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check-url rules that a plan, a URL or a missing option could slip past."""
from __future__ import annotations

import json

import pytest

from ltcore import ltjs

ORIGIN = "https://lt.example.invalid"
RUN = f"{ORIGIN}/i/inst0001/student/courses/1/runs/101/run"
PLAN = {"origin": ORIGIN, "route_source": "datakey+location", "stop_before_page": None,
        "checkpoint_pages": [], "pages": [{"page_index": i, "page_no": i} for i in range(1, 13)]}


def test_page_numbers_are_ascii_digits():
    assert ltjs.check_url(f"{RUN}/page/12", PLAN)[0] == 0
    for url in (f"{RUN}/page/1\u0662", f"{RUN}/page/1".replace("/runs/101", "/runs/10\u0661")):
        code, r = ltjs.check_url(url, PLAN)
        assert (code, r["reason"]) == (1, "not-a-run-page")


@pytest.mark.parametrize("url,shown", [
    ("https://user:hunter2" + chr(64) + "lt.example.invalid/i/x?session_token=SECRET123#SECRET123",
     f"{ORIGIN}/i/x"),
    (f"{RUN}/page/1?session_token=SECRET123", f"{RUN}/page/1"),
    ("user:hunter2" + chr(64) + "lt.example.invalid/x", "<not an http(s) URL>"),
])
def test_check_url_prints_no_credentials(capsys, url, shown):
    ltjs.main(["check-url", "--from", url, url])
    out = capsys.readouterr()
    assert json.loads(out.out)["url"] == shown
    assert ltjs.check_url(f"{RUN}/page/1", PLAN, from_url=url)[1].get("error") is None
    assert not any(s in out.out + out.err for s in ("hunter2", "SECRET123"))


@pytest.mark.parametrize("mark", "/?#")
def test_check_url_hides_a_password_that_ends_the_host_early(capsys, mark):
    url = f"https://user:SECRET123{mark}hunter2" + chr(64) + "lt.example.invalid/i/x"
    assert ltjs.main(["check-url", "--from", url, url]) != 0
    out = capsys.readouterr()
    assert json.loads(out.out)["url"] == "https://***"
    assert not any(s in out.out + out.err for s in ("hunter2", "SECRET123"))


def test_bad_from_url_error_prints_no_credentials():
    code, r = ltjs.check_url(f"{RUN}/page/1", PLAN, from_url="https://user:hunter2" + chr(64) + "[x/")
    assert code == 2 and "hunter2" not in json.dumps(r)
