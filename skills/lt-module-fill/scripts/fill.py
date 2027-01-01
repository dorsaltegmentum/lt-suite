#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fill every planned page of one Lt run in the user's Chrome, and confirm each save.

    fill.py plan --module M --answers A [--approvals F] [--config F] [--data-dir D]
    fill.py --module M --answers A --approval-mode manual|auto|skip-all [--pages 4-11]
            [--exclude ITEM ...] [--manual-pages 7,9] [--approvals F] [--config F] [--data-dir D]

`plan` reads, prints what the user approves and writes nothing. Exit: 0 something is fillable |
1 open questions | 2 nothing is fillable | 3 refused input.

Run the fill after the user approved that plan. It classifies the pages when page-kinds.json is
missing or out of date, records --approval-mode in fill-notes.json, and after the last page builds
and validates the report through make_fill_report.py. It calls emit_fill.py for the
payload, the scripts and the records, and ltcore.visit for every page load. Per call: open the
page, run the fill script, load the page fresh (in a new tab while the save is unconfirmed or
failed), run the verify script, record both receipts. A page whose verify misses runs once more.

Held and listed, never filled: pages that need approval_mode manual, until --manual-pages names
them; RAT pages, label and category placements and uploads, which keep their own steps; every
item emit_fill.py refuses or finds occupied.

It stops at the first fatal, ok false, guard trip or result it does not know. Receipts and
records stay, and the same command skips the pages they confirm. A payload already on disk is
reused when nothing in it changed; otherwise the new one goes to the next fill-js-<N> folder,
because the earlier one is the record of what was written.

