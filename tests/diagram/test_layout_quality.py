# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Routing ends on both boxes and leaves them outward; the key opens a gap only when that helps."""
from types import SimpleNamespace

import diagram_testkit  # noqa: F401  (engine on sys.path)
import pytest

import autoplace
import core as E


def box(name, x, y, w=100, h=40):
    return E.Box(id=name, x=x, y=y, w=w, h=h)


def test_straight_route_with_a_port_past_the_target_is_refused():
    s, d = box("s", 100, 0, w=200), box("d", 40, 200)       # d spans x -10..90; 0.7 of s is x = 140
    good, _ = E.auto_route(s, d, dict(shape="V", x=140), [s, d])
    assert good == []
    s, d = box("s", 0, 100, h=200), box("d", 300, 40)       # d spans y 20..60
    good, _ = E.auto_route(s, d, dict(shape="H", y=140), [s, d])
    assert good == []


def test_z_route_does_not_double_back_through_its_own_box():
    s, d = box("s", 0, 0), box("d", 300, 100)
    for ch in (-80, 400):
        good, _ = E.auto_route(s, d, dict(shape="ZH", ch=ch), [s, d])
        assert good == []
    assert E.auto_route(s, d, dict(shape="ZH", ch=150), [s, d])[0]
    s, d = box("s", 0, 0), box("d", 100, 300)
    for ch in (-80, 400):
        good, _ = E.auto_route(s, d, dict(shape="ZV", ch=ch), [s, d])
        assert good == []


@pytest.mark.parametrize("widest,tallest,want", [
    (480, 300, {}),                                  # fits as it is
    (600, 300, {"GAP_X": 56}),                       # wider columns are enough
    (480, 360, {"ROW_GAP": 58}),                     # taller rows are enough
    (9999, 300, {}), (600, 9999, {}),                # the key never fits: no gap is opened
    (700, 300, {}),                                  # it would fit only on a page over the width limit
])
def test_fit_key_keeps_a_gap_only_when_the_key_then_fits(monkeypatch, widest, tallest, want):
    class Real:                                      # the key panel grows by 4 px and 2 px per px of gap
        def __init__(self, base, data):
            w, h = 500 + 4 * (data.get("GAP_X", 28) - 28), 300 + 2 * (data.get("ROW_GAP", 26) - 26)
            self.allrects = {"key": (20, 0, 20 + w, h)}
    monkeypatch.setattr(autoplace, "Real", Real)
    monkeypatch.setattr(autoplace, "PAGE_W_MAX", 700)
    monkeypatch.setattr(autoplace, "key_fits", lambda base, w, h: w >= widest and h >= tallest)
    assert autoplace.fit_key(None, {"KEY_SPAN": (0, 1, 0, 1)}) == {"KEY_SPAN": (0, 1, 0, 1), **want}


def test_fit_key_tries_no_column_gap_for_a_key_one_column_wide(monkeypatch):
    built = []
    monkeypatch.setattr(autoplace, "Real", lambda base, data: built.append(data) or SimpleNamespace(
        allrects={"key": (20, 0, 176, 300)}))
    monkeypatch.setattr(autoplace, "key_fits", lambda base, w, h: False)
    data = {"KEY_SPAN": (1, 1, 1, 5)}
    assert autoplace.fit_key(None, data) == data and built == [data]


def trunk(kind_a, kind_b, x=100, target_b="d"):
    boxes = {b.id: b for b in (box("s", 0, 0), box("t", 0, 120), box("d", 250, 300, h=80), box("e", 250, 420))}
    y = 310 if target_b == "d" else 420
    edges = [dict(a="s", b="d", kind=kind_a, pts=[[50, 0], [100, 0], [100, 290], [200, 290]]),
             dict(a="t", b=target_b, kind=kind_b, pts=[[50, 120], [x, 120], [x, y], [200, y]])]
    return E.check(boxes, edges, {})


def test_two_kinds_on_one_line_are_a_problem():
    probs, warns, _ = trunk("stim", "req")                  # a dashed line under a solid one is invisible
    assert any("170px" in p for p in probs) and warns == []
    probs, warns, _ = trunk("stim", "stim")
    assert probs == [] and any("shared trunk" in w for w in warns)


def test_unrelated_lines_closer_than_6_px_are_a_problem():
    assert any("OVERLAP" in p for p in trunk("stim", "stim", x=103, target_b="e")[0])
    assert trunk("stim", "stim", x=92, target_b="e")[0] == []
