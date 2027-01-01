# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ltcore.ltjs: render, check-url and check-upload.

- check-url allows a planned page (exit 0) and forbids every other class (exit 1); a bad plan
  is exit 2. URL page numbers reach a flow position only through the plan's map. With --from,
  a move that passes a checkpoint page or the stop is forbidden. The Python rule and
  lt_guard.js agree on one URL table and one crossing table.
- render resolves a bare name against the skill folder from another working directory,
  prepends the guard (and lt_net.js for fill scripts), freezes the arguments, and a --stub
  output refuses to run when its base64 was altered. Rendered files land in a 0700 folder
  owned by the user, as new 0600 files; a shared, foreign or symlinked folder is refused.
- check-upload accepts only a PNG or JPEG regular file inside the data folder, up to 8 MB.
- model_answer.js is refused (exit 4) when model_answer.read is false.

Tests that execute JavaScript need node and run the output in tests/browser/harness.js.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ltcore import ltjs

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SHARED = REPO / "shared"
PLAN = HERE / "fixtures" / "plan-demo.json"
ORIGIN = "https://lt.example.invalid"
RUN = f"{ORIGIN}/i/inst0001/student/courses/1/runs/101/run"
MEASURED = "datakey+location"   # route_source of a capture whose routes capture.js measured
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64

needs_node = pytest.mark.requires_bin("node")


def cli(run_py, *args, cwd=None, env=None):
    return run_py("-m", "ltcore.ltjs", *args, cwd=cwd, env=env)


