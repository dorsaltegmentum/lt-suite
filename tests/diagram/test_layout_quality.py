# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Routing ends on both boxes and leaves them outward; the layout score counts what a reader sees."""
import diagram_testkit  # noqa: F401  (engine on sys.path)
import core as E
import layout_engine as LE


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


def test_layout_score_counts_crossings_bends_and_labels():
    node = dict(w=100, h=40)
    geo = dict(nodes=dict(a=dict(node, x=0, y=0), b=dict(node, x=300, y=0), c=dict(node, x=150, y=-150),
                          d=dict(node, x=150, y=150)),
               clusters=dict(s=[-60, -180, 360, 180]), key=[-60, -180, 360, 180],
               edges=[dict(a="a", b="b", pts=[[50, 0], [250, 0]]), dict(a="c", b="d", pts=[[150, -130], [150, 130]])])
    sc = LE.layout_score(geo)
    assert (sc["crossings"], sc["bends"], sc["length"], sc["label_overlaps"]) == (1, 0, 460, 0)
    geo["edges"][0]["label_at"] = dict(x=60, y=0, w=60, h=16)
    assert LE.layout_score(geo)["label_overlaps"] == 1
    geo["edges"][1]["pts"] = [[150, -130], [150, -60], [320, -60], [320, 150], [200, 150]]
    assert LE.layout_score(geo)["bends"] == 3
    assert LE.layout_score(geo)["total"] > 0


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
