#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fill every planned page of one Lt run in the user's Chrome, and confirm each save.

    fill.py --module M --answers A [--pages 4-11] [--exclude ITEM ...] [--manual-pages 7,9]
            [--approvals F] [--config F] [--data-dir D]

Run it after the user approved the plan plan_fill.py prints. It calls emit_fill.py for the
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

Exit: 0 every planned item confirmed by a fresh load | 1 stopped or unconfirmed | 2 nothing to
fill, or the user must act | 3 refused input | 4 Chrome cannot be reached.
"""
from __future__ import annotations

import sys
if sys.version_info < (3, 11):
    sys.exit("lt-suite needs Python 3.11 or newer. Run the setup skill's bootstrap step: python3 <setup skill>/scripts/setup.py bootstrap")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "_shared"))
import ltcore  # noqa: E402
ltcore.bootstrap([])
from ltcore import chrome, config, store, visit  # noqa: E402

import argparse  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import itertools  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from collections import Counter  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit_fill  # noqa: E402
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
        self.stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self.trace, self.calls, self.signals = [], itertools.count(1), Counter()
        self.status: dict[str, tuple[str, str]] = {}   # item -> (confirmed | unconfirmed | skipped | stopped, why)
        self.build()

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
                if not self.payload.exists():
                    self.out.mkdir(exist_ok=True)
                    for name in ("plan.json", "fill-payload.json"):
                        os.replace(Path(td) / name, self.out / name)
                    break
                old = emit_fill.load(self.payload)
                if dict(old, generated_at=None) == dict(self.pay, generated_at=None):
                    break
        wanted = emit_fill.parse_pages(self.args.pages)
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
        sha = emit_fill.sha256(self.payload)
        for pg in pages.values():
            for job in pg["jobs"]:
                r = latest.get(job["item"], {})
                if ((r.get("source_payload") or {}).get("sha256") == sha
                        and str(r["observed_hash"]) == str(emit_fill.expected_hash(job))):
                    self.status[job["item"]] = ("confirmed", "")
        self.todo = [p for p in sorted(pages) if p not in {*self.rat, *self.manual}
                     and not all(j["item"] in self.status for j in pages[p]["jobs"])]

    # ---- the browser ----
    def tab(self, browser) -> str | None:
        """The id of an open tab on this run, or None."""
        root = re.match(r"https?://[^?#]*/runs/\d+(?=/|$)", self.mod.get("source_url") or "")
        return next((t["id"] for t in browser.tabs()
                     if root and re.split(r"[?#]", t["url"])[0].startswith(root.group(0) + "/")), None)

    def fill(self, browser) -> None:
        self.visit = visit.Visit(browser, self.cfg, str(self.out / "plan.json"), self.logs)
        try:
            self.loop()
        finally:
            with contextlib.suppress(chrome.BrowserError):
                self.visit.close()

    def loop(self) -> None:
        tried = set()
        while self.todo:
            before = self.calibration()
            man = emit_fill.write_scripts(self.pay, self.out, self.payload, self.cfg, self.st,
                                          requested=int(self.cfg.get("fill.max_pages_per_call") or 1),
                                          lib_url=None, form="function", stub=False, render=True,
                                          only_pages=set(self.todo))
            try:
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
                for c in man["calls"]:
                    Path(c["rendered"]).unlink(missing_ok=True)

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
        if not ran:   # a fatal comes before the first write
            self.status = before
            if got.get("fatal") != "calibration-stale":
                raise Halt(str(got.get("fatal") or "ok: false"), f"page {call['pages'][0]}, nothing written")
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
        self.quiet(emit_fill.cmd_record, fill=[fill_path], verify=verify_path, payload=[str(self.payload)],
                   supersede=False, check=None, dialog=None)
        if not ran:
            raise Halt("calibration-stale", "recorded; nothing written in this call")
        return self.judge(items, {r["item"]: r["result"] for r in got["items"]},
                          {r[0]: r[1] for r in ver["items"]})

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
                self.status[iid] = ("stopped", result)
        if unknown:
            raise Halt(next(iter(unknown.values())), f"item {next(iter(unknown))}")
        return {self.page_of[i] for i in items if self.status[i][0] == "unconfirmed"}

    # ---- the report ----
    def finish(self, stopped: str = "", code: int | None = None) -> int:
        """Print totals, the items that need attention and the next step; return the exit code."""
        held = {*self.manual, *self.rat}
        kinds = Counter(s for s, _ in self.status.values())
        lines = [f"{iid} page {self.page_of[iid]}: " + (why if kind != "unconfirmed" else f"unconfirmed ({why})")
                 for iid, (kind, why) in self.status.items() if kind != "confirmed"]
        lines += [f"{r['item']} page {r['page']}: {r['reason']}, not written" for r in self.pay["refused"]]
        lines += [f"{t['item']} page {t['page']}: {t['kind']}, see "
                  + ("references/micrographs.md" if t["kind"] == "upload" else "references/write-paths.md")
                  for t in self.pay["todo"]]
        lines += [f"{n['item']} page {n['page']}: placement, see references/placement.md"
                  for n in self.pay["not_emitted"] if n["item"] in self.placements and "--exclude" in n["reason"]]
        plan_held = Counter(n["reason"] for n in self.pay["not_emitted"] if n["reason"].startswith("plan"))
        lines += [f"{n} drafted item(s) not planned: {why}" for why, n in plan_held.items()]

        waiting = sum(1 for i, p in self.page_of.items() if i not in self.status and p not in held)
        head = [f"{self.mid}: {kinds['confirmed']} of {len(self.page_of)} planned item(s) confirmed by a fresh load"
                + (f", {waiting} not reached" if waiting else "")
                + (f"; stops before page {self.pay['stop_before_page']}" if self.pay["stop_before_page"] else "")]
        if stopped:
            head.append("STOPPED: " + " ".join(stopped.split())[:300])
        if self.signals:
            head.append("save signals: " + ", ".join(f"{k} {n}" for k, n in sorted(self.signals.items(), key=str)))
        steps = []
        if stopped and code is None:
            steps.append("look the name up in references/failure-modes.md, then run the same command; "
                         "it skips confirmed pages")
        elif stopped and code == 1:
            steps.append("run nothing else in the browser; report this stop to the user "
                         "(references/failure-modes.md names the cause)")
        elif kinds["unconfirmed"]:
            steps.append("report these items as unconfirmed")
        if kinds["skipped"]:
            steps.append("ask the user about each skipped target; replacing is in references/tool-route.md")
        if self.manual:
            pages = ",".join(map(str, self.manual))
            steps.append(f"pages {pages} need manual approval: ask the user about each, then add --manual-pages {pages}")
        if self.rat:
            steps.append(f"RAT pages {','.join(map(str, self.rat))} run last: references/write-paths.md")
        if code is None:
            code = 1 if stopped or waiting or kinds["unconfirmed"] else 2 if steps or not self.page_of else 0
        if not steps and not code:
            steps.append("Check Answer if it is enabled, then the report step")
        log = self.logs / f"fill-{self.stamp}.txt"
        tail = [f"next: {s}" for s in steps] + [f"log: {log}"]
        log.write_text("\n".join([*head, *lines, *tail, "", *self.trace]), encoding="utf-8", newline="\n")
        room = MAX_OUTPUT - 40 - sum(len(s.encode()) + 1 for s in head + tail)
        shown = [s for s, used in zip(lines, itertools.accumulate(len(s.encode()) + 1 for s in lines)) if used <= room]
        if len(shown) < len(lines):
            shown.append(f"and {len(lines) - len(shown)} more in the log")
        print("\n".join(head + shown + tail))
        return code


def go(args) -> int:
    run = Run(args, config.load(args.config))
    if not run.todo:
        return run.finish()
    try:
        browser = chrome.connect(run.cfg)
    except chrome.BrowserError as e:
        if e.code in ("not-allowed", "timeout"):   # the user's answer, not a reason for another route
            return run.finish(f"{e}", 2)
        return run.finish(f"{e} Use references/tool-route.md.", 4)
    with browser:
        tab = run.tab(browser)
        if tab is None:
            return run.finish(f"no open tab shows this run. Ask the user to open {run.mod.get('source_url')}", 2)
        browser.use(tab)
        try:
            run.fill(browser)
        except chrome.BrowserError as e:
            if e.code == "save-pending":   # only the user may drop or keep what that tab holds
                return run.finish(f"{e} Ask the user to check and reload that tab, then run the same command.", 2)
            return run.finish(str(e))
        except visit.Stop as e:
            return run.finish(str(e), 1)
        except (Halt, emit_fill.Refusal) as e:
            return run.finish(str(e))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            return run.finish(f"unreadable receipt or file ({type(e).__name__})")
    return run.finish()


def main(argv=None) -> int:
    from ltcore.streams import configure_utf8
    configure_utf8()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--pages", help="e.g. 4-11 or 4,6,7; narrows the plan, never widens it")
    ap.add_argument("--exclude", nargs="*", default=[], metavar="ITEM")
    ap.add_argument("--manual-pages", help="held pages the user approved by number, e.g. 7,9")
    ap.add_argument("--approvals", help="approvals.json (default <data>/runs/<module_id>/approvals.json)")
    emit_fill._common(ap)
    args = ap.parse_args(argv)
    for name in ("module", "answers", "approvals"):
        if getattr(args, name):
            setattr(args, name, str(Path(getattr(args, name)).resolve()))
    umask = os.umask(0o077)   # answers and receipts are readable by this user only
    try:
        return go(args)
    except (emit_fill.Refusal, plan_fill.InventoryRefusal, config.ConfigError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"REFUSED: invalid input ({type(e).__name__})", file=sys.stderr)
    finally:
        os.umask(umask)
    return 3


if __name__ == "__main__":
    sys.exit(main())