Exit: 0 every planned item confirmed by a fresh load | 1 stopped, unconfirmed or report refused |
2 nothing to fill, or the user must act | 3 refused input | 4 Chrome cannot be reached.
"""
from __future__ import annotations

import sys
if sys.version_info < (3, 11):
    sys.exit("lt-suite needs Python 3.11 or newer. Run the setup skill's bootstrap step: python3 <setup skill>/scripts/setup.py bootstrap")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "_shared"))
import ltcore  # noqa: E402
ltcore.bootstrap([])
from ltcore import chrome, config, ltjs, page_kinds, rat, store, visit  # noqa: E402

import argparse  # noqa: E402
import contextlib  # noqa: E402
import datetime as dt  # noqa: E402
import io  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import signal  # noqa: E402
import tempfile  # noqa: E402
import textwrap  # noqa: E402
from collections import Counter  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit_fill  # noqa: E402
import make_fill_report  # noqa: E402
import plan_fill  # noqa: E402

MAX_OUTPUT = 1500
SKIPPED = {"occupied-skipped", "changed-since-fill-skipped", "occupancy-unknown-skipped"}
PLACEMENTS = {t for t, kind in emit_fill.KIND.items() if kind not in emit_fill.SET_KINDS}


class Halt(Exception):
    """The run ends here: .code is the name to look up in failure-modes.md."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class Run:
    def __init__(self, args, cfg):
        self.args, self.cfg = args, cfg
        self.mod = emit_fill.load_module(args.module)
        self.st = store.Store(cfg, data_dir=args.data_dir)
        self.mid = self.mod["module_id"]
        self.dir, self.logs = self.st.run_dir(self.mid), self.st.logs_dir(self.mid)
        self.logs.mkdir(parents=True, exist_ok=True)
        for folder in (self.dir, self.logs):
            os.chmod(folder, 0o700)
        # Microseconds: a second command in the same second must not replace the first one's receipts.
        self.stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        self.trace, self.calls, self.signals = [], itertools.count(1), Counter()
        self.status: dict[str, tuple[str, str]] = {}   # item -> (confirmed | unconfirmed | skipped | stopped, why)

    def quiet(self, command, **fields) -> int:
        """Run one emit_fill command in process; what it prints goes to the log."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = command(argparse.Namespace(module=self.args.module, config=self.args.config,
                                              data_dir=self.args.data_dir, **fields), self.cfg)
        self.trace.append(out.getvalue())
        return code

    # ---- what to fill ----
    def build(self) -> None:
        items = {i["item_id"]: i for p in self.mod["pages"] for i in p["items"]}
        unknown = sorted(set(self.args.exclude) - set(items))
        if unknown:
            raise emit_fill.Refusal(f"--exclude names no item of {self.mid}: {', '.join(unknown)}")
        self.placements = {iid for iid, i in items.items() if i["type"] in PLACEMENTS} - set(self.args.exclude)
        with tempfile.TemporaryDirectory(prefix=".fill-", dir=self.dir) as td:
            self.quiet(emit_fill.cmd_payload, answers=self.args.answers, out=td, pages=None,
                       exclude=sorted({*self.args.exclude, *self.placements}), anchors=None,
                       approvals=self.args.approvals, replace=False, against=None, include_rat=False, force=True)
            self.pay = emit_fill.load(Path(td) / "fill-payload.json")
            for n in itertools.count(1):
                self.out = self.dir / ("fill-js" if n == 1 else f"fill-js-{n}")
                self.payload = self.out / "fill-payload.json"
                self.sweep()
                if not self.payload.exists():
                    self.out.mkdir(exist_ok=True)
                    for name in ("plan.json", "fill-payload.json"):
                        os.replace(Path(td) / name, self.out / name)
                    break
                old = emit_fill.load(self.payload)
                if dict(old, generated_at=None) == dict(self.pay, generated_at=None):
                    break
        self.wanted = wanted = emit_fill.parse_pages(self.args.pages)
        pages = {int(p): pg for p, pg in self.pay["pages"].items()
                 if pg["jobs"] and (wanted is None or int(p) in wanted)}
        self.page_of = {j["item"]: p for p, pg in pages.items() for j in pg["jobs"]}
        # Strict reading of "a page with a commit boundary": an open single-attempt item counts.
        manual = {r["page_index"] for r in plan_fill.manual_mode_pages(self.mod, self.pay["plan"])}
        manual |= {p for p, pg in pages.items() if pg["single_attempt_keys"]}
        self.rat = sorted(p for p, pg in pages.items() if pg["rat"])
        named = emit_fill.parse_pages(self.args.manual_pages) or set()
        self.manual = sorted(manual.intersection(pages) - named - set(self.rat))
        latest = {}
        if (self.dir / "receipts.json").is_file():
            latest = {r["item_id"]: r for r in emit_fill.load(self.dir / "receipts.json")["receipts"]}
        wrote = {}   # (payload sha256, item) -> digest of the job that payload holds
        for path in self.dir.glob("fill-js*/*-payload.json"):
            sha = emit_fill.sha256(path)
            wrote.update({(sha, j["item"]): emit_fill.job_digest(p, j)
                          for p, pg in emit_fill.load(path).get("pages", {}).items() for j in pg["jobs"]})
        for p, pg in pages.items():
            for job in pg["jobs"]:
                r = latest.get(job["item"], {})
                sha = (r.get("source_payload") or {}).get("sha256")
                if (wrote.get((sha, job["item"])) == emit_fill.job_digest(p, job)
                        and str(r["observed_hash"]) == str(emit_fill.expected_hash(job))):
                    self.status[job["item"]] = ("confirmed", "")
        self.rat_begun = any(self.page_of[i] in self.rat for i in self.status)
        left = [p for p in sorted(pages) if not all(j["item"] in self.status for j in pages[p]["jobs"])]
        self.todo = [p for p in left if p not in {*self.rat, *self.manual}]
        self.rat, self.manual = [p for p in self.rat if p in left], [p for p in self.manual if p in left]

    def sweep(self) -> None:
        """Delete the rendered scripts a killed command left behind: they hold drafted answers."""
        manifest = self.out / "scripts.json"
        for c in emit_fill.load(manifest)["calls"] if manifest.is_file() else []:
            path = Path(c["rendered"] or "")
            if path.parent == ltjs.out_dir_for(self.cfg) and path.suffix == ".js":   # never a path someone wrote in
                path.unlink(missing_ok=True)

    # ---- the browser ----
    def tab(self, browser) -> str | None:
        """The id of an open tab on this run, or None."""
        root = re.match(r"https?://[^?#]*/runs/\d+(?=/|$)", self.mod.get("source_url") or "")
        return next((t["id"] for t in browser.tabs()
                     if root and re.split(r"[?#]", t["url"])[0].startswith(root.group(0) + "/")
                     and re.search(r"/run/(?:page/\d+|background)/*$", re.split(r"[?#]", t["url"])[0])), None)

    def fill(self, browser) -> None:
        plan = self.out / "plan.json"
        emit_fill.write_json(plan, self.pay["plan"])   # never navigate by what another writer left there
        self.visit = visit.Visit(browser, self.cfg, str(plan), self.logs)
        try:
            self.loop()
        finally:
            with contextlib.suppress(chrome.BrowserError):
                self.visit.close()

    def loop(self) -> None:
        tried = set()
        while self.todo:
            before = self.calibration()
            try:   # a stop during the rendering leaves drafted answers too
                man = emit_fill.write_scripts(self.pay, self.out, self.payload, self.cfg, self.st,
                                              requested=int(self.cfg.get("fill.max_pages_per_call") or 1),
                                              lib_url=None, form="function", stub=False, render=True,
                                              only_pages=set(self.todo))
                fills = [c for c in man["calls"] if c["kind"] == "fill"]
                for call, check in zip(fills, (c for c in man["calls"] if c["kind"] == "verify")):
                    missed = self.one(call, check)
                    again = [p for p in missed if p not in tried]
                    tried.update(missed)
                    self.todo = sorted(again + [p for p in self.todo if p not in call["pages"]])
                    # The remaining scripts hold the calibration they were written with.
                    if again or call.get("ticket") or self.calibration() != before:
                        break
            finally:
                for path in ltjs.WRITTEN:   # another fill.py may keep its own scripts in the same folder
                    path.unlink(missing_ok=True)

    def calibration(self):
        cal = emit_fill.load_calibration(self.st.calibration_path)
        return emit_fill.calibration_state(cal, self.pay["origin"])[:2]

    def script(self, call) -> tuple[dict, str]:
        name = f"{call['kind']}-{self.stamp}-{next(self.calls):02}-p{'-'.join(map(str, call['pages']))}.json"
        return self.visit.run(call["rendered"], save_as=name), str(self.logs / name)

    def one(self, call, check) -> set[int]:
        """Fill, verify from a fresh load and record one call; the pages with an unconfirmed write."""
        url = self.pay["pages"][str(call["pages"][0])]["url"]
        items = [j["item"] for p in call["pages"] for j in self.pay["pages"][str(p)]["jobs"]]
        self.visit.goto(url)
        before = dict(self.status)
        self.status.update({i: ("unconfirmed", "the fill script started; no fresh-load verify yet") for i in items})
        got, fill_path = self.script(call)
        ran = got.get("ok") is True
        if not ran:
            # The guard can fail a receipt after the saves, and a script that threw counts no writes.
            if got.get("writes") or got.get("fatal") in (None, "script-threw"):
                raise Halt(str(got.get("fatal") or "ok: false"),
                           f"page {call['pages'][0]}, it may have written, no fresh-load verify yet")
            self.status = before
            if got.get("fatal") != "calibration-stale":
                raise Halt(str(got["fatal"]), f"page {call['pages'][0]}, nothing written")
        else:
            self.signals[got.get("save_signal")] += 1
        pending = got.get("save_signal") in ("unconfirmed", "error") or bool(got.get("next"))
        try:
            self.visit.goto(url, fresh_tab=pending)
        except (visit.Stop, chrome.BrowserError) as e:
            if pending or e.code != "save-pending":
                raise
            self.visit.goto(url, fresh_tab=True)
        ver, verify_path = self.script(check)
        if ver.get("ok") is not True or ver.get("fresh_load") is not True:
            raise Halt(str(ver.get("fatal") or "fresh_load is not true"), f"verify of page {call['pages'][0]}")
        results = {r["item"]: r["result"] for r in got["items"]} if ran else {}
        self.quiet(emit_fill.cmd_record, fill=[*self.unrecorded(results), fill_path], verify=verify_path,
                   payload=[str(self.payload)], supersede=False, check=None, dialog=None)
        if not ran:
            raise Halt("calibration-stale", "recorded; nothing written in this call")
        return self.judge(items, results, {r[0]: r[1] for r in ver["items"]})

    def unrecorded(self, results) -> list[str]:
        """Fill receipts an earlier command saved and never recorded, because it ended before its
        verify, when this call found everything they wrote on the page."""
        there = {i for i, r in results.items() if r == "already-new"}
        waits = self.dir / "save-waits.json"
        known = {w["receipt_sha256"] for w in emit_fill.load(waits)["save_waits"]} if waits.is_file() else set()
        sha16, out = emit_fill.sha256(self.payload)[:16], []
        for path in sorted(self.logs.glob("fill-*-p*.json")) if there else []:
            doc = emit_fill.load(path)
            wrote = {r["item"] for r in doc.get("items") or [] if r["result"] in emit_fill.PASS_RESULTS}
            if (wrote and wrote <= there and doc.get("source_payload_sha16") == sha16
                    and emit_fill.sha256(path) not in known):
                out.append(str(path))
        return out

    def judge(self, items, results, read) -> set[int]:
        unknown = {i: str(r) for i, r in results.items() if i not in items}
        for iid in items:
            result = results.get(iid, "missing from the receipt")
            if result in emit_fill.WRITE_RESULTS:
                ok = read.get(iid) == "ok"
                self.status[iid] = ("confirmed", "") if ok else \
                    ("unconfirmed", f"{result}, and the fresh load reads {read.get(iid, 'nothing')}")
            elif result in SKIPPED:
                self.status[iid] = ("skipped", result)
            else:
                unknown[iid] = result
                self.status[iid] = ("stopped" if iid in results else "unconfirmed", result)
        if unknown:
            raise Halt(next(iter(unknown.values())), f"item {next(iter(unknown))}")
        return {self.page_of[i] for i in items if self.status[i][0] == "unconfirmed"}

    # ---- the report ----
    def finish(self, stopped: str = "", code: int | None = None) -> int:
        """Print totals, the items that need attention and the next step; return the exit code."""
        told, problems, step = report(self, stopped)
        noted = {}   # what the built report says: a placement with a note is no next step, unless it failed
        if told.startswith("report: "):
            noted = {r["item_id"]: r["result"] for r in emit_fill.load(self.dir / "fill-report.json")["items"]}
        done = {i for i, result in noted.items() if result not in ("todo", "failed")}
        held = {*self.manual, *self.rat}
        kinds = Counter(s for s, _ in self.status.values())
        lines = [f"{iid} page {self.page_of[iid]}: " + (why if kind != "unconfirmed" else f"unconfirmed ({why})")
                 for iid, (kind, why) in self.status.items() if kind != "confirmed"]
        lines += [f"{r['item']} page {r['page']}: {r['reason']}, not written" for r in self.pay["refused"]]
        # An approval is asked for in its own step; any other refused draft leaves the plan unfinished.
        gaps = [r["item"] for r in self.pay["refused"] if r["reason"] != "refused-single-attempt"
                and (self.wanted is None or r["page"] in self.wanted)]
        unfit = sorted(i for i in gaps if noted.get(i, "failed") == "failed")
        by_hand = [t for t in self.pay["todo"] if t["item"] not in done]
        lines += [f"{t['item']} page {t['page']}: {t['kind']}, see "
                  + ("references/micrographs.md" if t["kind"] == "upload" else "references/write-paths.md")
                  for t in by_hand]
        placed = [f"{n['item']} page {n['page']}: placement, see references/placement.md"
                  for n in self.pay["not_emitted"] if n["item"] in self.placements - done and "--exclude" in n["reason"]]
        lines += placed
        plan_held = Counter(n["reason"] for n in self.pay["not_emitted"] if n["reason"].startswith("plan"))
        lines += [f"{n} drafted item(s) not planned: {why}" for why, n in plan_held.items()]

        waiting = sum(1 for i, p in self.page_of.items() if i not in self.status and p not in held)
        head = [f"{self.mid}: {kinds['confirmed']} of {len(self.page_of) + len(gaps)} planned item(s) confirmed by a fresh load"
                + (f", {waiting} not reached" if waiting else "")
                + (f"; stops before page {self.pay['stop_before_page']}" if self.pay["stop_before_page"] else "")]
        if stopped:
            head.append("STOPPED: " + " ".join(stopped.split())[:300])
        if self.signals:
            head.append("save signals: " + ", ".join(f"{k} {n}" for k, n in sorted(self.signals.items(), key=str)))
        steps = []
        refused = [i for i, (kind, _) in self.status.items() if kind == "stopped"]
        if stopped and code is None and refused:
            steps.append("look the name up in references/failure-modes.md and tell the user, then run the same command "
                         f"with --exclude {shlex.join(sorted({*self.args.exclude, *refused}))}; it skips confirmed pages")
        elif stopped and code is None:
            steps.append("look the name up in references/failure-modes.md, then run the same command; "
                         "it skips confirmed pages")
        elif stopped and code == 1:
            steps.append("run nothing else in the browser; report this stop to the user "
                         "(references/failure-modes.md names the cause)")
        elif kinds["unconfirmed"]:
            steps.append("report these items as unconfirmed")
        skipped = [i for i, (kind, _) in self.status.items() if kind == "skipped" and i not in done]
        if skipped:
            steps.append("ask the user about each skipped target; replacing is in references/tool-route.md")
        if unfit and noted:
            steps.append(f"tell the user what was not written: {', '.join(unfit)}")
        if self.manual:
            pages = ",".join(map(str, self.manual))
            steps.append(f"pages {pages} need manual approval: ask the user about each, then add --manual-pages {pages}")
        if code is None:
            code = (1 if stopped or waiting or kinds["unconfirmed"]
                    else 2 if steps or self.rat or unfit or not self.page_of else 0)
        if not stopped:
            uploads = sum(t["kind"] == "upload" for t in by_hand)
            steps += [f"{n} {what}" for n, what in ((len(placed), "placement(s): references/placement.md"),
                                                    (uploads, "upload(s): references/micrographs.md")) if n]
            if not (self.page_of or gaps or steps):
                steps.append("nothing to fill: tell the user")
            if (self.cfg.get("fill.check_answer.enabled", False) is True and kinds["confirmed"] and not self.rat_begun
                    and not (problems or unfit or self.manual or waiting or kinds["unconfirmed"] or skipped)):
                steps.append("Check Answer, then build the report again with make_fill_report.py")
        if self.rat:
            steps.append(f"RAT pages {','.join(map(str, self.rat))} run last: references/write-paths.md")
        head.append(told)
        lines = problems + lines
        code = code or int(bool(problems))
        if step and (problems or self.page_of or gaps):
            steps.append(step)
        log = self.logs / f"fill-{self.stamp}.txt"
        tail = [f"next: {s}" for s in steps] + [f"payload: {self.payload}", f"log: {log}"]
        log.write_text("\n".join([*head, *lines, *tail, "", *self.trace]), encoding="utf-8", newline="\n")
        room = MAX_OUTPUT - 40 - sum(len(s.encode()) + 1 for s in head + tail)
        shown = [s for s, used in zip(lines, itertools.accumulate(len(s.encode()) + 1 for s in lines)) if used <= room]
        if len(shown) < len(lines):
            shown.append(f"and {len(lines) - len(shown)} more in the log")
        print("\n".join(head + shown + tail))
        return code


def page_record(args, cfg, mod, ans) -> tuple[dict, Path | None]:
    """A page-kinds record that is current for these answers, and the path to write it to, or
    None when the file on disk is current: that file may be the pinned record of an earlier fill."""
    policy, st = rat.policy_from_config(cfg), store.Store(cfg, data_dir=args.data_dir)
    rat.validate_roots(policy, data_dir=st.data_dir)
    path, sha = st.run_dir(mod["module_id"]) / "page-kinds.json", emit_fill.sha256(args.answers)
    now = page_kinds.load_current(mod, cfg, ans, data_dir=args.data_dir, answers_sha256=sha)
    if now:
        return now, None
    old = emit_fill.load(path) if path.is_file() else None
    return page_kinds.classify(mod, policy, old, ans, answers_sha256=sha), path


def classify(args, cfg) -> None:
    """Write a current page-kinds.json. Marks and choices stay while their page is unchanged; a
    page with no decision stays held. A module with no possible test page gets no record."""
    mod, ans = emit_fill.load_module(args.module), emit_fill.load(args.answers)
    emit_fill.check_binding(mod, ans)
    record, path = page_record(args, cfg, mod, ans)
    if path and (path.is_file() or record["scan"]["pages"]):
        page_kinds.atomic_write(path, record)


def record_mode(run: Run, mode: str) -> None:
    """Write --approval-mode into fill-notes.json; the report has one mode for the whole run."""
    path = run.dir / "fill-notes.json"
    notes = emit_fill.load(path)
    must = run.pay["plan"]["manual_mode_pages"]
    waived = isinstance(notes, dict) and notes.get("user_decisions")   # the report check decides what those cover
    if mode != "manual" and must and not waived:   # one mode for the whole run, and these pages need manual
        raise emit_fill.Refusal(f"page {must[0]['page_index']} ({must[0]['rule']}) needs a manual run. Ask the user "
                                "to approve each page to fill, then use --approval-mode manual. This command wrote nothing")
    had = notes.get("approval_mode") if isinstance(notes, dict) else "no JSON object"
    if had not in (None, mode):
        raise emit_fill.Refusal(f"{path} already records approval_mode {had} for this run, not {mode}. "
                                + ("If the user approved each filled page, correct the file" if must else
                                   f"Use --approval-mode {had}, or correct the file if it is wrong"))
    if had is None:
        emit_fill.write_json(path, dict(notes, approval_mode=mode))


def report(run: Run, stopped: str) -> tuple[str, list[str], str]:
    """Build and validate the report in process: (headline, problems, next step)."""
    if stopped:
        return "no report: the run stopped early", [], ""
    argv = ["--module", run.args.module, "--answers", run.args.answers]
    for name in ("approvals", "config", "data_dir"):
        if getattr(run.args, name):
            argv += ["--" + name.replace("_", "-"), getattr(run.args, name)]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = make_fill_report.make(make_fill_report.parser().parse_args(argv))
    except make_fill_report.Refused as e:
        run.trace.append(make_fill_report.refusal_text(e))
        if len(e.problems) > bool(e.missing):
            return (f"no report: {len(e.problems)} problem(s)", [p if "repin" in p else textwrap.shorten(p, 400, placeholder="...")
                                                                 for p in e.problems],
                    "fix what the report names, then run the same command")
        more = f" and {len(e.missing) - 10} more" if len(e.missing) > 10 else ""
        return (f"no report: {len(e.missing)} item(s) have neither a receipt nor a note: {', '.join(e.missing[:10])}{more}", [],
                f"fill each of them, or write what happened to it under items in {run.dir / 'fill-notes.json'} "
                f"(references/fill-notes.md); then run the same command")
    except (config.ConfigError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return f"no report: unreadable input ({type(e).__name__})", [str(e)], "run make_fill_report.py for the cause"
    run.trace.append(out.getvalue())
    said = out.getvalue().splitlines()
    if code:
        return (f"report REJECTED: {run.dir / 'fill-report.rejected.json'}",
                [textwrap.shorten(x, 400, placeholder="...") for x in said if x.startswith("  ")] or said[-1:],
                "correct the run or ask the user; never edit the report")
    return "report: " + said[-1].removeprefix("wrote "), [], ""


def plan_lines(mod, ans, pl, cmd) -> tuple[list[str], int]:
    """What the user must see before approving a fill, and the exit code. cmd(script, subcommand,
    *words) gives the command line of a reply."""
    drafts = {a["item_id"]: a for a in ans["items"]}
    decided = [d for d in pl["rat_pages"] if d["decision"] != "not-rat"]
    tests, ready = {d["page_index"] for d in decided}, Counter()
    pages = {p["page_index"]: p for p in mod["pages"]}
    titles = {i: json.dumps((p.get("title") or "")[:30], ensure_ascii=False) for i, p in pages.items()}
    fill, own, held, todo, other, count = {}, [], [], [], Counter(), 0
    for page in pl["pages"]:
        idx = page["page_index"]
        for e in page["items"]:
            iid, skip, draft = e["item_id"], e.get("skip") or {}, drafts.get(e["item_id"], {})
            by_hand = e.get("todo") or draft.get("todo")
            if skip.get("class") == "single-attempt-unapproved" and idx not in tests:
                held.append((iid, idx))
            elif by_hand and not e["fillable"]:
                todo.append(f"TODO {iid} page {idx}: {textwrap.shorten(by_hand['blocker'], 100, placeholder='...')}")
            elif not e["fillable"]:
                other[skip.get("skip_reason") or "held"] += 1
            elif e["draft_state"] not in ("drafted", "rat-sheet"):
                other[e["draft_state"]] += 1
            elif idx in tests:
                ready[idx] += 1
            elif emit_fill.KIND.get(e["type"]) in emit_fill.SET_KINDS:
                fill.setdefault(idx, []).append(iid)
                count += 1
            else:
                own.append(f"{iid} page {idx} ({'micrographs' if e['type'] in emit_fill.UPLOAD_TYPES else 'placement'}.md)")
    skipped = {s["page_index"]: s["reason"] for s in pl["skipped_pages"]}
    for idx, why in skipped.items():
        if idx not in tests:
            other[why] += sum(drafts.get(i["item_id"], {}).get("status") == "drafted" for i in pages[idx]["items"])
    bm, manual = pl["boundary_map"], {r["page_index"] for r in pl["manual_mode_pages"]}
    alone = sorted((manual | {i for i, p in pages.items() if any(x.get("attempts") != "multi" for x in p["items"])})
                   .intersection(fill))

    def some(label, parts):
        return [f"{label}: {', '.join(parts)}"] if parts else []
    stop = pl["stop_before_page"]
    lines = [f"{pl['module_id']}: {count} item(s) to fill on {len(fill)} page(s), "
             + (f"stops before page {stop}" if stop else "no stop page"),
             "one-way doors: " + (", ".join(f"page {d['page_index']} {d['class']}" for d in bm["doors"]
                                            if d["severity"] == "stop") or "none in the capture")]
    lines += some("never opened", [n["route"] for n in bm["never_navigated"]])
    lines += some("already submitted", [f"{s['item_id']} page {s['page_index']}" for s in bm["single_attempts_passed"]])
    lines += [f"page {i} {titles[i]}: {', '.join(ids)}" for i, ids in fill.items()]
    if alone:
        lines.append(f"ask for each of these pages alone, then add --manual-pages {','.join(map(str, alone))}")
    if held:
        lines += some("held, single-attempt, the user checks and submits", [f"{i} page {p}" for i, p in held])
        lines.append("  to write one the user approves: " + cmd(
            "emit_fill.py", "approve", "--item", held[0][0] if len(held) == 1 else "<item>", "--quote", "<verbatim reply>"))
    lines += todo + some("own steps after the fill", own)
    lines += some("not written", [f"{n} {why}" for why, n in other.items() if n])
    asks = []
    for d in decided:
        idx, sheet = d["page_index"], d.get("sheet")
        source = ", ".join(d["sources"]) or ("capture hint" if d["rat_candidate"] else "question shape")
        lines.append(f"possible test: page {idx} {titles[idx]}, {len(pages[idx]['items'])} items, {d['kind'] or 'kind unknown'}, "
                     f"source {source}: {d['decision']}"
                     + (f" {sheet['root']}:{sheet['name']}, {ready[idx]} item(s) last, by write-paths.md" if ready[idx] and sheet
                        else f", {ready[idx]} item(s) last, by write-paths.md" if ready[idx] else ""))
        if not d.get("question") or skipped.get(idx) != d["decision"]:   # past the stop page nothing is asked
            continue
        if d["decision"] == "rat-unclassified":
            reply = cmd("page_kinds.py", "mark", "--mark", f"{idx}=trat|irat|not-rat", "--answer", "<verbatim reply>")
        else:
            reply = cmd("page_kinds.py", "choose", "--page", str(idx), "--fill",
                        "sheet|draft|leave" if d["kind"] == "trat" else "sheet|leave",
                        *(["--sheet", f"{sheet['root']}:{sheet['name']}"] if sheet else []), "--answer", "<verbatim reply>")
        asks.append(f"ask: page {idx}: {d['question']}\n  reply: {reply}")
    lines += asks
    if asks:
        return [*lines, "next: record each reply, then run plan again"], 1
    if not (fill or own or ready):
        return [*lines, "nothing is fillable"], 2
    if fill:
        mode = "manual" if manual else "manual|auto|skip-all"
        lines.append("next, after the user approves this plan: " + cmd("fill.py", None, "--approval-mode", mode))
    return lines, 0


def parsed(ap, argv):
    """The arguments. argparse ends a wrong option with 2, which here means that the user must act."""
    try:
        return ap.parse_args(argv)
    except SystemExit as e:
        sys.exit(3 if e.code else 0)


def plan_main(argv) -> int:
    """fill.py plan: read the files, classify in memory, print the plan."""
    ap = argparse.ArgumentParser(prog="fill.py plan", description="Print what a fill would write, hold and ask.",
                                 epilog="Exit: 0 something is fillable, 1 open questions, 2 nothing is fillable, 3 refused input.")
    ap.add_argument("--module", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--approvals", help="approvals.json (default <data>/runs/<module_id>/approvals.json)")
    emit_fill._common(ap)
    args = parsed(ap, argv)

    def cmd(script, sub, *words):
        given = [(n, getattr(args, n.replace("-", "_"))) for n in ("approvals", "config", "data-dir")
                 if n != "approvals" or script != "page_kinds.py"]
        return shlex.join(["python3", str(Path(__file__).resolve().with_name(script)), *([sub] if sub else []),
                           "--module", args.module, "--answers", args.answers, *words,
                           *(x for n, v in given if v for x in ("--" + n, v))])
    cfg = config.load(args.config)
    mod, ans = emit_fill.load_module(args.module), emit_fill.load(args.answers)
    emit_fill.check_binding(mod, ans)
    record, _ = page_record(args, cfg, mod, ans)
    approvals = emit_fill.check_answers(mod, ans, args, cfg, record)
    emit_fill.check_approvals(mod, ans, approvals)
    pl = plan_fill.plan(mod, ans, False, cfg, record=record, data_dir=args.data_dir,
                        answers_sha256=emit_fill.sha256(args.answers))
    if pl["route_refusal"]:
        raise emit_fill.Refusal(pl["route_refusal"])
    lines, code = plan_lines(mod, ans, pl, cmd)
    print("\n".join(lines))
    return code


def lock(folder: Path):
    """An open file that holds this run until it closes or the process ends; None when another
    fill.py holds it. Two commands in one tab would leave pages under each other's scripts."""
    held = open(folder / "fill.lock", "ab")
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        held.close()
        return None
    return held


