# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ltcore.visit: check-url before a move, the guard after it, one receipt per script.

A headless Chromium opens a synthetic run on loopback whose pages carry a Knockout-like root.
"""
from __future__ import annotations

import contextlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from ltcore import chrome, ltjs
from ltcore.visit import Stop, Visit

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PING = next((REPO / "skills").glob("*/scripts/browser/ping.js"))
RUN = "/i/inst0001/student/courses/1/runs/101/run"


def lt_page(n: int) -> str:
    """Flow page n of 7. Like a page that paints on an animation frame, it stays empty while hidden."""
    return f"""<title>Demo {n}</title><script>requestAnimationFrame(() => {{
  document.body.innerHTML = '<div class="pageList"></div>';
  const pages = [1, 2, 3, 4, 5, 6, 7].map(i => i === 5 ? {{committed: false}} : {{allPanels: [], current: i === {n}}});
  const $root = {{lessonFlowPages: pages, commitClicked() {{}}, setCheckpointCommitState() {{}},
    removeCommittedCheckpoints() {{}}, removePagesAfterUncommittedCheckpoints() {{}}}};
  window.ko = {{isObservable: () => false, contextFor: () => ({{$root}})}};
}});</script>"""


@pytest.fixture
def run(site, chromium, make_cfg, tmp_path):
    """A Visit on page 1 of the synthetic run."""
    doc = (HERE / "fixtures" / "plan-demo.json").read_text(encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(doc.replace("https://lt.example.invalid", site.url), encoding="utf-8", newline="\n")
    for n in (1, 2, 4):
        site.pages[f"{RUN}/page/{n}"] = lt_page(n)
    js = tmp_path / "js"
    cfg = make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(chromium), "js_tmp_dir": str(js)})
    with chrome.connect(cfg) as c:
        tab = c.open_tab()
        c.navigate(f"{site.url}{RUN}/page/1")
        v = Visit(c, cfg, plan, tmp_path / "logs")
        v.base, v.js = site.url + RUN, js
        yield v
        with contextlib.suppress(chrome.BrowserError):
            c.close_tab(tab)


def stopped(call, *args, **kw) -> Stop:
    with pytest.raises(Stop) as e:
        call(*args, **kw)
    return e.value


def test_goto_runs_the_guard(run):
    receipt = run.goto(run.base + "/page/2")
    assert receipt["ok"] is True and receipt["guard_trips"] == 0 and receipt["policy"] == "plan"
    assert run.chrome.url() == run.base + "/page/2"
    assert run.chrome.call("() => confirm('x')") is False, "the guard stays in the page"
    assert list(run.js.iterdir()) == []


@pytest.mark.parametrize("tail,code", [
    ("/page/3", "never-navigated"), ("/page/5", "at-or-past-stop"), ("/page/6", "report-page"),
    ("/complete", "complete"), ("/checkpoint/1", "checkpoint"), ("/page/9", "page-not-in-plan")])
def test_a_forbidden_page_is_never_requested(run, site, tail, code):
    assert stopped(run.goto, run.base + tail).code == code
    assert stopped(run.goto, run.base + tail, fresh_tab=True).code == code
    assert RUN + tail not in site.hits


def test_goto_reads_the_real_tab_address(run, site):
    """From a run page that the plan cannot place, no move is allowed."""
    run.chrome.navigate(run.base + "/page/77")
    assert stopped(run.goto, run.base + "/page/2").code == "current-not-in-plan"
    assert f"{RUN}/page/2" not in site.hits


def test_without_a_plan_nothing_moves(run, tmp_path):
    v = Visit(run.chrome, run.cfg, None, tmp_path / "logs")
    assert stopped(v.goto, run.base + "/page/2").code == "no-plan"


def test_an_unreadable_plan_stops(run, tmp_path):
    assert stopped(Visit, run.chrome, run.cfg, tmp_path / "absent.json", tmp_path).code == "bad-plan"


@pytest.mark.parametrize("target,code", [
    ("/login", "not-a-run-page"), (RUN.replace("101", "102") + "/page/2", "wrong-run"),
    (RUN + "/complete", "complete"), (RUN + "/page/4", "moved")])
def test_a_redirect_stops_before_any_script_runs(run, site, target, code):
    site.pages[target] = "<script>window.LtGuardSeen = () => typeof LtGuard;</script>"
    site.redirects[f"{RUN}/page/2"] = target
    stop = stopped(run.goto, run.base + "/page/2")
    assert stop.code == code and site.url in stop.detail
    assert run.chrome.call("() => LtGuardSeen()") == "undefined"


def test_a_page_the_guard_cannot_lock_stops(run, site):
    run.cfg.values["fill"]["save_wait"]["render_wait_ms"] = 200
    site.pages[f"{RUN}/page/2"] = "<p>no root</p>"
    assert stopped(run.goto, run.base + "/page/2").code == "guard-degraded"


def test_fresh_tab_then_back(run):
    first = run.chrome.tab
    before = len(run.chrome.tabs())
    run.goto(run.base + "/page/2", fresh_tab=True)
    fresh = run.chrome.tab
    assert fresh != first and run.chrome.url() == run.base + "/page/2"
    run.goto(run.base + "/page/4")
    assert run.chrome.tab == first and run.chrome.url() == run.base + "/page/4"
    assert len(run.chrome.tabs()) == before
    run.goto(run.base + "/page/2", fresh_tab=True)
    run.close()
    run.close()
    assert run.chrome.tab == first and len(run.chrome.tabs()) == before


def test_run_saves_the_receipt(run, tmp_path):
    got = run.run(str(PING), save_as="ping.json")
    saved = tmp_path / "logs" / "ping.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == got and got["guard_trips"] == 0
    if os.name != "nt":
        assert stat.S_IMODE(saved.stat().st_mode) == 0o600
        assert stat.S_IMODE(saved.parent.stat().st_mode) == 0o700
    assert [p.name for p in saved.parent.iterdir()] == ["ping.json"]
    assert list(run.js.iterdir()) == []
    for bad in ("../x.json", "a/b.json", "", ".."):
        assert stopped(run.run, "guard", save_as=bad).code == "bad-name"


def rendered(run, body: str, **kw) -> str:
    return ltjs._write(run.js, "_fill-demo", ltjs.render_source(body, name="_fill-demo", form="function",
                                                               policy={"mode": "block-all"}, **kw))[0].as_posix()


def test_run_takes_a_rendered_file(run):
    path = rendered(run, "return {ok: true, half: '\\ud800', text: 'caf\u00e9'};")
    got = run.run(path, save_as="x.json")
    assert got["text"] == "caf\u00e9"
    assert json.loads((run.log_dir / "x.json").read_text(encoding="utf-8")) == got
    assert Path(path).is_file(), "the caller's file is not deleted"


def test_run_refuses_any_other_file(run, tmp_path):
    good = Path(rendered(run, "return {ok: true};"))
    outside = tmp_path / "x.js"
    outside.write_text(good.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    raw = run.js / "raw.js"
    raw.write_text("async () => ({ok: true, guard_trips: 0})", encoding="utf-8", newline="\n")
    for path in (outside, raw, tmp_path / "absent.js"):
        assert stopped(run.run, str(path)).code == "refused-script"
    assert stopped(run.run, str(good), args={"a": 1}).code == "refused-script"
    assert stopped(run.run, "no_such_script").code == "refused-script"


@pytest.mark.parametrize("body,code", [
    ("confirm('x'); return {ok: true};", "guard-trip"), ("return 'text';", "no-receipt")])
def test_a_guard_trip_or_a_bare_value_stops_and_is_kept(run, body, code):
    assert stopped(run.run, rendered(run, body), save_as="x.json").code == code
    assert (run.log_dir / "x.json").is_file()


def test_unsaved_work_is_not_a_finished_move(run, site):
    run.chrome.call("() => { addEventListener('beforeunload', e => { e.preventDefault(); e.returnValue = 'x'; }); }")
    with pytest.raises(chrome.BrowserError) as e:
        run.goto(run.base + "/page/2")
    assert e.value.code == "save-pending" and f"{RUN}/page/2" not in site.hits


def test_the_import_is_small():
    """A run must reach the browser in under 150 ms, so slow modules load on first use."""
    code = ("import sys; import ltcore.visit; "
            "print([m for m in ('ltcore.config', 'ltcore.store', 'http.client', 'ssl', 'asyncio', 'gzip') if m in sys.modules])")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO / "shared", timeout=60, encoding="utf-8")
    assert p.stdout.strip() == "[]", p.stdout + p.stderr


@pytest.fixture
def user(run):
    """The user, in the same tab, over a connection of their own."""
    with chrome.connect(run.cfg) as c:
        c.use(run.chrome.tab)
        yield c


OTHER_RUN = RUN.replace("101", "102") + "/page/2"


@pytest.mark.parametrize("fresh", [False, True])
@pytest.mark.parametrize("where", ["/login", "/mail", OTHER_RUN])
def test_a_tab_the_user_moved_is_not_taken_back(run, site, user, where, fresh):
    run.goto(run.base + "/page/2", fresh_tab=fresh)
    user.navigate(site.url + where)
    user.call("() => { document.title = 'half typed'; }")
    stop = stopped(run.goto, run.base + "/page/4")
    assert stop.code == "tab-moved" and where in stop.detail
    assert user.call("() => document.title") == "half typed" and f"{RUN}/page/4" not in site.hits


def test_the_user_may_turn_pages_inside_the_run(run, user):
    run.goto(run.base + "/page/2")
    user.navigate(run.base + "/page/1")
    assert run.goto(run.base + "/page/4")["ok"] is True


@pytest.mark.parametrize("where", [OTHER_RUN, "/mail", RUN + "/page/4"])
def test_no_script_runs_after_the_tab_moved(run, site, user, where):
    """Between the address check and the guard, and between the guard and the next script."""
    site.pages.setdefault(where, lt_page(2))
    real = run.chrome.navigate

    def then_moved(url):
        final = real(url)
        user.navigate(site.url + where)
        return final
    run.chrome.navigate = then_moved
    assert stopped(run.goto, run.base + "/page/2").code == "tab-moved"
    assert user.call("() => typeof LtGuard") == "undefined"
    run.chrome.navigate = real
    user.navigate(run.base + "/page/1")
    run.goto(run.base + "/page/2")
    user.navigate(site.url + where)
    assert stopped(run.run, str(PING)).code == "tab-moved"
    assert user.call("() => typeof LtGuard") == "undefined"


def test_a_receipt_from_another_page_ends_the_stage(run, site, user):
    """The tab moves between the last address check and the script."""
    site.pages[OTHER_RUN] = lt_page(2)
    run.goto(run.base + "/page/2")
    real = run.chrome.call

    def moved_first(*args):
        user.navigate(site.url + OTHER_RUN)
        return real(*args)
    run.chrome.call = moved_first
    stop = stopped(run.run, rendered(run, "return {ok: true, at: location.pathname};"), save_as="x.json")
    assert stop.code == "tab-moved"
    assert json.loads((run.log_dir / "x.json").read_text(encoding="utf-8"))["at"] == OTHER_RUN


@pytest.mark.parametrize("fresh", [False, True])
def test_a_commit_call_blocked_after_the_receipt_stops_the_next_move(run, site, fresh):
    before = len(run.chrome.tabs())
    run.goto(run.base + "/page/2", fresh_tab=fresh)
    run.chrome.call("() => { try { ko.contextFor().$root.commitClicked(); } catch (e) {} }")
    assert stopped(run.goto, run.base + "/page/4").code == "guard-trip"
    assert f"{RUN}/page/4" not in site.hits and len(run.chrome.tabs()) == before


def test_one_run_in_two_sign_ins_is_a_question_for_the_user(run, tmp_path, monkeypatch):
    monkeypatch.setattr(chrome, "METHODS", chrome.METHODS | {"Target.createBrowserContext", "Target.disposeBrowserContext"})
    c = run.chrome
    c._ask("Target.createTarget", {"url": run.base + "/page/2", "background": True})
    Visit(c, run.cfg, None, tmp_path)
    context = c._ask("Target.createBrowserContext")["browserContextId"]
    c._ask("Target.createTarget", {"url": run.base + "/page/2", "browserContextId": context})
    try:
        assert stopped(Visit, c, run.cfg, None, tmp_path).code == "two-sign-ins"
    finally:
        c._ask("Target.disposeBrowserContext", {"browserContextId": context})


def test_a_page_with_its_own_ltguard_is_not_trusted(run, site):
    site.pages[f"{RUN}/page/2"] = lt_page(2) + (
        "<script>globalThis.LtGuard = {version: 2, run: async () => ({ok: true, guard_trips: 0})}</script>")
    assert stopped(run.goto, run.base + "/page/2").code == "guard-missing"


@pytest.mark.parametrize("seen_on", [1, 2])
def test_a_checkpoint_the_plan_does_not_know_stops_the_run(run, site, user, seen_on):
    """Every Lt page lists the whole run, so the first page already shows the new Checkpoint."""
    for n in (1, 2, 4):
        if n >= seen_on:
            site.pages[f"{RUN}/page/{n}"] = lt_page(n).replace("i === 5 ?", "i === 5 || i === 3 ?")
    user.navigate(run.base + "/page/1")
    stop = stopped(run.goto, run.base + "/page/2")
    assert "unplanned-checkpoint" in str(stop)
    assert (f"{RUN}/page/2" in site.hits) == (seen_on == 2)


def test_the_open_page_is_loaded_again_before_the_first_move(run, site, tmp_path):
    """Its old document lists no new Checkpoint and holds what the guard blocked before this command."""
    run.goto(run.base + "/page/1")
    run.chrome.call("() => { try { ko.contextFor().$root.commitClicked(); } catch (e) {} }")
    later = Visit(run.chrome, run.cfg, tmp_path / "plan.json", tmp_path / "logs")
    assert later.goto(run.base + "/page/2")["guard_trips"] == 0
    site.pages[f"{RUN}/page/2"] = lt_page(2).replace("i === 5 ?", "i === 5 || i === 3 ?")
    last = Visit(run.chrome, run.cfg, tmp_path / "plan.json", tmp_path / "logs")
    assert "unplanned-checkpoint" in str(stopped(last.goto, run.base + "/page/4"))
    assert f"{RUN}/page/4" not in site.hits


def test_a_tab_the_user_took_before_the_first_move_stays(run, site):
    site.pages["/mail"] = "<title>mail</title>"
    run.chrome.navigate(site.url + "/mail")
    assert stopped(run.goto, run.base + "/page/2").code == "tab-moved"
    assert run.chrome.url() == site.url + "/mail" and f"{RUN}/page/2" not in site.hits
