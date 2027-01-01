# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""fill.py against a fake tab: which scripts run on which page in which order, what is held, where
a run stops and what the next run skips. The fake answers with the receipt shapes of fill_lib.js."""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from fillkit import ORIGIN, SCRIPTS, answers, drafted, item, module, text_pages

RUN = f"{ORIGIN}/i/inst0001/student/courses/1/runs/101/run"
SIG = "c2-3-0a0a0a0a"


class Stop(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class BrowserError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Tab:
    """One Lt run: what the server holds, and how the next fills of an item end."""

    def __init__(self):
        self.server, self.calls, self.doc = {}, [], 0
        self.results = {}       # item -> results of its next fills, first one first
        self.lost = Counter()   # item -> how many of its writes never reach the server
        self.signal = {}        # page -> save_signal
        self.fatal = {}         # page -> fatal
        self.error = {}         # page -> exception the next fill there raises
        self.refused = None     # exception connect() raises
        self.tabs_open = [{"id": "t1", "url": RUN + "/page/1", "title": "x"}]
        self.connects = 0

    # chrome.py
    def connect(self, cfg, timeout=90):
        self.connects += 1
        if self.refused:
            raise self.refused
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def tabs(self):
        return self.tabs_open

    def use(self, tab_id):
        self.calls.append(("use", tab_id))

    # visit.py
    def goto(self, url, fresh_tab=False):
        self.calls.append(("goto", int(url.rsplit("/", 1)[1]), fresh_tab))
        self.doc += 1
        return {"ok": True, "guard_trips": 0}

    def close(self):
        self.calls.append(("close",))

    def run(self, target, args=None, save_as=None, timeout=180, **render):
        with open(target, encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"return await LtFillLib\.(fillPages|fillPage|verify)\(", text)
        cfg, end = json.JSONDecoder().raw_decode(text, m.end())
        jobs, _ = json.JSONDecoder().raw_decode(text, end + 2)
        head = {"ok": True, "module": cfg["module_id"], "run": cfg["run_id"], "client_sig": SIG,
                "doc_id": f"doc{self.doc:08}", "source_payload_sha16": cfg["source_payload_sha16"]}
        doc = (self.verify if m.group(1) == "verify" else self.fill)(cfg, jobs, head)
        (self.logs / save_as).write_text(json.dumps(doc), encoding="utf-8", newline="\n")
        return doc

    def fill(self, cfg, jobs, head):
        batch = cfg.get("batch_pages")
        pages = batch or [cfg["page"]]
        self.calls.append(("fill", pages, cfg.get("ticket") is not None))
        if pages[0] in self.error:
            raise self.error.pop(pages[0])
        head.update({"batch": batch} if batch else {"page": cfg["page"]}, guard_trips=0)
        if cfg.get("ticket"):
            head["ticket"] = cfg["ticket"]
        if pages[0] in self.fatal:
            return dict(head, ok=False, fatal=self.fatal[pages[0]], writes=0)
        rows = []
        for page, job in ([(p["page"], j) for p in jobs for j in p["jobs"]] if batch else [(None, j) for j in jobs]):
            iid, planned = job["item"], self.results.get(job["item"])
            held = self.server.get(iid)
            result = (planned.pop(0) if planned else "already-new" if held == job["h"]
                      else "occupied-skipped" if held else "written")
            if result == "written":
                if self.lost[iid]:
                    self.lost[iid] -= 1
                else:
                    self.server[iid] = job["h"]
            rows.append({"item": iid, "result": result, **({"page": page} if batch else {}),
                         **({"h": job["h"]} if result == "written" else {})})
        calibrated = bool(cfg["save_wait"]["calibration"])
        signal = self.signal.get(pages[0]) or ("model" if calibrated else "fallback")
        n = len(rows)
        return dict(head, items=rows, writes=n, save_signal=signal, calibrated=calibrated, keys_total=n,
                    keys_saved=n, keys_pending=0, ack_source="model", ack_method="PUT",
                    ack_path_template="/x/:id", ack_endpoints=["PUT /x/:id"],
                    next="verify first" if signal in ("unconfirmed", "error") else None)

    def verify(self, cfg, pages, head):
        self.calls.append(("verify", sorted(map(int, pages))))
        rows = [[j["item"], "ok" if self.server.get(j["item"]) == j["h"] else "BAD", 3,
                 self.server.get(j["item"], 5381)] for js in pages.values() for j in js]
        # Later than any payload's generated_at, as in a real run.
        at = f"2999-01-01T00:{self.doc // 60:02}:{self.doc % 60:02}Z"
        return dict(head, fresh_load=True, observed_at=at, items=rows)

    def did(self, name):
        return [c[1:] for c in self.calls if c[0] == name]


@pytest.fixture
def rig(kit, monkeypatch, capsys):
    """setup(pages) writes a module with every item drafted; run(*flags) is fill.py in process."""
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.chdir(kit.tmp)
    for name, value in kit.env.items():
        if name.startswith("LT_SUITE_"):
            monkeypatch.setenv(name, value)
    import fill
    tab = Tab()
    tab.logs = kit.run_dir() / "logs"
    monkeypatch.setattr(fill, "chrome", SimpleNamespace(connect=tab.connect, BrowserError=BrowserError))

    def visit(c, cfg, plan, logs):
        tab.plan = json.loads(Path(plan).read_text(encoding="utf-8"))
        return tab
    monkeypatch.setattr(fill, "visit", SimpleNamespace(Visit=visit, Stop=Stop))

    def setup(pages):
        kit.write("module.json", module(pages))
        kit.write("answers.json", answers([drafted(i["item_id"]) for _, its in pages for i in its]))

    def run(*extra, mode="manual"):
        flags = ["--approval-mode", mode] if mode else []
        code = fill.main(["--module", "module.json", "--answers", "answers.json", *flags, *map(str, extra)])
        got = capsys.readouterr()
        return code, got.out + got.err
    return SimpleNamespace(tab=tab, setup=setup, run=run, kit=kit, payload=lambda folder="fill-js":
                           kit.run_dir() / folder / "fill-payload.json")


def receipts(rig):
    return rig.kit.read(rig.kit.run_dir() / "receipts.json")["receipts"]


def test_one_command_fills_verifies_and_records_eight_pages(rig):
    rig.setup(text_pages(8))
    code, out = rig.run()
    assert code == 0, out
    # The save ticket runs alone, the 2-page trial next, then one batch of up to five.
    assert rig.tab.did("fill") == [([1], True), ([2, 3], True), ([4, 5, 6, 7, 8], False)]
    assert rig.tab.did("verify") == [([1],), ([2, 3],), ([4, 5, 6, 7, 8],)]
    assert rig.tab.did("goto") == [(1, False), (1, False), (2, False), (2, False), (4, False), (4, False)]
    assert len(receipts(rig)) == 8 and all(r["expected_hash"] == r["observed_hash"] for r in receipts(rig))
    assert "8 of 8" in out and len(out.encode()) <= 1500
    assert "Draft p" not in out


def test_the_same_command_again_opens_no_browser(rig):
    rig.setup(text_pages(3))
    assert rig.run()[0] == 0
    before = rig.payload().read_bytes()
    code, out = rig.run()
    assert (code, rig.tab.connects) == (0, 1) and "3 of 3" in out
    assert rig.payload().read_bytes() == before


def test_private_files_and_no_rendered_script_left(rig, tmp_path):
    js = tmp_path / "js"
    rig.kit.config(f"[browser]\njs_tmp_dir = '{js}'\n")
    rig.setup(text_pages(2))
    assert rig.run()[0] == 0
    assert list(js.iterdir()) == []
    if sys.platform != "win32":
        run = rig.kit.run_dir()
        assert [p for p in [run, *run.rglob("*")] if p.stat().st_mode & 0o077] == []


@pytest.mark.parametrize("signal", ["unconfirmed", "error"])
def test_an_unconfirmed_save_is_verified_in_a_new_tab_before_any_other_page(rig, signal):
    rig.setup(text_pages(2))
    rig.tab.signal[1] = signal
    code, out = rig.run()
    assert code == 0, out
    assert rig.tab.did("goto")[:3] == [(1, False), (1, True), (2, False)]


def test_a_dismissed_leave_prompt_moves_the_verify_to_a_new_tab(rig):
    rig.setup(text_pages(1))
    goto, seen = rig.tab.goto, []

    def second_load_is_dismissed(url, fresh_tab=False):
        seen.append(fresh_tab)
        if len(seen) == 2:
            raise BrowserError("save-pending", "the page asked to stay")
        return goto(url, fresh_tab)
    rig.tab.goto = second_load_is_dismissed
    assert rig.run()[0] == 0
    assert seen == [False, False, True]


def test_a_tab_that_keeps_unsaved_work_goes_to_the_user(rig):
    rig.setup(text_pages(2))
    rig.tab.signal[1], rig.tab.lost["p1-10"] = "error", 1
    goto = rig.tab.goto

    def first_tab_stays(url, fresh_tab=False):
        if rig.tab.doc == 2:
            raise BrowserError("save-pending", "the page has unsaved work")
        return goto(url, fresh_tab)
    rig.tab.goto = first_tab_stays
    code, out = rig.run()
    assert code == 2 and "unsaved work" in out and "reload" in out and "p1-10 page 1: unconfirmed" in out
    assert rig.tab.calls[-1] == ("close",)


def test_a_failed_verify_gets_one_retry(rig):
    rig.setup(text_pages(3))
    rig.tab.lost["p2-20"] = 1
    code, out = rig.run()
    assert code == 0, out
    assert sum(2 in pages for pages, _ in rig.tab.did("fill")) == 2


def test_a_second_failed_verify_is_reported_and_the_run_goes_on(rig):
    rig.setup(text_pages(3))
    rig.tab.lost["p1-10"] = 9
    code, out = rig.run()
    assert code == 1
    assert sum(1 in pages for pages, _ in rig.tab.did("fill")) == 2
    assert "2 of 3" in out and "p1-10 page 1: unconfirmed" in out


def test_an_occupied_target_is_listed_and_left(rig):
    rig.setup(text_pages(2))
    rig.tab.server["p1-10"] = 42
    code, out = rig.run()
    assert code == 2 and rig.tab.server["p1-10"] == 42
    assert "p1-10 page 1: occupied-skipped" in out and "1 of 2" in out


def test_an_unknown_result_stops_after_the_call_is_recorded(rig):
    rig.setup(text_pages(3, 2))
    rig.tab.results["p1-10"] = ["no-panel"]
    code, out = rig.run()
    assert code == 1 and "no-panel" in out and "failure-modes.md" in out
    assert rig.tab.did("fill") == [([1], True)] and rig.tab.did("verify") == [([1],)]
    assert [r["item_id"] for r in receipts(rig)] == ["p1-11"]


@pytest.mark.parametrize("error,word,rerun", [(Stop("guard-trip", "1 trip"), "guard-trip", False),
                                              (BrowserError("closed", "Chrome closed"), "Chrome closed", True)])
def test_a_stop_in_the_browser_ends_the_run_and_the_same_command_resumes(rig, error, word, rerun):
    rig.setup(text_pages(3))
    rig.tab.error[2] = error
    code, out = rig.run()
    assert code == 1 and word in out and "1 of 3" in out and "p2-20 page 2: unconfirmed" in out
    # A guard trip, a login page or a refused address goes to the user, never straight to a second try.
    assert ("run the same command" in out, "report this stop to the user" in out) == (rerun, not rerun)
    rig.tab.calls.clear()
    code, out = rig.run()
    assert code == 0, out
    assert all(1 not in pages for pages, _ in rig.tab.did("fill")) and "3 of 3" in out


def test_a_fatal_stops_without_a_second_page(rig):
    rig.setup(text_pages(2))
    rig.tab.fatal[1] = "wrong-page"
    code, out = rig.run()
    assert code == 1 and "wrong-page" in out and "0 of 2" in out
    assert rig.tab.did("fill") == [([1], True)] and rig.tab.did("verify") == []


def test_a_stale_calibration_is_recorded_so_the_next_run_gets_past_it(rig):
    rig.setup(text_pages(3))
    rig.tab.fatal[2] = "calibration-stale"
    fill = rig.tab.fill

    def stale(cfg, jobs, head):
        doc = fill(cfg, jobs, head)
        return doc if doc["ok"] else dict(doc, calibration_stale=True, stale_reason="client")
    rig.tab.fill = stale
    code, out = rig.run()
    assert code == 1 and "calibration-stale" in out
    assert "save" not in rig.kit.read(rig.kit.calibration_path)[ORIGIN]
    rig.tab.fatal.clear()
    assert rig.run()[0] == 0


def test_a_verify_that_is_no_fresh_load_stops(rig):
    rig.setup(text_pages(2))
    verify = rig.tab.verify
    rig.tab.verify = lambda *a: dict(verify(*a), fresh_load=False)
    code, out = rig.run()
    assert code == 1 and "fresh_load" in out and len(rig.tab.did("fill")) == 1


def test_pages_that_need_manual_mode_run_only_when_named(rig):
    pages = text_pages(4)
    pages[1][1].append(item("p2-99", "99", "multiple-choice", "mc", attempts="single"))
    rig.kit.write("module.json", module(pages))
    rig.kit.write("answers.json", answers([drafted(f"p{p}-{p}0") for p in range(1, 5)]))
    code, out = rig.run()
    assert code == 2 and "--manual-pages 2" in out
    assert all(2 not in done for done, _ in rig.tab.did("fill"))
    code, out = rig.run("--manual-pages", "2")
    assert code == 0, out
    assert rig.tab.did("fill")[-1][0] == [2]


def test_pages_and_exclude_narrow_the_run_and_an_unknown_item_is_refused(rig):
    rig.setup(text_pages(4))
    code, out = rig.run("--pages", "2-3", "--exclude", "p3-30")
    assert code == 0, out
    assert sorted(rig.tab.server) == ["p2-20"]
    assert rig.run("--exclude", "p3-31")[0] == 3


def test_changed_answers_get_their_own_payload_folder(rig):
    rig.setup(text_pages(1))
    assert rig.run()[0] == 0
    first = rig.payload().read_bytes()
    ans = rig.kit.read("answers.json")
    ans["items"][0]["segments"][0]["text"] = "Another draft"
    rig.kit.write("answers.json", ans)
    code, out = rig.run()
    assert code == 2 and "occupied-skipped" in out
    assert rig.payload().read_bytes() == first and rig.payload("fill-js-2").is_file()


def test_placements_and_uploads_are_left_to_their_own_steps(rig):
    pages = text_pages(1)
    pages[0][1].append(item("p1-77", "77", "image-labeling", "lab", options=[{"option_id": "o1", "text": "A"}]))
    pages[0][1].append(item("p1-78", "78", "upload-and-annotate", "up"))
    rig.kit.write("module.json", module(pages))
    label = drafted("p1-77", label_placements=[{"label": "A", "target": "anchor 0 at 1% across, 2% down"}])
    rig.kit.write("answers.json", answers([drafted("p1-10"), label, drafted("p1-78")]))
    code, out = rig.run()
    assert code == 0, out
    assert list(rig.tab.server) == ["p1-10"]
    assert "p1-77" in out and "placement.md" in out and "p1-78" in out and "micrographs.md" in out


@pytest.mark.parametrize("code,want", [("no-browser", 4), ("not-allowed", 2), ("timeout", 2)])
def test_an_unreachable_chrome_and_a_refused_prompt_differ(rig, code, want):
    rig.setup(text_pages(1))
    rig.tab.refused = BrowserError(code, "one line")
    got, out = rig.run()
    assert got == want and "one line" in out and "nothing to fill" not in out
    assert ("tool-route.md" in out) == (want == 4)


def test_no_open_tab_of_the_run_asks_the_user(rig):
    rig.setup(text_pages(1))
    rig.tab.tabs_open = [{"id": "t9", "url": RUN.replace("/101/", "/1012/") + "/page/1", "title": "other"}]
    code, out = rig.run()
    assert code == 2 and "open" in out and rig.tab.calls == []


def test_refused_input_never_reaches_the_browser(rig):
    rig.setup(text_pages(1))
    ans = rig.kit.read("answers.json")
    ans["run_id"] = 102
    rig.kit.write("answers.json", ans)
    code, out = rig.run()
    assert code == 3 and "REFUSED" in out and rig.tab.connects == 0


def test_a_long_list_stays_within_the_output_budget(rig):
    rig.setup(text_pages(6, 10))
    rig.tab.server.update({f"p{p}-{p * 10 + k}": 42 for p in range(1, 7) for k in range(10)})
    code, out = rig.run()
    assert code == 2 and len(out.encode()) <= 1500 and "more" in out
    log = max((rig.kit.run_dir() / "logs").glob("fill-*.txt"))
    assert log.read_text(encoding="utf-8").count("occupied-skipped") == 60


def test_the_report_accepts_what_the_command_recorded(rig):
    rig.setup(text_pages(3))
    assert rig.run()[0] == 0
    notes = rig.kit.run_dir() / "fill-notes.json"
    rig.kit.write(notes, dict(rig.kit.read(notes), approval_mode="manual"))
    r = rig.kit.run("make_fill_report.py", "--module", "module.json", "--answers", "answers.json")
    assert "REFUSED" not in r.stdout + r.stderr, r.stdout + r.stderr
    assert sum(i["verified"] for i in rig.kit.read(rig.kit.run_dir() / "fill-report.json")["items"]) == 3
    sha = hashlib.sha256(rig.payload().read_bytes()).hexdigest()
    assert {row["source_payload"]["sha256"] for row in receipts(rig)} == {sha}


def edit_draft(rig, item_id, text="Another draft"):
    ans = rig.kit.read("answers.json")
    next(a for a in ans["items"] if a["item_id"] == item_id)["segments"][0]["text"] = text
    rig.kit.write("answers.json", ans)


def test_an_edited_plan_file_never_steers_the_tab(rig):
    """plan.json on disk carries the checkpoint and stop rules of every navigation check."""
    rig.setup(text_pages(3))
    rig.tab.error[2] = Stop("crosses-checkpoint")
    assert rig.run()[0] == 1
    path = rig.payload().with_name("plan.json")
    good = rig.kit.read(path)
    rig.kit.write(path, dict(good, stop_before_page=None, checkpoint_pages=[], pages=[]))
    assert rig.run()[0] == 0
    assert rig.tab.plan == good == rig.kit.read(rig.payload())["plan"]


def test_an_open_dialog_goes_to_the_user(rig):
    rig.setup(text_pages(1))

    def use(tab_id):
        raise BrowserError("dialog", "the tab does not answer; close any dialog that is open in it")
    rig.tab.use = use
    code, out = rig.run()
    assert code == 2 and "0 of 1" in out and "log: " in out
    assert "Ask the user to close the dialog, then run the same command" in out


def test_a_refused_item_names_the_command_that_gets_past_it(rig):
    rig.setup(text_pages(4))
    rig.tab.results["p3-30"] = ["read-only-refused"] * 9
    code, out = rig.run("--exclude", "p4-40")
    assert code == 1 and "read-only-refused" in out and "failure-modes.md" in out
    assert "--exclude p3-30 p4-40" in out and "tell the user" in out
    code, out = rig.run("--exclude", "p3-30", "p4-40")
    assert code == 0 and "2 of 2" in out


def test_a_guard_trip_and_an_unlocked_single_attempt_get_no_way_around(rig):
    rig.setup(text_pages(2))
    rig.tab.fatal[1] = "single-attempt-not-locked"
    assert "--exclude" not in rig.run()[1]
    rig.tab.fatal.clear()
    rig.tab.error[1] = Stop("guard-trip", "1 trip")
    assert "--exclude" not in rig.run()[1]


@pytest.mark.parametrize("name", ["other-origin", "complete", "checkpoint", "crosses-checkpoint", "at-or-past-stop",
                                  "crosses-stop", "never-navigated", "bad-from-url", "current-not-in-plan",
                                  "bad-plan", "moved", "no-receipt", "refused-script", "guard-failed", "tab-moved",
                                  "two-sign-ins", "other-profile", "unplanned-checkpoint", "guard-missing"])
def test_every_stop_name_of_the_visit_is_explained(name):
    text = (SCRIPTS.parent / "references" / "failure-modes.md").read_text(encoding="utf-8")
    assert f"`{name}`" in text


@pytest.mark.parametrize("error, exit_code", [
    (Stop("tab-moved", "ask the user to open the run"), 2), (Stop("two-sign-ins", "ask the user to close one"), 2),
    (BrowserError("other-profile", "ask the user for a normal window"), 2), (Stop("unplanned-checkpoint", "capture again"), 1)])
def test_a_stop_that_only_the_user_can_end_exits_2(rig, error, exit_code):
    rig.setup(text_pages(2))
    rig.tab.error[1] = error
    code, out = rig.run()
    assert code == exit_code and "STOPPED: " in out and "--exclude" not in out


def test_undone_placements_and_uploads_come_before_the_report(rig):
    pages = text_pages(1)
    pages[0][1].append(item("p1-77", "77", "image-labeling", "lab", options=[{"option_id": "o1", "text": "A"}]))
    pages[0][1].extend(item(f"p1-{n}", str(n), "upload-and-annotate", "up") for n in range(100, 140))
    rig.kit.write("module.json", module(pages))
    label = drafted("p1-77", label_placements=[{"label": "A", "target": "anchor 0 at 1% across, 2% down"}])
    rig.kit.write("answers.json", answers([drafted("p1-10"), label, *(drafted(f"p1-{n}") for n in range(100, 140))]))
    code, out = rig.run()
    assert code == 0 and len(out.encode()) <= 1500, out
    assert "next: 1 placement(s): references/placement.md" in out
    assert "next: 40 upload(s): references/micrographs.md" in out
    assert "report step" not in out


def test_an_empty_plan_says_so(rig):
    rig.setup(text_pages(1))
    code, out = rig.run("--pages", "9")
    assert code == 2 and "next: nothing to fill: tell the user" in out


def test_the_output_names_the_payload_in_use(rig):
    rig.setup(text_pages(1))
    assert f"payload: {rig.payload()}" in rig.run()[1]
    edit_draft(rig, "p1-10")
    assert f"payload: {rig.payload('fill-js-2')}" in rig.run()[1]


def test_a_trial_over_pages_already_filled_decides_nothing(rig):
    rig.setup(text_pages(8))
    fill = rig.tab.fill

    def killed(cfg, jobs, head):
        doc = fill(cfg, jobs, head)
        if cfg.get("batch_pages") == [2, 3]:
            raise KeyboardInterrupt
        return doc
    rig.tab.fill = killed
    with pytest.raises(KeyboardInterrupt):
        rig.run()
    rig.tab.fill = fill
    rig.tab.calls.clear()
    assert rig.run()[0] == 0
    assert [pages for pages, _ in rig.tab.did("fill")] == [[2, 3], [4, 5], [6, 7, 8]]
    assert rig.kit.read(rig.kit.calibration_path)[ORIGIN]["cross_page"]["ok"] is True


def choice_pages(rig, n):
    """n pages with one checkable choice item each, and Check Answer switched on."""
    rig.kit.config("[fill.check_answer]\nenabled = true\n")
    pages = [(p, [item(f"p{p}-{p}0", f"{p}0", "multiple-choice", "select", assessment_type="instantFeedback",
                       options=[{"option_id": "o1", "text": "A"}, {"option_id": "o2", "text": "B"}],
                       constraints={"note": "single-select"})]) for p in range(1, n + 1)]
    rig.kit.write("module.json", module(pages))
    rig.kit.write("answers.json", answers([drafted(f"p{p}-{p}0", proposed_selection=["o1"]) for p in range(1, n + 1)]))


def check(rig, folder="fill-js", *extra):
    return rig.kit.emit("check", "--module", "module.json", "--answers", "answers.json", "--no-render",
                        "--payload", str(rig.payload(folder)), *extra)


def test_a_changed_payload_opens_no_confirmed_page(rig):
    choice_pages(rig, 4)
    assert rig.run()[0] == 0
    rig.tab.calls.clear()
    code, out = rig.run("--exclude", "p4-40")
    assert code == 0 and "3 of 3" in out and rig.payload("fill-js-2").is_file()
    assert rig.tab.did("goto") == []
    r = check(rig, "fill-js-2")
    assert r.returncode == 0 and "3 items on pages 1, 2, 3" in r.stdout, r.stdout + r.stderr


def test_a_page_opens_again_when_a_draft_on_it_changed(rig):
    rig.setup(text_pages(2, 2))
    assert rig.run()[0] == 0
    edit_draft(rig, "p2-21")
    rig.tab.calls.clear()
    code, out = rig.run()
    assert code == 2 and "p2-21 page 2: occupied-skipped" in out
    assert [pages for pages, _ in rig.tab.did("fill")] == [[2]]


def test_check_answer_keeps_an_item_that_a_rerun_found_already_written(rig):
    choice_pages(rig, 2)
    assert rig.run()[0] == 0
    (rig.kit.run_dir() / "receipts.json").unlink()   # every page opens again and reads already-new
    assert rig.run()[0] == 0
    r = check(rig)
    assert "2 items on pages 1, 2" in r.stdout, r.stdout + r.stderr
    fills = sorted((rig.kit.run_dir() / "logs").glob("fill-*.json"))
    assert "2 items on pages 1, 2" in check(rig, "fill-js", "--fill", *map(str, fills)).stdout


def test_an_answer_this_run_never_wrote_stays_unowned(rig):
    choice_pages(rig, 2)
    assert rig.run()[0] == 0
    path = rig.kit.run_dir() / "fill-results.json"
    doc = rig.kit.read(path)
    first = next(r for r in doc["items"] if r["item_id"] == "p1-10")
    first["h"] = "0"   # an earlier write of another answer
    doc["items"].append(dict(first, result="already-new", receipt_sha256="0" * 64, h="1"))
    rig.kit.write(path, doc)
    r = check(rig)
    assert "1 items on pages 2" in r.stdout and "p1-10: draft-not-written" in r.stdout


def test_a_stop_between_write_and_verify_keeps_the_write(rig):
    choice_pages(rig, 3)
    goto = rig.tab.goto

    def killed(url, fresh_tab=False):
        if rig.tab.doc == 1:
            raise KeyboardInterrupt
        return goto(url, fresh_tab)
    rig.tab.goto = killed
    with pytest.raises(KeyboardInterrupt):
        rig.run()
    rig.tab.goto = goto
    assert rig.run()[0] == 0
    r = check(rig)
    assert "3 items on pages 1, 2, 3" in r.stdout, r.stdout + r.stderr


def test_repin_compares_only_the_jobs_a_fill_confirmed(rig):
    """A held page is in the payload but was never written, so its draft may change."""
    rig.setup(text_pages(3))
    rig.tab.error[3] = BrowserError("closed", "Chrome closed")
    fill = rig.tab.fill
    rig.tab.fill = lambda cfg, jobs, head: fill(dict(cfg), jobs, head)
    assert rig.run("--pages", "1-2")[0] == 0
    edit_draft(rig, "p3-30")
    r = rig.kit.emit("repin", "--module", "module.json", "--answers", "answers.json")
    assert r.returncode == 0 and "2 job(s)" in r.stdout, r.stdout + r.stderr
    edit_draft(rig, "p2-20")
    r = rig.kit.emit("repin", "--module", "module.json", "--answers", "answers.json")
    assert r.returncode == 3 and "p2-20" in r.stderr and "p3-30" not in r.stderr


def test_the_report_holds_after_a_repin_with_a_page_that_was_not_filled(rig):
    rig.setup(text_pages(3))
    assert rig.run("--pages", "1-2")[0] == 0
    edit_draft(rig, "p3-30")
    r = rig.kit.emit("repin", "--module", "module.json", "--answers", "answers.json")
    assert r.returncode == 0 and "2 job(s)" in r.stdout, r.stdout + r.stderr
    r = rig.kit.run("make_fill_report.py", "--module", "module.json", "--answers", "answers.json", "--check-notes")
    assert "does not hold" not in r.stdout + r.stderr, r.stdout + r.stderr


@pytest.mark.parametrize("argv, code", [(["--bogus"], 3), (["plan", "--bogus"], 3), (["--help"], 0)])
def test_a_wrong_option_is_refused_input(rig, argv, code):
    """argparse ends with 2, which here means that the user must act."""
    assert rig.kit.run("fill.py", *argv).returncode == code


def test_a_second_command_on_the_same_run_is_turned_away(rig):
    rig.setup(text_pages(2))
    fill, second = rig.tab.fill, []

    def meanwhile(cfg, jobs, head):
        if not second:
            second.append(rig.kit.run("fill.py", "--module", "module.json", "--answers", "answers.json",
                                      "--approval-mode", "manual"))
        return fill(cfg, jobs, head)
    rig.tab.fill = meanwhile
    assert rig.run()[0] == 0
    assert second[0].returncode == 2, second[0].stdout + second[0].stderr
    assert "another fill.py" in second[0].stdout


def test_a_tab_on_the_completion_or_a_checkpoint_page_is_not_used(rig):
    """Chrome lists tabs in any order; the one on a content page is the one to work in."""
    import fill
    base = "https://lt.example.invalid/i/inst0001/student/courses/1/runs/101/run"
    tabs = [{"id": str(i), "url": base + tail} for i, tail in enumerate(("/complete", "/checkpoint/1", "/page/2?x=1#a"))]
    run = SimpleNamespace(mod={"source_url": base + "/page/1"})
    assert fill.Run.tab(run, SimpleNamespace(tabs=lambda: tabs)) == "2"
    assert fill.Run.tab(run, SimpleNamespace(tabs=lambda: tabs[:2])) is None


def test_scripts_left_by_a_killed_command_are_deleted(rig, tmp_path):
    js, mine = tmp_path / "js", tmp_path / "notes.js"
    rig.kit.config(f"[browser]\njs_tmp_dir = '{js}'\n")
    rig.setup(text_pages(2))
    mine.write_text("keep", encoding="utf-8", newline="\n")
    unlink = type(mine).unlink
    rig.tab.error[1] = KeyboardInterrupt()
    with pytest.MonkeyPatch.context() as mp, pytest.raises(KeyboardInterrupt):   # SIGKILL: nothing is cleaned up
        mp.setattr(type(mine), "unlink", lambda self, missing_ok=False:
                   None if self.parent == js else unlink(self, missing_ok=missing_ok))
        rig.run()
    assert any("Draft p" in p.read_text(encoding="utf-8") for p in js.iterdir())
    manifest = rig.payload().with_name("scripts.json")
    doc = rig.kit.read(manifest)
    doc["calls"].append(dict(doc["calls"][0], rendered=str(mine)))
    rig.kit.write(manifest, doc)
    assert rig.run()[0] == 0
    assert list(js.iterdir()) == [] and mine.is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without a signal")
def test_sigterm_deletes_the_rendered_scripts(rig, tmp_path):
    js = tmp_path / "js"
    rig.kit.config(f"[browser]\njs_tmp_dir = '{js}'\n")
    rig.setup(text_pages(2))
    code = ("import os, signal, sys, types; sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "import fill, test_fill_cli as t\n"
            "tab = t.Tab()\n"
            "def goto(*a, **k):\n"
            "    assert os.listdir(sys.argv[3])\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "tab.goto = goto\n"
            "fill.chrome = types.SimpleNamespace(connect=tab.connect, BrowserError=t.BrowserError)\n"
            "fill.visit = types.SimpleNamespace(Visit=lambda *a: tab, Stop=t.Stop)\n"
            "fill.main(['--module', 'module.json', '--answers', 'answers.json', '--approval-mode', 'manual'])\n")
    r = subprocess.run([sys.executable, "-c", code, str(SCRIPTS), str(Path(__file__).parent), str(js)], cwd=rig.kit.tmp,
                       env=rig.kit.env, capture_output=True, text=True, timeout=120, encoding="utf-8")
    assert r.returncode == 143, r.stdout + r.stderr
    assert list(js.iterdir()) == []


def test_an_item_missing_from_the_receipt_is_never_excluded(rig):
    """Its write is unknown, so leaving it out of the next run would hide it."""
    rig.setup(text_pages(1, 2))
    fill = rig.tab.fill

    def short(cfg, jobs, head):
        doc = fill(cfg, jobs, head)
        return dict(doc, items=doc["items"][:1])
    rig.tab.fill = short
    code, out = rig.run()
    assert code == 1 and "p1-11 page 1: unconfirmed (missing from the receipt)" in out
    assert "--exclude" not in out and "failure-modes.md" in out


def test_a_fatal_after_a_write_is_never_called_nothing_written(rig):
    """lt_guard.js turns a finished receipt into guard-degraded when the page changes after the save."""
    rig.setup(text_pages(2))
    fill = rig.tab.fill
    rig.tab.fill = lambda cfg, jobs, head: dict(fill(cfg, jobs, head), ok=False, fatal="guard-degraded")
    code, out = rig.run()
    assert code == 1 and "STOPPED: guard-degraded: page 1" in out and rig.tab.server
    assert "nothing written" not in out and "p1-10 page 1: unconfirmed" in out
    assert rig.tab.did("fill") == [([1], True)]
    rig.tab.fill = fill
    assert rig.run()[0] == 0


def test_a_script_that_threw_may_have_written(rig):
    rig.setup(text_pages(1))
    rig.tab.fill = lambda cfg, jobs, head: {"ok": False, "fatal": "script-threw", "error": "x"}
    code, out = rig.run()
    assert code == 1 and "nothing written" not in out and "p1-10 page 1: unconfirmed" in out


def test_the_report_names_the_payload_to_pin_again(rig):
    """Each changed payload gets its own folder, so the default folder is not always the stale one."""
    rig.setup(text_pages(3))
    assert rig.run("--pages", "1")[0] == 0
    edit_draft(rig, "p3-30")
    rig.run("--pages", "1-2")
    edit_draft(rig, "p3-30", "A third draft")
    pinned = []
    for _ in range(2):
        out = rig.run("--pages", "1-2")[1]
        pinned.append(re.search(r"--payload (\S+);", out).group(1))
        r = rig.kit.emit("repin", "--module", "module.json", "--answers", "answers.json", "--payload", pinned[-1])
        assert r.returncode == 0, r.stdout + r.stderr
    assert set(pinned) == {str(rig.payload()), str(rig.payload("fill-js-2"))}
    assert "report: " in rig.run()[1]


def choice(iid, number, **kw):
    return item(iid, number, "multiple-choice", "mc", constraints={"note": "single-select"},
                options=[{"option_id": "o1", "text": "A"}, {"option_id": "o2", "text": "B"}], **kw)


def test_a_planned_item_that_got_no_job_is_not_a_finished_run(rig):
    rig.kit.write("module.json", module([*text_pages(1), (2, [choice("p2-20", "20")])]))
    rig.kit.write("answers.json", answers([drafted("p1-10"), drafted("p2-20")]))
    code, out = rig.run()
    assert code == 2 and "1 of 2 planned item(s)" in out and "p2-20 page 2: no-selection, not written" in out
    code, out = rig.run("--pages", "1")
    assert code == 0 and "1 of 1" in out, out
    path = rig.kit.run_dir() / "fill-notes.json"
    rig.kit.write(path, dict(rig.kit.read(path), items={"p2-20": {"result": "skipped", "stopped_reason": "left open"}}))
    code, out = rig.run()
    assert code == 0 and "1 of 2" in out and "report: " in out, out


def test_a_manual_page_that_is_confirmed_is_not_asked_about_again(rig):
    pages = text_pages(2)
    pages[1][1].append(item("p2-99", "99", "multiple-choice", "mc", attempts="single"))
    rig.kit.write("module.json", module(pages))
    rig.kit.write("answers.json", answers([drafted("p1-10"), drafted("p2-20")]))
    assert rig.run("--manual-pages", "2")[0] == 0
    code, out = rig.run()
    assert code == 0 and "--manual-pages" not in out, out


def rat_run(rig, toml=""):
    """Page 1 is ordinary, page 2 a team test the user lets the draft fill."""
    rig.kit.config('[rat]\ntrat = "ask"\n' + toml)
    quiz = [choice(f"p2-2{k}", f"2{k}") for k in range(3)]
    rig.kit.write("module.json", module([(1, [choice("p1-10", "10", assessment_type="instantFeedback")]), (2, quiz)]))
    rig.kit.write("answers.json", answers([drafted(i, proposed_selection=["o1"])
                                           for i in ("p1-10", "p2-20", "p2-21", "p2-22")]))
    files = ["--module", "module.json", "--answers", "answers.json"]
    rig.kit.run("page_kinds.py", "mark", *files, "--mark", "2=trat", "--answer", "Team test")
    r = rig.kit.run("page_kinds.py", "choose", *files, "--page", "2", "--fill", "draft", "--answer", "Use the draft")
    assert r.returncode == 0, r.stdout + r.stderr
    return files


def enter_rat(rig, files):
    """Page 2 by its own step: payload, scripts, fill, verify, record."""
    out = rig.kit.run_dir() / "fill-js-rat"
    pay = out / "fill-payload.json"
    steps = [["payload", *files, "--pages", "2", "--out", out],
             ["scripts", "--module", "module.json", "--out", out, "--payload", pay, "--form", "function", "--no-stub"]]
    for step in steps:
        r = rig.kit.emit(*map(str, step))
        assert r.returncode == 0, r.stdout + r.stderr
    for call in rig.kit.read(out / "scripts.json")["calls"][:2]:
        rig.tab.goto(f"{RUN}/page/2")
        rig.tab.run(call["rendered"], save_as=f"rat-{call['kind']}.json")
    logs = rig.tab.logs
    r = rig.kit.emit("record", "--module", "module.json", "--fill", str(logs / "rat-fill.json"),
                     "--verify", str(logs / "rat-verify.json"), "--payload", str(pay))
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_rat_page_that_was_entered_is_no_next_step(rig):
    files = rat_run(rig, "[fill.check_answer]\nenabled = true\n")
    code, out = rig.run()
    assert code == 2 and "RAT pages 2 run last" in out
    assert -1 < out.index("next: Check Answer") < out.index("next: RAT pages 2")   # the test comes last
    enter_rat(rig, files)
    code, out = rig.run()
    assert code == 0 and "4 of 4" in out and "report: " in out, out
    assert "RAT pages" not in out and "Check Answer" not in out


def test_a_placement_with_a_note_is_no_next_step(rig):
    rig.kit.config("[fill.check_answer]\nenabled = true\n")
    pages = text_pages(1)
    pages[0][1].append(item("p1-77", "77", "image-labeling", "lab", options=[{"option_id": "o1", "text": "A"}]))
    rig.kit.write("module.json", module(pages))
    label = drafted("p1-77", label_placements=[{"label": "A", "target": "anchor 0 at 1% across, 2% down"}])
    rig.kit.write("answers.json", answers([drafted("p1-10"), label]))
    assert "next: 1 placement(s)" in rig.run()[1]
    path = rig.kit.run_dir() / "fill-notes.json"
    rig.kit.write(path, dict(rig.kit.read(path), items={"p1-77": {
        "result": "filled-unverified", "stopped_reason": "placed by its own step", "attempted": True}}))
    code, out = rig.run()
    assert code == 0 and "report: " in out and "see references/placement.md" not in out, out
    assert "placement(s)" not in out and "next: Check Answer" in out, out
    rig.kit.write(path, dict(rig.kit.read(path), items={"p1-77": {
        "result": "failed", "stopped_reason": "the fresh load read another value", "attempted": True}}))
    out = rig.run()[1]
    assert "p1-77 page 1: placement" in out and "next: 1 placement(s)" in out, out


def test_an_occupied_panel_that_the_user_keeps_is_no_next_step(rig):
    rig.setup(text_pages(2))
    rig.tab.server["p1-10"] = 99
    code, out = rig.run()
    assert code == 2 and "ask the user about each skipped target" in out
    path = rig.kit.run_dir() / "fill-notes.json"
    rig.kit.write(path, dict(rig.kit.read(path), items={"p1-10": {
        "result": "skipped", "stopped_reason": "the earlier text stays", "attempted": True}}))
    code, out = rig.run()
    assert code == 0 and "report: " in out and "ask the user about each skipped target" not in out, out


def test_a_mode_the_report_rejects_is_refused_before_any_write(rig):
    rig.kit.write("module.json", module(text_pages(3), commit_boundaries={
        "checkpoint_pages": [3], "checkpoints": [], "checkpoints_container_present": True}))
    rig.kit.write("answers.json", answers([drafted("p1-10"), drafted("p2-20")]))
    for mode in ("auto", "skip-all"):
        code, out = rig.run(mode=mode)
        assert code == 3 and "--approval-mode manual" in out and not rig.tab.connects, out
    path = rig.kit.run_dir() / "fill-notes.json"
    assert rig.kit.read(path).get("approval_mode") is None
    assert rig.run(mode="manual")[0] == 0
    rig.kit.write(path, dict(rig.kit.read(path), approval_mode="auto"))   # an earlier release recorded it
    code, out = rig.run(mode="manual")
    assert code == 3 and "Use --approval-mode auto" not in out and "correct the file" in out


@pytest.mark.parametrize("name", ["other-origin", "not-a-run-page"])
def test_a_login_page_goes_to_the_user(rig, name):
    rig.setup(text_pages(2))
    rig.tab.error[1] = Stop(name, "the tab ended on https://login.example.com/")
    code, out = rig.run()
    assert code == 2 and "sign in" in out and "same command" in out and "--exclude" not in out


def test_the_printed_exclude_is_quoted_for_the_shell(rig):
    iid = "p1-12;touch${IFS}X"
    rig.setup([(1, [item(iid, "12", "text-response", "text-question")])])
    rig.tab.results[iid] = ["no-panel"]
    assert f"--exclude '{iid}'" in rig.run()[1]
    rig.tab.results.clear()
    assert rig.run()[0] == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without a signal")
@pytest.mark.parametrize("result, code, step", [("todo", 0, ""), ("failed", 2, "next: tell the user what was not written: p2-20")])
def test_a_refused_draft_with_a_note_is_settled_or_names_its_step(rig, result, code, step):
    rig.kit.write("module.json", module([*text_pages(1), (2, [choice("p2-20", "20")])]))
    rig.kit.write("answers.json", answers([drafted("p1-10"), drafted("p2-20")]))
    rig.run()
    path = rig.kit.run_dir() / "fill-notes.json"
    todo = {"todo": {"blocker": "The user picks the option.", "placement": "page 2, panel 20"}} if result == "todo" else {}
    rig.kit.write(path, dict(rig.kit.read(path), items={"p2-20": {
        "result": result, "stopped_reason": "left for the user", "attempted": result == "failed", **todo}}))
    got, out = rig.run()
    assert got == code and "report: " in out and step in out, out


def test_the_scripts_of_another_fill_are_left_alone(rig, tmp_path):
    """Another data folder can hold a run of the same module, with its own fill.py at work."""
    js, fill = tmp_path / "js", rig.tab.fill
    rig.kit.config(f"[browser]\njs_tmp_dir = '{js}'\n")
    rig.setup(text_pages(1))

    def beside(cfg, jobs, head):
        (js / "fill-c1-r101-p7-0.js").write_text("other", encoding="utf-8", newline="\n")
        return fill(cfg, jobs, head)
    rig.tab.fill = beside
    assert rig.run()[0] == 0
    assert [p.name for p in js.iterdir()] == ["fill-c1-r101-p7-0.js"]


def test_a_command_in_a_problem_is_printed_whole(rig, monkeypatch):
    import fill
    path = "/x" * 200 + "/fill-payload.json"

    def make(args):
        raise fill.make_fill_report.Refused(f"run emit_fill.py repin --payload {path}")
    monkeypatch.setattr(fill.make_fill_report, "make", make)
    rig.setup(text_pages(1))
    assert path in rig.run()[1]


def test_an_end_during_the_rendering_leaves_no_script(rig, tmp_path, monkeypatch):
    import emit_fill
    js, render, made = tmp_path / "js", emit_fill.render_script, []
    rig.kit.config(f"[browser]\njs_tmp_dir = '{js}'\n")
    rig.setup(text_pages(3))

    def ended(*a, **k):
        made.append(render(*a, **k))
        if len(made) == 3:
            os.kill(os.getpid(), signal.SIGTERM)
        return made[-1]
    monkeypatch.setattr(emit_fill, "render_script", ended)
    with pytest.raises(SystemExit):
        rig.run()
    assert len(made) == 3 and list(js.iterdir()) == []