def go(args) -> int:
    cfg = config.load(args.config)
    run = Run(args, cfg)
    held = lock(run.dir)
    if held is None:
        print("STOPPED: another fill.py is at work on this run\nnext: wait until it ends, then run the same command")
        return 2
    with held:
        classify(args, cfg)
        run.build()
        record_mode(run, args.approval_mode)
        return drive(run)


def drive(run: Run) -> int:
    if not run.todo:
        return run.finish()
    try:
        browser = chrome.connect(run.cfg)
    except chrome.BrowserError as e:
        if e.code in ("not-allowed", "timeout"):   # the user's answer, not a reason for another route
            return run.finish(f"{e}", 2)
        return run.finish(f"{e} Use references/tool-route.md.", 4)
    with browser:
        try:
            tab = run.tab(browser)
            if tab is None:
                return run.finish(f"no open tab shows this run. Ask the user to open {run.mod.get('source_url')}", 2)
            browser.use(tab)
            run.fill(browser)
        except chrome.BrowserError as e:
            if e.code == "dialog":
                return run.finish(f"{e}. Ask the user to close the dialog, then run the same command.", 2)
            if e.code == "other-profile":
                return run.finish(str(e), 2)
            if e.code == "save-pending":   # only the user may drop or keep what that tab holds
                return run.finish(f"{e} Ask the user to check and reload that tab, then run the same command.", 2)
            return run.finish(str(e))
        except visit.Stop as e:
            if e.code in ("other-origin", "not-a-run-page"):   # usually the login page
                return run.finish(f"{e}. Ask the user to sign in and open the run, then run the same command.", 2)
            return run.finish(str(e), 2 if e.code in ("tab-moved", "two-sign-ins") else 1)
        except (Halt, emit_fill.Refusal) as e:
            return run.finish(str(e))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            return run.finish(f"unreadable receipt or file ({type(e).__name__})")
    return run.finish()