def node(spec: dict, tmp_path: Path) -> dict:
    f = tmp_path / f"spec-{len(list(tmp_path.glob('spec-*')))}.json"
    f.write_text(json.dumps(spec), encoding="utf-8", newline="\n")
    p = subprocess.run(["node", str(HERE / "run_rendered.js"), str(f)], capture_output=True,
                       text=True, timeout=60, cwd=REPO, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


# --------------------------------------------------------------------------- check-url

@pytest.mark.parametrize("url,idx", [
    (f"{RUN}/page/1", 1),
    (f"{RUN}/page/2", 2),
    (f"{RUN}/page/4/", 4),
])
def test_check_url_allows_planned_pages(run_py, url, idx):
    r = cli(run_py, "check-url", "--plan", str(PLAN), "--from", f"{RUN}/page/1", url)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["allowed"] is True and out["page_index"] == idx


FORBIDDEN = [
    (f"{RUN}/complete", "complete"),
    (f"{RUN}/complete/", "complete"),
    (f"{RUN}/checkpoint/1", "checkpoint"),
    (f"{RUN}/page/6", "report-page"),
    (f"{RUN}/page/2?preview=1", "preview"),
    (f"{RUN}/page/2?preview", "preview"),
    (f"{ORIGIN}/i/inst0001/student/courses/1/runs/101/preview/run/page/1", "preview"),
    ("https://other.example.invalid/i/inst0001/student/courses/1/runs/101/run/page/1", "other-origin"),
    ("http://lt.example.invalid/i/inst0001/student/courses/1/runs/101/run/page/1", "other-origin"),
    (f"{RUN}/page/5", "at-or-past-stop"),
    (f"{RUN}/page/3", "never-navigated"),
    (f"{RUN}/page/9", "page-not-in-plan"),
    (f"{RUN}/background", "page-not-in-plan"),   # no planned page has the Background url
    (f"{ORIGIN}/i/inst0001/student/courses/1/runs/102/run/page/1", "wrong-run"),
    (f"{ORIGIN}/i/inst0001/student/courses/2/runs/101/run/page/1", "wrong-course"),
    (f"{ORIGIN}/i/inst0002/student/courses/1/runs/101/run/page/1", "wrong-instance"),
    (f"{ORIGIN}/i/inst0001/student/courses/1", "not-a-run-page"),
    (f"{RUN}/page/1/../../complete", "bad-url"),
    (f"{RUN}/page/1\\..\\..\\complete", "bad-url"),
    ("https://user:pw" + chr(64) + "lt.example.invalid/i/inst0001/student/courses/1/runs/101/run/page/1",
     "credentials-in-url"),
    ("javascript:alert(1)", "bad-scheme"),
    (f"{RUN}/page/1 ", "bad-url"),
]


@pytest.mark.parametrize("url,reason", FORBIDDEN)
def test_check_url_forbids_each_class(run_py, url, reason):
    r = cli(run_py, "check-url", "--plan", str(PLAN), "--from", f"{RUN}/page/1", url)
    assert r.returncode == 1, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["allowed"] is False and out["reason"] == reason


def test_check_url_without_plan_forbids_every_page(run_py):
    r = cli(run_py, "check-url", "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 1
    assert json.loads(r.stdout)["reason"] == "no-plan"


@pytest.mark.parametrize("content,needle", [
    (None, "cannot read"),
    ("{not json", "not valid JSON"),
    ("[1, 2]", "JSON object"),
    ('{"origin": "https://lt.example.invalid", "stop_before_page": "x"}', "stop_before_page"),
    ('{"origin": "https://lt.example.invalid", "stop_before_page": true}', "stop_before_page"),
    ('{"origin": "https://lt.example.invalid", "stop_before_page": 4, "never_navigated": "complete"}', "never_navigated"),
    ('{"origin": "https://lt.example.invalid", "stop_before_page": 4, "never_navigated": [1.5]}', "never_navigated"),
    ('{"origin": "https://lt.example.invalid", "stop_before_page": 4, "pages": [{"page_index": "a"}]}', "page_index"),
    ('{"origin": "https://lt.example.invalid", "pages": [{"page_index": 4, "page_no": 4}]}', "no stop_before_page key"),
    ('{"origin": "https://lt.example.invalid", "boundary_map": {"doors": []}}', "no stop_before_page key"),
    ('{"origin": "https://lt.example.invalid/path"}', "origin"),
    ('{"origin": "https://lt.example.invalid", "instance": "../x"}', "instance"),
])
def test_check_url_bad_plan_is_exit_2(run_py, tmp_path, content, needle):
    p = tmp_path / "plan.json"
    if content is not None:
        p.write_text(content, encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--plan", str(p), "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert needle in (r.stdout + r.stderr)


def test_check_url_needs_the_tabs_current_url(run_py):
    # Without --from the crossing rule cannot run, so a move past a checkpoint would exit 0.
    r = cli(run_py, "check-url", "--plan", str(PLAN), f"{RUN}/page/1")
    assert r.returncode == 2 and "--from" in r.stderr and r.stdout == ""


def test_check_url_start_up_loads_no_unused_module(run_py):
    def loaded(*args):
        r = run_py("-X", "importtime", *args)
        assert r.returncode == 0, r.stderr
        return {line.rpartition("|")[2].strip() for line in r.stderr.splitlines()}
    # Python 3.14's argparse loads inspect by itself once a parser runs.
    ours = loaded(str(SHARED / "ltcore" / "ltjs.py"), "check-url", "--plan", str(PLAN), "--from", f"{RUN}/page/1",
                  f"{RUN}/page/2") - loaded("-c", "import argparse; argparse.ArgumentParser().parse_args([])")
    assert "ltcore.config" in ours
    assert not ours & {"subprocess", "importlib.util", "inspect", "hashlib", "ltcore.rat", "ltcore.store"}


def test_check_url_plan_without_origin_needs_config(run_py, tmp_path):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps({"route_source": MEASURED, "stop_before_page": 4, "pages": [
        {"page_index": i, "page_no": i} for i in (1, 2, 3, 4)]}), encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--plan", str(p), "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 2 and "lt.origin" in r.stderr
    cfg = tmp_path / "c.toml"
    cfg.write_text(f'[lt]\norigin = "{ORIGIN}"\n', encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--config", str(cfg), "--plan", str(p), "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 0, r.stdout + r.stderr
    r = cli(run_py, "check-url", "--config", str(cfg), "--plan", str(p), "--from", f"{RUN}/page/1", f"{RUN}/page/4")
    assert r.returncode == 1 and json.loads(r.stdout)["reason"] == "at-or-past-stop"


def test_check_url_config_origin_conflict_forbids(run_py, tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text('[lt]\norigin = "https://example.lt.app"\n', encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--config", str(cfg), "--plan", str(PLAN), "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 1
    assert json.loads(r.stdout)["reason"] == "origin-conflict"


def test_check_url_needs_the_plans_page_map():
    # URL page numbers count content pages only; without the plan's map a number is no position.
    plan = {"origin": ORIGIN, "route_source": MEASURED, "stop_before_page": 3, "report_pages": [2]}
    assert ltjs.check_url(f"{RUN}/page/1", plan)[1]["reason"] == "plan-has-no-page-map"
    assert ltjs.check_url(f"{RUN}/page/1", plan)[0] == 1
    # /run/background has no number either; only a captured url maps it.
    assert ltjs.check_url(f"{RUN}/background", plan)[1]["reason"] == "plan-has-no-page-map"
    plan["flow_pages"] = [{"page_index": 1, "page_no": 1}, {"page_index": 2, "page_no": 2},
                          {"page_index": 3, "page_no": 3}]
    assert ltjs.check_url(f"{RUN}/page/1", plan)[0] == 0
    assert ltjs.check_url(f"{RUN}/page/2", plan)[1]["reason"] == "report-page"
    assert ltjs.check_url(f"{RUN}/page/3", plan)[1]["reason"] == "at-or-past-stop"
    assert ltjs.check_url(f"{RUN}/page/4", plan)[1]["reason"] == "page-not-in-plan"
    plan = {"origin": ORIGIN, "route_source": MEASURED, "stop_before_page": None,
            "pages": [{"page_index": 2, "page_no": 2}, {"page_index": 7, "page_no": 7}],
            "boundary_map": {"never_navigated": [{"route": "/run/page/2"}]}}
    assert ltjs.check_url(f"{RUN}/page/2", plan)[1]["reason"] == "never-navigated"
    assert ltjs.check_url(f"{RUN}/page/7", plan)[0] == 0


def test_check_url_refuses_checkpoint_pages_from_every_plan_field():
    base = {"origin": ORIGIN, "route_source": MEASURED, "stop_before_page": None,
            "pages": [{"page_index": i, "page_no": i} for i in range(1, 9)]}
    for extra in ({"checkpoint_pages": [4]},
                  {"boundary_map": {"doors": [{"class": "checkpoint-page", "page_index": 4}]}},
                  {"first_boundary": {"class": "checkpoint-page", "page_index": 4}},
                  {"flow_pages": [{"page_index": 4, "is_checkpoint": True}]}):
        plan = {**base, **extra}
        assert ltjs.policy_from_plan(plan)["checkpoint_indexes"] == [4], extra
        assert ltjs.check_url(f"{RUN}/page/4", plan)[1]["reason"] == "checkpoint"


CROSS_PLAN = {"origin": ORIGIN, "instance": "inst0001", "course_id": 1, "run_id": 101,
              "route_source": MEASURED, "stop_before_page": 9, "checkpoint_pages": [4], "report_pages": [3],
              "flow_pages": [{"page_index": i, "page_no": n} for i, n in
                             ((1, 1), (2, 2), (3, 3), (5, 4), (6, 5), (7, 6), (8, 7), (9, 8))]}


@pytest.mark.parametrize("frm,to,code,reason", [
    ("page/1", "page/2", 0, "allowed"),
    ("page/2", "page/1", 0, "allowed"),
    ("page/1", "page/4", 1, "crosses-checkpoint"),   # page/4 is flow 5, past the checkpoint at 4
    ("page/6", "page/2", 1, "crosses-checkpoint"),   # backwards across it too
    ("page/1", "page/3", 1, "report-page"),
    ("page/2", "page/6", 1, "crosses-checkpoint"),
    ("page/5", "page/6", 0, "allowed"),
    ("page/3", "page/1", 0, "allowed"),              # a report page may be left
    ("page/12", "page/1", 1, "current-not-in-plan"),
    ("complete", "page/1", 1, "current-not-in-plan"),
    ("OUTSIDE", "page/1", 0, "allowed"),
    ("OTHER-RUN", "page/2", 0, "allowed"),
])
def test_check_url_from_refuses_moves_past_a_checkpoint(run_py, tmp_path, frm, to, code, reason):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(CROSS_PLAN), encoding="utf-8", newline="\n")
    src = {"OUTSIDE": f"{ORIGIN}/i/inst0001/student/courses/1",
           "OTHER-RUN": f"{ORIGIN}/i/inst0001/student/courses/1/runs/102/run/page/9"}.get(frm, f"{RUN}/{frm}")
    r = cli(run_py, "check-url", "--plan", str(plan), "--from", src, f"{RUN}/{to}")
    assert r.returncode == code, r.stdout + r.stderr
    assert json.loads(r.stdout)["reason"] == reason


def test_check_url_from_stop_and_bad_input(run_py, tmp_path):
    plan = {**CROSS_PLAN, "checkpoint_pages": [], "stop_before_page": 4}
    assert ltjs.check_url(f"{RUN}/page/1", plan, from_url=f"{RUN}/page/6")[1]["reason"] == "crosses-stop"
    assert ltjs.check_url(f"{RUN}/page/2", plan, from_url=f"{RUN}/page/1")[1]["crossing"] == "checked"
    assert ltjs.check_url(f"{RUN}/page/2", plan)[1]["crossing"] == "not-checked"
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--plan", str(p), "--from", "not a url", f"{RUN}/page/1")
    assert r.returncode == 2 and json.loads(r.stdout)["reason"] == "bad-from-url"


# Lt serves a Background page at /run/background and flow page N at /run/page/N-1. Flow: 1
# Background, 2 and 3 content, 4 a live checkpoint (K), 5 and 6 content, 7 the report page.
BG_ROUTES = ((1, None, "background"), (2, 1, "page/1"), (3, 2, "page/2"), (5, 3, "page/3"), (6, 4, "page/4"))
BACKGROUND_PLAN = {"origin": ORIGIN, "instance": "inst0001", "course_id": 1, "run_id": 101,
                   "route_source": "datakey+location", "stop_before_page": None,
                   "checkpoint_pages": [4], "report_pages": [7],
                   "flow_pages": [{"page_index": i, "page_no": n, "url": f"{RUN}/{r}"} for i, n, r in BG_ROUTES]
                   + [{"page_index": 4, "is_checkpoint": True}, {"page_index": 7, "is_report_page": True}]}
# The same module as a capture without route_source recorded it: URLs by content ordinal.
LEGACY_BACKGROUND_PLAN = {**BACKGROUND_PLAN, "route_source": None, "flow_pages": [
    {"page_index": i, "page_no": n, "url": f"{RUN}/page/{n}", "title": t} for i, n, t in
    ((1, 1, "Background Information"), (2, 2, "a"), (3, 3, "b"), (5, 4, "c"), (6, 5, "d"))]}


def plan_023(checkpoint: bool) -> dict:
    """A fill plan in the 0.2.3 shape: no route_source key, no titles, no source_url. Flow: 1
    Background, 2 and 3 content, 4 a live checkpoint (or content), 5 content, 6 the report
    page. Its URLs count content pages by ordinal, so /run/page/<n> sits one flow page late."""
    k = 4 if checkpoint else None
    flow = [{"page_index": i, "page_no": n, "url": f"{RUN}/page/{n}" if n else None,
             "is_checkpoint": i == k, "is_report_page": i == 6}
            for i, n in ((1, 1), (2, 2), (3, 3), (4, None if checkpoint else 4),
                         (5, 4 if checkpoint else 5), (6, None))]
    return {"module_id": "c1-r101", "origin": ORIGIN, "instance": "inst0001", "course_id": 1,
            "run_id": 101, "stop_before_page": k, "never_navigated": [{"route": "complete"}],
            "never_navigated_pages": [6], "report_pages": [6],
            "checkpoint_pages": [k] if k else [], "flow_pages": flow,
            "pages": [{"page_index": 3, "page_no": 3, "url": f"{RUN}/page/3"}]}


def test_check_url_maps_a_measured_background_route():
    assert ltjs.check_url(f"{RUN}/background", BACKGROUND_PLAN)[1]["page_index"] == 1
    assert ltjs.check_url(f"{RUN}/page/1", BACKGROUND_PLAN)[1]["page_index"] == 2
    assert ltjs.check_url(f"{RUN}/page/2", BACKGROUND_PLAN, from_url=f"{RUN}/background")[0] == 0
    assert ltjs.check_url(f"{RUN}/page/5", BACKGROUND_PLAN)[1]["reason"] == "page-not-in-plan"


def test_background_and_checkpoint_forbid_the_first_page_after_k():
    # /run/page/3 is flow 5, the first page after the checkpoint at K=4. An ordinal map sent it
    # to flow 3, before K, and allowed the move.
    code, r = ltjs.check_url(f"{RUN}/page/3", BACKGROUND_PLAN, from_url=f"{RUN}/page/1")
    assert (code, r["reason"], r["page_index"]) == (1, "crosses-checkpoint", 4)
    code, r = ltjs.check_url(f"{RUN}/page/3", {**BACKGROUND_PLAN, "stop_before_page": 4})
    assert (code, r["reason"], r["page_index"]) == (1, "at-or-past-stop", 5)
    assert ltjs.check_url(f"{RUN}/page/2", BACKGROUND_PLAN, from_url=f"{RUN}/page/1")[0] == 0


def test_legacy_capture_with_a_background_page_gets_no_route_map(run_py, tmp_path):
    pol = ltjs.policy_from_plan(LEGACY_BACKGROUND_PLAN)
    assert (pol["page_map"], pol["url_map"], pol["mapped"]) == ({}, {}, False)
    assert pol["route_refusal"] == ltjs.LEGACY_CAPTURE
    for rest in ("page/1", "page/3", "background"):
        code, r = ltjs.check_url(f"{RUN}/{rest}", LEGACY_BACKGROUND_PLAN)
        assert (code, r["reason"]) == (1, "recapture-needed"), rest
        # capture.py has no --arg; only the tool route renders with it.
        assert "Re-capture" in r["error"] and "capture.py --module-only" in r["error"]
        assert "by the tool route, render capture with --arg module_only=true" in r["error"]
    p = tmp_path / "legacy.json"
    p.write_text(json.dumps(LEGACY_BACKGROUND_PLAN), encoding="utf-8", newline="\n")
    r = cli(run_py, "check-url", "--plan", str(p), "--from", f"{RUN}/page/1", f"{RUN}/page/1")
    assert r.returncode == 1 and json.loads(r.stdout)["reason"] == "recapture-needed"
    assert "Re-capture the module" in r.stderr


def test_every_unmarked_capture_is_refused_whatever_its_titles():
    # A Background page titled anything, or no Background page at all: without route_source
    # nothing tells the two apart, so the routes are refused either way.
    plain = [{"page_index": i, "page_no": i, "url": f"{RUN}/page/{i}", "title": f"p{i}"} for i in (1, 2, 3)]
    for doc in ({"pages": plain},
                {"pages": [{**plain[0], "title": "Pre-reading"}] + plain[1:], "checkpoint_pages": [3]},
                {"pages": plain, "source_url": f"{RUN}/page/1"},
                {"pages": plain, "route_source": None}):
        assert ltjs.route_refusal(doc) == ltjs.LEGACY_CAPTURE, doc
    for doc in ({"pages": plain, "route_refusal": "stop"}, {"pages": plain, "route_source": "ordinal"}):
        assert ltjs.route_refusal(doc), doc
    assert ltjs.route_refusal({"pages": plain, "route_source": MEASURED}) is None
    # A plan carries the key even when it is null; a plan without the key predates the mark.
    assert ltjs.plan_route_refusal({"pages": plain}) == ltjs.LEGACY_PLAN
    assert ltjs.plan_route_refusal({"pages": plain, "route_source": None}) == ltjs.LEGACY_CAPTURE
    assert ltjs.plan_route_refusal({"pages": plain, "route_source": MEASURED}) is None


@pytest.mark.parametrize("checkpoint", [True, False], ids=["checkpoint", "no-checkpoint"])
def test_a_plan_built_before_route_source_is_refused(run_py, tmp_path, checkpoint):
    plan = plan_023(checkpoint)
    pol = ltjs.policy_from_plan(plan)
    assert (pol["page_map"], pol["url_map"], pol["route_refusal"]) == ({}, {}, ltjs.LEGACY_PLAN)
    assert "rebuild the plan" in pol["route_refusal"]
    # The checkpoint and report pages still come from page_index, which Lt's own order set.
    assert pol["checkpoint_indexes"] == ([4] if checkpoint else []) and pol["report_indexes"] == [6]
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8", newline="\n")
    for frm, to in (("page/2", "page/3"), ("page/2", "page/1"), ("page/2", "background")):
        r = cli(run_py, "check-url", "--plan", str(p), "--from", f"{RUN}/{frm}", f"{RUN}/{to}")
        assert r.returncode == 1, (frm, to, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        assert out["reason"] == "recapture-needed" and out["page_index"] is None, (frm, to)
        assert "rebuild the plan" in r.stderr


@needs_node
@pytest.mark.parametrize("checkpoint", [True, False], ids=["checkpoint", "no-checkpoint"])
def test_rendered_guard_refuses_a_plan_built_before_route_source(tmp_path, checkpoint):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan_023(checkpoint)), encoding="utf-8", newline="\n")
    info = ltjs.render("guard", form="function", plan=str(p), out_dir=tmp_path / "o")
    assert info["guard"] == "plan"
    out = node({"mode": "run", "file": info["path"], "path": "/i/inst0001/student/courses/1/runs/101/run/page/2",
                "navigate": [f"{RUN}/page/3", f"{RUN}/page/1", f"{RUN}/background"]}, tmp_path)
    assert [n["canceled"] for n in out["navigate"]] == [True, True, True]
    pol = ltjs.policy_from_plan(plan_023(checkpoint))
    js = node({"mode": "decide", "policy": pol, "from": f"{RUN}/page/2", "urls": [f"{RUN}/page/3"]}, tmp_path)
    assert (js[0]["allowed"], js[0]["reason"]) == (False, "recapture-needed")


@pytest.mark.parametrize("pages,needle", [
    ([(2, 1, "page/1"), (3, 1, None)], "both claim /run/page/1"),
    ([(2, None, "page/1"), (3, 1, None)], "both claim /run/page/1"),
    ([(1, None, "background"), (2, None, "background")], "both claim"),
    ([(2, 1, "page/2")], "claims both /run/page/1 and /run/page/2"),
    ([(1, 1, "background")], "is the Background page and also claims"),
    ([(1, None, "background"), (21, 21, "page/21")], "at most 19 numbered pages"),  # Background and K=3
    ([(5, 5, None)], "at most 4 numbered pages"),
])
def test_conflicting_routes_are_a_bad_plan(pages, needle):
    plan = {"origin": ORIGIN, "route_source": "datakey+location", "stop_before_page": None, "checkpoint_pages": [3],
            "pages": [{"page_index": i, "page_no": n, "url": f"{RUN}/{r}" if r else None} for i, n, r in pages]}
    code, r = ltjs.check_url(f"{RUN}/page/1", plan)
    assert (code, r["reason"]) == (2, "bad-plan")
    assert needle in r["error"] and "Re-capture" in r["error"]


def test_policy_normalizes_plan_fields():
    pol = ltjs.policy_from_plan(json.loads(PLAN.read_text(encoding="utf-8")))
    assert pol["mode"] == "plan" and pol["origin"] == ORIGIN and pol["mapped"] is True
    assert pol["page_map"] == {"1": 1, "2": 2, "3": 3, "4": 4, "5": 6, "6": 7}
    assert pol["report_indexes"] == [7] and pol["never_indexes"] == [3]
    assert pol["checkpoint_indexes"] == [5]
    assert pol["never_routes"] == ["complete"]
    assert ltjs.policy_from_plan(None) == {"mode": "block-all", "origin": None}
    assert ltjs.normalize_origin("HTTPS://LT.Example.invalid:443/") == ORIGIN


URL_TABLE = [u for u, _ in FORBIDDEN if "\\" not in u and " " not in u and ".." not in u] + [
    f"{RUN}/page/1", f"{RUN}/page/2", f"{RUN}/page/4", f"{RUN}/background",
    f"{RUN}/page/7", f"{ORIGIN}:443/i/inst0001/student/courses/1/runs/101/run/page/1",
    f"{RUN}/page/1#x", f"{RUN}/Preview/page/1",
]


@needs_node
def test_python_and_guard_classify_agree(tmp_path):
    plans = [json.loads(PLAN.read_text(encoding="utf-8")), {"origin": ORIGIN, "stop_before_page": 3, "report_pages": [2]},
             {"origin": ORIGIN, "stop_before_page": None}, None, CROSS_PLAN, BACKGROUND_PLAN, LEGACY_BACKGROUND_PLAN]
    for plan in plans:
        pol = ltjs.policy_from_plan(plan)
        py = [ltjs.classify(u, pol) for u in URL_TABLE]
        js = node({"mode": "classify", "policy": pol, "urls": URL_TABLE}, tmp_path)
        for u, a, b in zip(URL_TABLE, py, js):
            assert (a["allowed"], a["reason"], a["page_index"]) == (b["allowed"], b["reason"], b["page_index"]), u


@needs_node
@pytest.mark.parametrize("plan", [CROSS_PLAN, BACKGROUND_PLAN, LEGACY_BACKGROUND_PLAN], ids=["cross", "background", "legacy"])
def test_python_and_guard_agree_on_crossing(tmp_path, plan):
    pol = ltjs.policy_from_plan(plan)
    froms = [f"{RUN}/page/{n}" for n in (1, 2, 5, 6, 12)] + [f"{RUN}/background", f"{RUN}/complete",
                                                              f"{ORIGIN}/i/inst0001/student/courses/1"]
    dests = [f"{RUN}/page/{n}" for n in (1, 2, 3, 4, 6, 8, 9)] + [f"{RUN}/background"]
    for frm in froms:
        cases = [d for d in dests if d.rstrip("/") != frm]
        js = node({"mode": "decide", "policy": pol, "from": frm, "urls": cases}, tmp_path)
        for d, b in zip(cases, js):
            a = ltjs.decide(d, pol, frm)
            assert (a["allowed"], a["reason"]) == (b["allowed"], b["reason"]), (frm, d)


# --------------------------------------------------------------------------- render

def make_skill(tmp_path: Path, name: str = "demo-skill") -> Path:
    """A skill folder laid out as tools/sync_shared.py writes it, with its own page script."""
    skill = tmp_path / "skills" / name
    sh = skill / "scripts" / "_shared"
    (sh / "ltcore").mkdir(parents=True)
    for f in (SHARED / "ltcore").glob("*.py"):
        shutil.copy2(f, sh / "ltcore" / f.name)
    shutil.copytree(SHARED / "browser", sh / "browser")
    (sh / "schemas").mkdir()
    shutil.copy2(SHARED / "schemas" / "config.schema.json", sh / "schemas" / "config.schema.json")
    for extra in ("config.defaults.toml", "style.defaults.toml"):
        if (SHARED / extra).is_file():
            shutil.copy2(SHARED / extra, sh / extra)
    b = skill / "scripts" / "browser"
    b.mkdir()
    (b / "ping.js").write_text(
        "globalThis.__ran = true;\nreturn { ok: true, who: 'skill-ping', x: __LT_ARGS__.x };\n", encoding="utf-8", newline="\n")
    (b / "model_answer.js").write_text("return { ok: true, keys: 0 };\n", encoding="utf-8", newline="\n")
    return skill


def render_in(skill: Path, run_py, *args, cwd: Path, env=None):
    script = skill / "scripts" / "_shared" / "ltcore" / "ltjs.py"
    r = run_py(str(script), "render", *args, cwd=cwd, env=env, shared_on_path=False)
    return r


def test_render_resolves_names_in_the_skill_from_another_cwd(run_py, tmp_path):
    skill = make_skill(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "scripts" / "browser").mkdir(parents=True)
    (elsewhere / "scripts" / "browser" / "ping.js").write_text("return 'decoy';\n", encoding="utf-8", newline="\n")
    (elsewhere / "ping.js").write_text("return 'decoy';\n", encoding="utf-8", newline="\n")
    out = tmp_path / "out"
    r = render_in(skill, run_py, "ping", "--form", "function", "--no-stub", "--arg", "x=7", "--out-dir", str(out), cwd=elsewhere)
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout)
    text = Path(info["path"]).read_text(encoding="utf-8")
    assert "skill-ping" in text and "decoy" not in text
    assert Path(info["source"]) == skill / "scripts" / "browser" / "ping.js"
    assert Path(info["path"]).parent == out
    assert info["form"] == "function" and info["net"] is False and info["guard"] == "block-all"
    assert info["bytes"] == len(text.encode()) and info["sha256"][:8] in Path(info["path"]).name
    r = render_in(skill, run_py, "guard", "--form", "function", "--out-dir", str(out), cwd=elsewhere)
    assert r.returncode == 0, r.stderr
    assert Path(json.loads(r.stdout)["source"]) == skill / "scripts" / "_shared" / "browser" / "guard.js"
    r = render_in(skill, run_py, "nosuch", "--out-dir", str(out), cwd=elsewhere)
    assert r.returncode == 2 and "no page script named" in r.stderr
    r = render_in(skill, run_py, "lt_guard", "--out-dir", str(out), cwd=elsewhere)
    assert r.returncode == 2


def test_render_refuses_model_answer_when_reading_is_off(run_py, tmp_path):
    skill = make_skill(tmp_path)
    cfg = tmp_path / "c.toml"
    cfg.write_text("[model_answer]\nread = false\n", encoding="utf-8", newline="\n")
    r = render_in(skill, run_py, "model_answer", "--config", str(cfg), "--out-dir", str(tmp_path / "o"), cwd=tmp_path)
    assert r.returncode == 4 and "model_answer.read is false" in r.stderr
    assert not (tmp_path / "o").exists()
    cfg.write_text("[model_answer]\nread = true\n", encoding="utf-8", newline="\n")
    r = render_in(skill, run_py, "model_answer", "--config", str(cfg), "--out-dir", str(tmp_path / "o"), cwd=tmp_path)
    assert r.returncode == 0, r.stderr


def test_render_prepends_guard_always_and_net_for_fill(tmp_path):
    body = tmp_path / "x.js"
    body.write_text("return { ok: true };\n", encoding="utf-8", newline="\n")
    plain = ltjs.render(str(body), form="function", stub=False, out_dir=tmp_path / "o")
    text = Path(plain["path"]).read_text(encoding="utf-8")
    assert "LtGuard" in text and "globalThis.LtNet" not in text and plain["net"] is False
    fill = tmp_path / "_fill-demo-p1.js"
    fill.write_text("return { ok: true };\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(fill), form="function", stub=False, out_dir=tmp_path / "o")
    assert info["net"] is True and "LtNet" in Path(info["path"]).read_text(encoding="utf-8")
    assert ltjs.render(str(fill), form="function", net=False, out_dir=tmp_path / "o")["net"] is False
    assert ltjs.render(str(body), form="function", net=True, out_dir=tmp_path / "o")["net"] is True
    fill_dir = tmp_path / "skills" / "lt-module-fill" / "scripts" / "browser"
    fill_dir.mkdir(parents=True)
    (fill_dir / "probe.js").write_text("return 1;\n", encoding="utf-8", newline="\n")
    assert ltjs.render(str(fill_dir / "probe.js"), out_dir=tmp_path / "o")["net"] is True


def test_render_forms_and_adapter_defaults(tmp_path, run_py):
    body = tmp_path / "x.js"
    body.write_text("return { ok: true };\n", encoding="utf-8", newline="\n")
    e = Path(ltjs.render(str(body), form="expression", out_dir=tmp_path / "o")["path"]).read_text(encoding="utf-8")
    f = Path(ltjs.render(str(body), form="function", out_dir=tmp_path / "o")["path"]).read_text(encoding="utf-8")
    assert e.startswith("await (async () => {") and e.rstrip().endswith(")();")
    assert f.startswith("async () => {") and f.rstrip().endswith("}")
    cfg = tmp_path / "c.toml"
    for adapter, form, stub in [("auto", "expression", True), ("claude-in-chrome", "expression", True), ("chrome-devtools-mcp", "function", False),
                                ("playwright-mcp", "function", False), ("manual-paste", "expression", False)]:
        cfg.write_text(f'[browser]\nadapter = "{adapter}"\n', encoding="utf-8", newline="\n")
        r = cli(run_py, "render", str(body), "--config", str(cfg), "--out-dir", str(tmp_path / "o"))
        info = json.loads(r.stdout)
        assert (info["form"], info["stub"]) == (form, stub), adapter


def test_render_out_dir_defaults(run_py, tmp_path):
    body = tmp_path / "x.js"
    body.write_text("return 1;\n", encoding="utf-8", newline="\n")
    t = tmp_path / "tmp"
    t.mkdir()
    r = cli(run_py, "render", str(body), env={"TMPDIR": str(t)})
    assert r.returncode == 0, r.stderr
    p = Path(json.loads(r.stdout)["path"])
    want = "lt-suite-js" if not hasattr(os, "getuid") else f"lt-suite-js-{os.getuid()}"
    assert p.parent == t / want
    if os.name == "posix":
        assert (p.parent.stat().st_mode & 0o777) == 0o700
    cfg = tmp_path / "c.toml"
    cfg.write_text('[browser]\njs_tmp_dir = "js-here"\n', encoding="utf-8", newline="\n")
    r = cli(run_py, "render", str(body), "--config", str(cfg))
    assert Path(json.loads(r.stdout)["path"]).parent == tmp_path / "js-here"


def test_render_argument_errors(run_py, tmp_path):
    body = tmp_path / "x.js"
    body.write_text("return 1;\n", encoding="utf-8", newline="\n")
    o = str(tmp_path / "o")
    assert cli(run_py, "render", str(body), "--arg", "novalue", "--out-dir", o).returncode == 2
    assert cli(run_py, "render", str(body), "--arg-json", "k={bad", "--out-dir", o).returncode == 2
    assert cli(run_py, "render", str(body), "--arg", "bad-key=1", "--out-dir", o).returncode == 2
    (tmp_path / "a.json").write_text("[1]", encoding="utf-8", newline="\n")
    assert cli(run_py, "render", str(body), "--args-file", str(tmp_path / "a.json"), "--out-dir", o).returncode == 2
    (tmp_path / "p.json").write_text('{"stop_before_page": "x"}', encoding="utf-8", newline="\n")
    r = cli(run_py, "render", str(body), "--plan", str(tmp_path / "p.json"), "--out-dir", o)
    assert r.returncode == 2 and "bad plan" in r.stderr
    assert cli(run_py, "render", str(tmp_path / "missing.js"), "--out-dir", o).returncode == 2


@needs_node
@pytest.mark.parametrize("form", ["expression", "function"])
def test_rendered_script_runs_and_carries_guard_trips(tmp_path, form):
    body = tmp_path / "x.js"
    body.write_text("globalThis.__ran = true;\nreturn { ok: true, n: __LT_ARGS__.n, s: __LT_ARGS__.s };\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(body), form=form, args={"n": 3, "s": "</script> \"'"}, out_dir=tmp_path / "o")
    out = node({"mode": "run", "file": info["path"], "raw_commit": True}, tmp_path)
    assert out["ran"] is True
    assert out["result"] == {"ok": True, "n": 3, "s": "</script> \"'", "guard_trips": 0}
    assert out["raw_commit_threw"] is True and out["commits"] == 0


@needs_node
def test_arguments_are_frozen_and_proto_safe(tmp_path):
    body = tmp_path / "x.js"
    body.write_text(
        "let threw = false;\n"
        "try { __LT_ARGS__.a.b = 2; } catch (e) { threw = true; }\n"
        "return { frozen: Object.isFrozen(__LT_ARGS__) && Object.isFrozen(__LT_ARGS__.a), threw,\n"
        "  b: __LT_ARGS__.a.b, own: Object.prototype.hasOwnProperty.call(__LT_ARGS__, '__proto__'),\n"
        "  polluted: ({}).polluted === true || __LT_ARGS__.polluted === true };\n", encoding="utf-8", newline="\n")
    args_file = tmp_path / "args.json"
    args_file.write_text('{"__proto__": {"polluted": true}, "a": {"b": 1}}', encoding="utf-8", newline="\n")
    info = ltjs.render(str(body), form="function", args=json.loads(args_file.read_text(encoding="utf-8")), out_dir=tmp_path / "o")
    out = node({"mode": "run", "file": info["path"]}, tmp_path)
    # Page scripts run in sloppy mode, so the write fails silently; the value stays.
    assert out["result"]["frozen"] is True
    assert out["result"]["b"] == 1 and out["result"]["own"] is True and out["result"]["polluted"] is False


@needs_node
def test_stub_runs_when_intact_and_refuses_a_changed_byte(tmp_path):
    body = tmp_path / "x.js"
    body.write_text("globalThis.__ran = true;\nreturn { ok: true, who: 'stubbed' };\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(body), form="expression", stub=True, out_dir=tmp_path / "o")
    text = Path(info["path"]).read_text(encoding="utf-8")
    assert info["stub"] is True and "crypto.subtle.digest" in text and "new Function" in text
    out = node({"mode": "run", "file": info["path"]}, tmp_path)
    assert out["ran"] is True and out["result"]["who"] == "stubbed" and out["result"]["guard_trips"] == 0

    start = text.index('const B64 = "') + len('const B64 = "')
    i = start + 40
    swapped = "A" if text[i] != "A" else "B"
    bad = tmp_path / "bad.js"
    bad.write_text(text[:i] + swapped + text[i + 1:], encoding="utf-8", newline="\n")
    out = node({"mode": "run", "file": str(bad)}, tmp_path)
    assert out["ran"] is False
    assert out["result"]["ok"] is False and out["result"]["fatal"] == "stub-hash-mismatch"

    broken = tmp_path / "broken.js"
    broken.write_text(text[:start] + "!!" + text[start + 2:], encoding="utf-8", newline="\n")
    out = node({"mode": "run", "file": str(broken)}, tmp_path)
    assert out["ran"] is False and out["result"]["fatal"] == "stub-hash-mismatch"


@needs_node
def test_rendered_guard_with_plan_cancels_boundary_navigation(tmp_path):
    info = ltjs.render("guard", form="function", plan=str(PLAN), out_dir=tmp_path / "o")
    assert info["guard"] == "plan"
    out = node({"mode": "run", "file": info["path"], "path": "/i/inst0001/student/courses/1/runs/101/run/page/1",
                "navigate": [f"{RUN}/page/2", f"{RUN}/page/5", f"{RUN}/complete"]}, tmp_path)
    assert out["result"]["ok"] is True and out["result"]["policy"] == "plan"
    assert [n["canceled"] for n in out["navigate"]] == [False, True, True]
    assert out["trips"] == 2


@needs_node
def test_rendered_script_refuses_forbidden_route(tmp_path):
    body = tmp_path / "x.js"
    body.write_text("globalThis.__ran = true;\nreturn { ok: true };\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(body), form="function", out_dir=tmp_path / "o")
    out = node({"mode": "run", "file": info["path"], "path": "/i/inst0001/student/courses/1/runs/101/run/complete"}, tmp_path)
    assert out["ran"] is False
    assert out["result"] == {"ok": False, "fatal": "forbidden-route", "route": "complete", "guard_trips": 0}


@needs_node
def test_fill_render_installs_lt_net(tmp_path):
    body = tmp_path / "_fill-demo-p1.js"
    body.write_text("return { ok: true, net: typeof LtNet.expect };\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(body), form="function", out_dir=tmp_path / "o")
    out = node({"mode": "run", "file": info["path"]}, tmp_path)
    assert out["result"]["net"] == "function" and out["net_installed"] is True


# --------------------------------------------------------------------------- upload

@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    (d / "runs" / "m1").mkdir(parents=True)
    return d


def test_check_upload_accepts_png_and_jpeg_inside_the_data_dir(run_py, data_dir):
    for name, raw, mime in (("a.png", PNG, "image/png"), ("b.jpg", JPEG, "image/jpeg")):
        f = data_dir / "runs" / "m1" / name
        f.write_bytes(raw)
        r = cli(run_py, "check-upload", "--data-dir", str(data_dir), str(f))
        assert r.returncode == 0, r.stdout + r.stderr
        out = json.loads(r.stdout)
        assert out["ok"] is True and out["type"] == mime and out["bytes"] == len(raw)


def test_check_upload_refusals(run_py, tmp_path, data_dir):
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    big = data_dir / "big.png"
    big.write_bytes(PNG + b"\x00" * (ltjs.MAX_UPLOAD))
    text = data_dir / "fake.png"
    text.write_bytes(b"GIF89a" + b"\x00" * 10)
    empty = data_dir / "empty.png"
    empty.write_bytes(b"")
    link = data_dir / "link.png"
    os.symlink(outside, link)
    inner_link = data_dir / "inner-link.png"
    (data_dir / "real.png").write_bytes(PNG)
    os.symlink(data_dir / "real.png", inner_link)
    cases = [(outside, "outside the data folder"), (big, "limit"), (text, "magic"), (empty, "empty"),
             (link, "symlink"), (inner_link, "symlink"), (data_dir / "runs", "regular file"),
             (data_dir / "missing.png", "cannot read")]
    for path, needle in cases:
        r = cli(run_py, "check-upload", "--data-dir", str(data_dir), str(path))
        assert r.returncode == 1, (path, r.stdout)
        assert needle in json.loads(r.stdout)["reason"], (path, r.stdout)


def test_check_upload_uses_the_data_dir_from_env(run_py, data_dir):
    f = data_dir / "a.png"
    f.write_bytes(PNG)
    r = cli(run_py, "check-upload", str(f), env={"LT_SUITE_DATA": str(data_dir)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["data_dir"] == str(data_dir)


def test_render_upload_embeds_checked_bytes(run_py, tmp_path, data_dir):
    import base64
    import hashlib
    skill = make_skill(tmp_path)
    (skill / "scripts" / "browser" / "upload.js").write_text(
        "return { ok: true, sha: __LT_ARGS__.file.sha256, panel: __LT_ARGS__.panel };\n", encoding="utf-8", newline="\n")
    f = data_dir / "runs" / "m1" / "label.png"
    f.write_bytes(PNG)
    r = render_in(skill, run_py, "upload", "--form", "function", "--arg", "panel=p7", "--file", str(f),
                  "--data-dir", str(data_dir), "--out-dir", str(tmp_path / "o"), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout)
    text = Path(info["path"]).read_text(encoding="utf-8")
    assert info["net"] is True
    assert base64.b64encode(PNG).decode() in text.replace("\\", "")
    assert hashlib.sha256(PNG).hexdigest() in text
    outside = tmp_path / "x.png"
    outside.write_bytes(PNG)
    r = render_in(skill, run_py, "upload", "--file", str(outside), "--data-dir", str(data_dir),
                  "--out-dir", str(tmp_path / "o"), cwd=tmp_path)
    assert r.returncode == 1 and "upload refused" in r.stderr


def test_render_upload_takes_the_single_attempt_flag_only_from_a_recorded_approval(run_py, tmp_path, data_dir):
    from ltcore import approvals
    from ltcore.digest import question_digest
    f = data_dir / "runs" / "m1" / "label.png"
    f.write_bytes(PNG)
    items = [{"item_id": "p1-7", "panel_key": "p7", "type": "upload-and-annotate", "attempts": "single"},
             {"item_id": "p1-8", "panel_key": "p8", "type": "upload-and-annotate", "attempts": "multi"}]
    mod = {"module_id": "m1", "run_id": 101, "pages": [{"page_index": 1, "items": items}]}
    draft = {"item_id": "p1-7", "status": "drafted", "asset_refs": ["label.png"]}
    (tmp_path / "module.json").write_text(json.dumps(mod), encoding="utf-8", newline="\n")

    def answers(**extra):
        doc = {"module_id": "m1", "items": [{**draft, **extra}]}
        (tmp_path / "answers.json").write_text(json.dumps(doc), encoding="utf-8", newline="\n")

    def up(panel, *args, f=f):
        r = cli(run_py, "render", str(REPO / "skills/lt-module-fill/scripts/browser/upload.js"), "--no-stub",
                "--arg", f"panel={panel}", "--file", str(f), "--data-dir", str(data_dir),
                "--out-dir", str(tmp_path / "o"), *args, cwd=tmp_path)
        text = Path(json.loads(r.stdout)["path"]).read_text(encoding="utf-8") if r.returncode == 0 else ""
        return r.returncode, '"single_attempt_approved":true' in text.replace(" ", "").replace("\\", ""), r.stderr

    bound = ("--module", "module.json", "--answers", "answers.json")
    answers()
    (tmp_path / "args.json").write_text('{"single_attempt_approved": true}', encoding="utf-8", newline="\n")
    for given in (("--arg", "single_attempt_approved=true"), ("--arg-json", "single_attempt_approved=true"),
                  ("--args-file", "args.json")):
        rc, _, err = up("p7", *given)
        assert rc == 2 and "approval" in err, given
    assert up("p8", *bound)[:2] == (0, False)
    assert up("p9", *bound)[0] == 1, "a panel outside the capture"
    assert up("p7", *bound)[0] == 1, "no approval on the draft"

    store = data_dir / "runs" / "m1" / "approvals.json"
    say = {"question_digest": question_digest(mod), "recorded_at": "2000-01-01T00:00:00Z"}
    unbound = approvals.append(store, "m1", "p1-7", "Yes, upload it.", **say)
    answers(single_attempt_approval={"approved_by": "user", "approval_id": unbound["approval_id"]})
    assert up("p7", *bound)[0] == 1, "an approval that names no draft"
    rec = approvals.append(store, "m1", "p1-7", "Yes.", draft_digest=approvals.draft_digest(draft), **say)
    ok = {"approved_by": "user", "approval_id": rec["approval_id"]}
    answers(single_attempt_approval=ok)
    assert up("p7", *bound)[:2] == (0, True)
    other = f.with_name("other.png")
    other.write_bytes(PNG)
    rc, _, err = up("p7", *bound, f=other)
    assert rc == 1 and "other.png" in err and "label.png" in err, "an image the approved draft does not name"
    answers(single_attempt_approval=ok, asset_refs=["other.png"])
    assert up("p7", *bound)[0] == 1, "the draft changed after the approval"


def test_module_declares_its_shared_files():
    assert set(ltjs.NEEDS) == {"browser/lt_guard.js", "browser/lt_net.js", "browser/guard.js",
                               "browser/cache_status.js"}
    ltjs._needs_probe()


def test_render_sanitizes_names_and_refuses_non_json_args(tmp_path, run_py):
    odd = tmp_path / "x`-alert(1)-`.js"
    odd.write_text("return 1;\n", encoding="utf-8", newline="\n")
    info = ltjs.render(str(odd), form="function", out_dir=tmp_path / "o")
    text = Path(info["path"]).read_text(encoding="utf-8")
    assert "x`-alert" not in text.split("\n", 2)[1]
    assert ltjs._safe_name("x*-alert(1)-*") == ltjs._safe_name(odd.stem)
    assert "*/" not in Path(info["path"]).name
    body = tmp_path / "y.js"
    body.write_text("return 1;\n", encoding="utf-8", newline="\n")
    with pytest.raises(ltjs.RenderRefused) as e:
        ltjs.render(str(body), args={"v": float("nan")}, out_dir=tmp_path / "o")
    assert e.value.code == 2
    r = cli(run_py, "render", str(body), "--arg-json", "v=NaN", "--out-dir", str(tmp_path / "o"))
    assert r.returncode == 2 and "plain JSON" in r.stderr


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX permissions")
def test_render_refuses_a_shared_or_symlinked_folder(run_py, tmp_path):
    body = tmp_path / "x.js"
    body.write_text("return 1;\n", encoding="utf-8", newline="\n")
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    r = cli(run_py, "render", str(body), "--out-dir", str(shared))
    assert r.returncode == 2 and "unsafe js_tmp_dir" in r.stderr
    assert list(shared.iterdir()) == []
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    r = cli(run_py, "render", str(body), "--out-dir", str(link))
    assert r.returncode == 2 and "symlink" in r.stderr
    assert list(real.iterdir()) == []
    t = tmp_path / "tmp"
    t.mkdir()
    (t / f"lt-suite-js-{os.getuid()}").mkdir(mode=0o755)
    (t / f"lt-suite-js-{os.getuid()}").chmod(0o755)
    r = cli(run_py, "render", str(body), env={"TMPDIR": str(t)})
    assert r.returncode == 2 and "0755" in r.stderr
    cfg = tmp_path / "c.toml"
    cfg.write_text(f'[browser]\njs_tmp_dir = "{shared}"\n', encoding="utf-8", newline="\n")
    r = cli(run_py, "render", str(body), "--config", str(cfg))
    assert r.returncode == 2 and "unsafe js_tmp_dir" in r.stderr


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX permissions")
def test_rendered_files_are_new_private_files(tmp_path):
    body = tmp_path / "x.js"
    body.write_text("return 1;\n", encoding="utf-8", newline="\n")
    out = tmp_path / "o"
    a = ltjs.render(str(body), form="function", out_dir=out)
    b = ltjs.render(str(body), form="function", out_dir=out)
    assert a["path"] != b["path"] and a["sha256"] == b["sha256"]
    for info in (a, b):
        p = Path(info["path"])
        assert (p.stat().st_mode & 0o777) == 0o600
        assert p.name.startswith("x-" + info["sha256"][:8] + "-")
    assert (out.stat().st_mode & 0o777) == 0o700


def test_check_url_checks_second_checkpoint_after_first_is_behind(run_py, tmp_path):
    # Checking only the first checkpoint incorrectly allows this move past flow index 7.
    plan = {"origin": ORIGIN, "route_source": MEASURED, "stop_before_page": None, "checkpoint_pages": [3, 7], "flow_pages": [
        {"page_index": i, "page_no": n} for i, n in ((1, 1), (4, 3), (5, 4), (8, 6))]}
    path = tmp_path / "two-checkpoints.json"
    path.write_text(json.dumps(plan), encoding="utf-8", newline="\n")
    result = cli(run_py, "check-url", "--plan", str(path), "--from", f"{RUN}/page/3", f"{RUN}/page/6")
    assert result.returncode == 1, result.stdout + result.stderr
    assert json.loads(result.stdout)["reason"] == "crosses-checkpoint"
    assert json.loads(result.stdout)["page_index"] == 7
    # Directly landing on the second checkpoint is forbidden too.
    plan["flow_pages"].append({"page_index": 7, "page_no": 5})
    assert ltjs.check_url(f"{RUN}/page/5", plan)[1]["reason"] == "checkpoint"


@pytest.mark.parametrize('name',['check_answer','_check-demo'])
def test_check_render_opt_in_exit_five_and_net(tmp_path,name):
    from ltcore import config
    source=tmp_path/(name+'.js');source.write_text('return {ok:true};', encoding="utf-8", newline="\n")
    with pytest.raises(ltjs.RenderRefused) as exc:
        ltjs.render(str(source),cfg=config.load(),out_dir=tmp_path/'off')
    assert exc.value.code==5
    p=tmp_path/'yes.toml';p.write_text('[fill.check_answer]\nenabled=true\n', encoding="utf-8", newline="\n")
    rendered=ltjs.render(str(source),cfg=config.load(p),out_dir=tmp_path/'on',stub=False)
    assert ltjs.wants_net(source,name)
    assert 'lt_net.js' in Path(rendered['path']).read_text(encoding="utf-8")


def test_check_grants_depend_on_setting():
    plan={'stop_before_page':None,'check_answer_keys':[[4,'K']]}
    assert 'check_answer_keys' not in ltjs.policy_from_plan(plan)
    assert ltjs.policy_from_plan(plan,check_answer_enabled=True)['check_answer_keys']==[[4,'K']]


def test_render_cache_and_chunk_cli_metadata(run_py, tmp_path):
    source = tmp_path / 'probe.js'
    source.write_text('return {ok:true};', encoding='utf-8', newline='\n')
    opts = ('--out-dir', str(tmp_path / 'out'))
    cached = cli(run_py, 'render', str(source), '--cache', *opts)
    assert cached.returncode == 0, cached.stderr
    info = json.loads(cached.stdout)
    assert info['cache'] is True and info['compression'] == 'gzip'
    assert len(info['body_sha256']) == 64 and info['chunks'] == []
    chunked = cli(run_py, 'render', str(source), '--stub', '--chunk-bytes', '20000', *opts)
    assert chunked.returncode == 0, chunked.stderr
    full = json.loads(chunked.stdout)
    assert full['body_sha256'] == info['body_sha256']
    assert full['chunks']
    import hashlib
    for i, chunk in enumerate(full['chunks'], 1):
        raw = Path(chunk['payload_path']).read_bytes()
        assert chunk['i'] == i and chunk['len'] == len(raw) <= 20000
        assert chunk['sha16'] == hashlib.sha256(raw).hexdigest()[:16]
        assert Path(chunk['path']).read_text(encoding='utf-8').startswith('await (')
    for flags in [('--chunk-bytes', '0'), ('--chunk-bytes', '-1'),
                  ('--cache', '--chunk-bytes', '20000'), ('--cache', '--no-compress'),
                  ('--no-stub', '--chunk-bytes', '20000'), ('--cache', '--no-stub')]:
        assert cli(run_py, 'render', str(source), *flags, *opts).returncode == 2
    legacy = cli(run_py, 'render', str(source), '--stub', '--no-compress', *opts)
    assert legacy.returncode == 0, legacy.stderr
    assert json.loads(legacy.stdout)['compression'] == 'none'
    direct = cli(run_py, 'render', str(source), '--no-stub', *opts)
    assert direct.returncode == 0, direct.stderr
    assert json.loads(direct.stdout)['body_sha256'] is None


def test_inline_body_hash_ignores_inputs_and_tracks_render_identity(tmp_path):
    source = tmp_path / 'probe.js'
    source.write_text('return {ok:true};', encoding='utf-8', newline='\n')
    opts = {'out_dir': tmp_path / 'out', 'stub': True}
    a = ltjs.render(str(source), args={'token': 'first'}, **opts)
    b = ltjs.render(str(source), args={'token': 'second'}, plan={'origin': ORIGIN, 'stop_before_page': None}, **opts)
    assert a['body_sha256'] == b['body_sha256']
    assert a['sha256'] != b['sha256']
    for changes in ({'form': 'function'}, {'net': True}):
        assert ltjs.render(str(source), **changes, **opts)['body_sha256'] != a['body_sha256']


@needs_node
def test_generated_content_never_enters_page_cache(tmp_path):
    source = tmp_path / '_fill-demo-p1.js'
    source.write_text('return {ok:true, answer:"private synthetic answer"};', encoding='utf-8', newline='\n')
    info = ltjs.render(str(source), stub=True, net=False, out_dir=tmp_path / 'out')
    assert info['cacheable'] is False
    text = Path(info['path']).read_text(encoding='utf-8')
    assert 'setItem' not in text
    loader = ltjs.render(str(source), cache=True, net=False, out_dir=tmp_path / 'out')
    result = node({'mode': 'run', 'file': loader['path']}, tmp_path)
    assert result['result']['need'] == 'payload'
    assert result['ran'] is False


def test_cache_allowlist_matches_shipped_browser_names():
    paths = list((REPO / 'shared' / 'browser').glob('*.js'))
    paths += list((REPO / 'skills').glob('*/scripts/browser/*.js'))
    assert ltjs.CACHEABLE_BROWSER_NAMES == {p.name for p in paths}


def test_cache_allowlist_rejects_unknown_and_generated_names(tmp_path, monkeypatch):
    skill = make_skill(tmp_path)
    scripts = skill / 'scripts'
    monkeypatch.setattr(ltjs, 'skill_scripts_dir', lambda: scripts)
    browser = scripts / 'browser'
    for filename in ('extra.js', '_fill-demo.js', '_verify-demo.js', '_check-demo.js',
                     '_replace-demo.js', '_calibrate-demo.js'):
        source = browser / filename
        source.write_text('return {ok:true};\n', encoding='utf-8', newline='\n')
        assert not ltjs.cacheable_target(source), filename
    assert ltjs.cacheable_target(browser / 'ping.js')


def test_inline_probe_reuses_fill_runner_for_loader_and_chunk_modes(tmp_path):
    from ltcore import config
    cfg = config.load()
    probe = REPO / 'skills/lt-module-fill/scripts/browser/probe_panels.js'
    runner = probe.with_name('fill_runner.js')
    first = ltjs.render(str(probe), stub=True, cfg=cfg, out_dir=tmp_path)
    hit = ltjs.render(str(probe), cache=True, cfg=cfg, out_dir=tmp_path)
    chunks = ltjs.render(str(probe), chunk_bytes=20000, cfg=cfg, out_dir=tmp_path)
    fill = ltjs.render(str(runner), cache=True, net=True, args={'method': 'fillPage'},
                       cfg=cfg, out_dir=tmp_path)
    assert first['cache'] is False
    assert 'payload' not in first
    assert len({r['body_sha256'] for r in (first, hit, chunks, fill)}) == 1
    assert chunks['chunks']


def test_cached_runner_check_render_respects_disabled_policy(tmp_path):
    from ltcore import config
    runner = REPO / 'skills/lt-module-fill/scripts/browser/fill_runner.js'
    with pytest.raises(ltjs.RenderRefused, match='fill.check_answer.enabled is false'):
        ltjs.render(str(runner), cache=True, args={'method': 'check'},
                    cfg=config.load(), out_dir=tmp_path)


# --------------------------------------------------------------------------- adapter, brief, start-up

def test_adapter_prints_one_host_and_the_reference_stays_small(run_py):
    r = cli(run_py, "adapter", "lt-chrome")
    assert r.returncode == 0, r.stderr
    assert "sourcePath" in r.stdout and 'handleBeforeUnload="dismiss"' in r.stdout
    assert "javascript_tool" not in r.stdout and "browser_evaluate" not in r.stdout
    assert cli(run_py, "adapter", "nobody").returncode == 2
    assert set(ltjs.ADAPTER_FORM) <= set(ltjs.ADAPTER_TEXT)
    for host in ("claude-in-chrome", "playwright-mcp", "manual-paste"):
        assert "--chunk-bytes 20000" in ltjs.ADAPTER_TEXT[host]
    assert (SHARED / "references" / "browser-adapters.md").stat().st_size <= 3500


@pytest.mark.parametrize("host", sorted(set(ltjs.ADAPTER_TEXT) - {"auto"}))
def test_adapter_text_says_how_to_verify_in_a_new_tab_and_keeps_the_working_limits(host):
    # lt-chrome has no tool that opens a tab, and reloading the filling tab can cancel a save.
    text = ltjs.ADAPTER_TEXT[host]
    assert "ask the user to open that page in a new tab" in text and "new_page" not in text
    assert "One run at a time, no parallel requests; never enumerate courses or runs" in text


def test_render_deletes_old_rendered_files_from_its_own_folder_only(tmp_path):
    from ltcore import config
    own, other = tmp_path / "js", tmp_path / "other"
    names = ("fill-p3-0123abcd-4567cdef.js", "notes.js", "fill-p3-0123abcd-4567cdef.js.bak")
    for folder in (own, other):
        folder.mkdir(mode=0o700)
        for name in names:
            (folder / name).write_text("x", encoding="utf-8", newline="\n")
            os.utime(folder / name, (1, 1))
    target = tmp_path / "keep.js"
    target.write_text("x", encoding="utf-8", newline="\n")
    os.utime(target, (1, 1))
    link = own / "link-0123abcd-4567cdef.js"
    try:
        link.symlink_to(target)
    except OSError:
        link = None
    toml = tmp_path / "c.toml"
    toml.write_text(f"[browser]\njs_tmp_dir = {json.dumps(str(own))}\n", encoding="utf-8", newline="\n")
    cfg = config.load(toml)
    fresh = Path(ltjs.render("guard", cfg=cfg)["path"])
    ltjs.render("guard", cfg=cfg)
    ltjs.render("guard", cfg=cfg, out_dir=other)
    assert not (own / names[0]).exists()
    assert fresh.exists() and target.exists()
    assert all((own / name).exists() for name in names[1:])
    assert link is None or link.is_symlink()
    assert all((other / name).exists() for name in names)


@pytest.mark.parametrize("flags", [("--form", "function", "--no-stub"),
                                   ("--form", "expression", "--cache"),
                                   ("--form", "expression", "--chunk-bytes", "20000")])
def test_with_guard_brief_prints_the_guard_first(run_py, tmp_path, flags):
    r = cli(run_py, "render", "cache_status", *flags, "--with-guard", "--brief", "--plan", str(PLAN),
            "--out-dir", str(tmp_path / "js"))
    assert r.returncode == 0, r.stderr
    rows = [x.split(" ") for x in r.stdout.splitlines()]
    scripts = [x for x in rows if x[0] != "chunk"]
    assert [x[0] for x in scripts] == ["guard", "cache_status"]
    assert [x[3] for x in scripts] == ["eval_file", "eval_file-if-guard-ok"]
    for x in scripts:
        assert hashlib.sha256(Path(x[1]).read_bytes()).hexdigest()[:12] == x[2]
    assert ("--chunk-bytes" in flags) == (rows[0][0] == "chunk")


def test_with_guard_bakes_the_plan_into_both_files(run_py, tmp_path):
    r = cli(run_py, "render", "cache_status", "--form", "function", "--no-stub", "--with-guard",
            "--plan", str(PLAN), "--out-dir", str(tmp_path / "js"))
    out = json.loads(r.stdout)
    assert out["guard"] == out["guard_script"]["guard"] == "plan"
    assert out["guard_script"]["name"] == "guard"


def test_with_guard_refusals_write_nothing(run_py, tmp_path):
    for target in ("guard", "no_such_script"):
        r = cli(run_py, "render", target, "--with-guard", "--brief", "--out-dir", str(tmp_path / "js"))
        assert r.returncode == 2 and r.stdout == ""
    assert not (tmp_path / "js").exists()


def test_url_numbers_are_ascii_digits_only():
    pol = ltjs.policy_from_plan(json.loads(PLAN.read_text(encoding="utf-8")), ORIGIN)
    assert ltjs.classify(f"{RUN}/page/2", pol)["allowed"] is True
    assert ltjs.classify(f"{RUN}/page/2".replace("/runs/101/", "/runs/10\u0661/"), pol)["allowed"] is False
    plan = {**json.loads(PLAN.read_text(encoding="utf-8")), "stop_before_page": "\u00b2"}
    code, res = ltjs.check_url(f"{RUN}/page/1", plan, origin=ORIGIN)
    assert (code, res["reason"]) == (2, "bad-plan")


def test_import_loads_no_config_or_gzip(run_py):
    r = run_py("-c", "import sys, ltcore.ltjs; print([m for m in ('ltcore.config', 'ltcore.store', 'gzip', "
                     "'base64') if m in sys.modules])")
    assert r.stdout.strip() == "[]", r.stdout + r.stderr