def main(argv=None) -> int:
    from ltcore.streams import configure_utf8
    configure_utf8()
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--approval-mode", required=True, choices=["manual", "auto", "skip-all"],
                    help="manual: the user approved each filled page; auto; skip-all: approvals were off")
    ap.add_argument("--pages", help="e.g. 4-11 or 4,6,7; narrows the plan, never widens it")
    ap.add_argument("--exclude", nargs="*", default=[], metavar="ITEM")
    ap.add_argument("--manual-pages", help="held pages the user approved by number, e.g. 7,9")
    ap.add_argument("--approvals", help="approvals.json (default <data>/runs/<module_id>/approvals.json)")
    emit_fill._common(ap)
    planning = argv[:1] == ["plan"]
    args = None if planning else parsed(ap, argv)
    for name in () if planning else ("module", "answers", "approvals"):
        if getattr(args, name):
            setattr(args, name, str(Path(getattr(args, name)).resolve()))
    umask = os.umask(0o077)   # answers and receipts are readable by this user only
    term = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # a tool timeout: run the finally blocks
    try:
        return plan_main(argv[1:]) if planning else go(args)
    except (emit_fill.Refusal, plan_fill.InventoryRefusal, config.ConfigError, rat.RatError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"REFUSED: invalid input ({type(e).__name__})", file=sys.stderr)
    finally:
        signal.signal(signal.SIGTERM, term)
        os.umask(umask)
    return 3


if __name__ == "__main__":
    sys.exit(main())
