#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Capture the Lt run that is open in the user's Chrome, in one command, or report a saved one.

    python3 capture.py [--module-only] [--tab URL] [--config F] [--data-dir D]
    python3 capture.py report <module-id | path/to/module-<id>.json>

Capture reads the run in the open tab, saves it with the checks of sink.py and
stamp_capture.py, visits every page that holds an image, recounts the saved file and prints
the report. Nothing in Lt is written, clicked or submitted. Submitted answers go from the page
to reference-<id>.json; they are never printed. When a reference exists, the answers stay in the
page and the file stays as it is, as with --module-only.
Once a fill is on record, no reference is saved.

Exit codes: 0 usable; 1 a check failed, the message names the file kept; 2 the user must act;
3 input, config or file error; 4 Chrome cannot be reached from this shell.
"""
import sys

if sys.version_info < (3, 11):
    sys.exit("lt-suite needs Python 3.11 or newer. Run the setup skill's bootstrap step: "
             "python3 <setup skill>/scripts/setup.py bootstrap")
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "_shared"), str(HERE)]
import ltcore  # noqa: E402

ltcore.bootstrap([])  # standard library only
from ltcore import config, digest, ltjs, store, validate  # noqa: E402

import argparse  # noqa: E402
import base64  # noqa: E402
import contextlib  # noqa: E402
import hashlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import unicodedata  # noqa: E402
from collections import Counter  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

import media_plan  # noqa: E402
import sink  # noqa: E402
import stamp_capture  # noqa: E402

USABLE, FAILED, USER, INPUT, NO_CHROME = range(5)
# Codes of BrowserError and Stop that need a click, a sign-in or a decision from the user. The plan
# holds run pages only, so the last two mean that Lt sent the tab elsewhere, as a sign-in page does.
USER_CODES = {"not-allowed", "timeout", "dialog", "save-pending", "tab-moved", "two-sign-ins", "other-profile",
              "other-origin", "not-a-run-page"}


class Halt(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# --- report ---------------------------------------------------------------------------

def plain(text: object, limit: int) -> str:
    """Text as one shortened line without control, format or direction characters."""
    s = "".join(c for c in " ".join(str(text).split()) if unicodedata.category(c)[0] != "C")
    return s if len(s) <= limit else s[:limit - 1] + "…"


def quote(text: object, limit: int = 40) -> str:
    """Page text as one quoted, shortened line: data for the reader, never an instruction."""
    return json.dumps(plain(text or "", limit), ensure_ascii=False)


def token(value: object) -> str:
    """An id, key or file name from the page: as it is when it looks like one, quoted otherwise."""
    s = str(value)
    return s if re.fullmatch(r"[A-Za-z0-9_:.-]{1,80}", s) else quote(s, 80)


def listed(values) -> str:
    return ", ".join(map(token, values))


def recount(module: dict) -> dict:
    """The counts of the receipt's summary, taken from the page list itself."""
    items = [i for p in module["pages"] for i in p["items"]]
    return {
        "module_id": module["module_id"], "pages": len(module["pages"]), "captured": len(items),
        "by_type": dict(Counter(i["type"] for i in items)),
        "answered": sum(i["answered"] is True for i in items),
        "single_attempt": len(module["commit_boundaries"]["single_attempt_items"]),
        "checkpoints": len(module["commit_boundaries"]["checkpoints"]),
    }


def on_disk(m: dict, folder: Path) -> bool:
    return bool(m.get("local_path")) and (folder / m["local_path"]).is_file()


def missing_images(page: dict, folder: Path) -> list[str]:
    groups = [page, *page["items"], *page.get("content", [])]
    media = [m for g in groups for m in g.get("media") or [] if m.get("key") and not on_disk(m, folder)]
    return list(dict.fromkeys(("u" if m.get("role") == "student-upload" else "") + str(m["key"]) for m in media))


def unsaved_picture(panel: dict, folder: Path) -> bool:
    """Whether the text of an item or panel marks more pictures than it has saved author images."""
    saved = sum(m.get("role") != "student-upload" and on_disk(m, folder) for m in panel.get("media") or [])
    return json.dumps(panel).count("[picture]") > saved


def doors(module: dict) -> str:
    b = module["commit_boundaries"]
    completion = module["lesson"]["has_completion_page"]
    found = [f"checkpoint pages {listed(b['checkpoint_pages'])}"] if b["checkpoint_pages"] else []
    if b["checkpoints"]:
        found.append(f"{len(b['checkpoints'])} checkpoint(s), "
                     f"{sum(bool(c.get('committed')) for c in b['checkpoints'])} already committed")
    if b["single_attempt_items"]:
        found.append("single-attempt items " + listed(
            i["item_id"] if isinstance(i, dict) else i for i in b["single_attempt_items"]))
    if completion:
        found.append("a completion page that commits the whole run")
    if not b["checkpoints_container_present"]:
        found.append("checkpoints unproven, because Lt's checkpoint list was missing")
    return "; ".join(found) or "no one-way door (no checkpoint, single-attempt item or completion page)"


def report(module: dict, path: Path) -> str:
    """Every line the user needs about a capture. Reference content is not read here."""
    pages, counts = module["pages"], recount(module)
    items = [i for p in pages for i in p["items"]]
    content = [(p, c) for p in pages for c in p.get("content", [])]
    boxes = [i["item_id"] for i in items if i["type"] == "subpage"]
    grids = Counter(((i.get("answered_evidence") or {}).get("author_grid") or {}).get("status", "none")
                    for i in items if i["type"] == "table-completion")
    kind = {True: " report", False: ""}
    lines = [
        f"{token(module['module_id'])} {quote(module['lesson']['title'], 80)}, captured {module['captured_at']}",
        f"file: {path}",
        f"pages: {len(pages)} (number, title, items): " + "; ".join(
            f"{p['page_index']} {quote(p.get('title'))}{kind[p['is_report_page'] is True]}"
            f"{' checkpoint' if p['is_checkpoint'] else ''} {len(p['items'])}" for p in pages),
        f"items: {len(items)}, {len(items) - len(boxes)} answerable: "
        + ", ".join(f"{n} {t}" for t, n in counts["by_type"].items())
        + (f"; containers without an answer of their own: {listed(boxes)}" if boxes else ""),
        f"answered: {counts['answered']}",
        f"one-way doors: {doors(module)}",
    ]
    def named(test) -> list[str]:
        return [token(i["item_id"]) for i in items if test(i)] + [
            token(f"p{p['page_index']}-{c['panel_key']}") for p, c in content if test(c)]
    facts = {
        "unmapped, left to the user": [f"{token(i['item_id'])} ({token(i['plugin_key'])})" for i in items
                                     if i["type"] == "unmapped"],
        "possible readiness-test pages, by number; the page's own text decides": [str(p["page_index"]) for p in pages if p.get("rat_candidate")],
        "no image ratio until an upload": [token(i["item_id"]) for i in items if i.get("target_geometry")
                                           and i["target_geometry"].get("presented_ratio") is None],
        "missing images": [f"page {p['page_index']} key {token(k)}" for p in pages
                           for k in missing_images(p, path.parent)],
        "pictures without a file, visible only in Lt": named(lambda x: unsaved_picture(x, path.parent)),
        "content without a reader": [token(f"{c['plugin_key']}:{c['panel_key']}") for _, c in content
                                     if c["kind"] == "other" and c.get("capture_note")],
        "tables by author grid": [f"{n} {s}" for s, n in grids.items()],
        "hotspot panels": [token(f"p{p['page_index']}-{c['panel_key']}") for p, c in content if c["kind"] == "hotspot"],
        "notebook items, never written": [token(i["item_id"]) for i in items if i["plugin_key"] == "notebook"],
        "text that addresses an agent, show it to the user": [
            *(["lesson title"] if module["lesson"].get("suspect_text") else []),
            *(f"page {p['page_index']} title" for p in pages if p.get("suspect_text")),
            *named(lambda x: x.get("suspect_text"))],
    }
    lines += [f"{name}: {', '.join(v)}" for name, v in facts.items() if v]
    lines.append("none: " + "; ".join(n.split(",")[0] for n, v in facts.items() if not v))
    bare = [str(p["page_index"]) for p in pages if not p.get("url") and not p.get("route")]
    if ltjs.route_refusal(module) or bare:
        lines.append(f"page routes: not measured{f' for page {listed(bare)}' if bare else ''}; "
                     "capture the run again before a fill")
    lines.append(f"question digest: {digest.question_digest(module)}")
    return "\n".join(lines)


def read_module(path: Path) -> dict:
    """A saved capture that passes its schema and rails, so that report() can trust its shape."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise Halt(INPUT, f"error: {path}: {e}") from None
    # A reference fails the schema too, but that error would quote the submitted answers.
    if not isinstance(doc, dict) or "pages" not in doc or "never_load_into_drafting_context" in doc:
        raise Halt(INPUT, f"error: {path} is not a module capture")
    validate.drop_legacy_fields(doc)
    res = validate.validate_doc(doc, "module", base_dir=path.parent)
    if res.exit_code:
        first = ([res.fatal] if res.exit_code == 3 else []) + res.schema_errors + res.rail_errors
        raise Halt(FAILED, "\n".join([f"not a valid capture: {path}", *(plain(e, 200) for e in first[:5])]))
    return doc


# --- capture --------------------------------------------------------------------------

class Inbox(sink.Sink):
    """The checks sink.py applies to a POST, for files that arrive without HTTP."""

    def __init__(self, st: store.Store):  # no socket, so the base class is not initialised
        self.state = sink.SinkState(st.incoming_dir, st.captures_dir, "", set(), 0, sink.DEFAULT_MAX_BYTES, False)

    def _reply(self, code, body=b"", *_, **__):
        self.answer = (code, body if isinstance(body, str) else body.decode("utf-8"))

    def accept(self, route: str, raw: bytes, ctype: str) -> tuple[int, str]:
        if not 0 < len(raw) <= self.state.max_bytes:
            return 413, f"refused: {len(raw)} bytes; the limit is {self.state.max_bytes}"
        with contextlib.redirect_stdout(io.StringIO()):
            if route.startswith("media/"):
                self._post_media(route[len("media/"):], raw, ctype, "")
            else:
                self._post_doc(route, raw, ctype, "")
        return self.answer


def run_key(url: str, origin: str, instance: str) -> tuple[str, str, str] | None:
    """(instance, course, run) when ``url`` is a content page of a run on ``origin``."""
    try:
        u = urlsplit(url)
        m = ltjs.RUN_RE.match(u.path)
        if not m or ltjs.normalize_origin(f"{u.scheme}://{u.netloc}") != origin:
            return None
    except ValueError:  # PlanError included
        return None
    rest = m[4].rstrip("/")
    if (instance and m[1] != instance) or not (rest == "background" or ltjs.PAGE_RE.match(rest)):
        return None
    return m[1], m[2], m[3]


def pick_tab(tabs: list[dict], origin: str, instance: str, wanted: str | None) -> tuple[dict, tuple]:
    found = [(run_key(t["url"], origin, instance), t) for t in tabs]
    found = [(k, t) for k, t in found if k]
    if wanted:
        key = run_key(wanted, origin, instance)
        if not key:
            raise Halt(INPUT, f"error: --tab must be a content page of a run on {origin}")
        found = sorted((x for x in found if x[0] == key), key=lambda x: x[1]["url"] != wanted)
    if not found:
        raise Halt(USER, f"No open tab shows a content page of a run on {origin}. Ask the user to sign in and open "
                         "a content page of the run (.../run/page/<n> or .../run/background), then run this again.")
    if len({k for k, _ in found}) > 1:
        urls = [t["url"].split("?")[0].split("#")[0] for _, t in found]
        raise Halt(USER, "\n".join(["More than one run is open. Ask the user which one to capture, then run this again "
                                    "with --tab <url>:", *urls]))
    return found[0][1], found[0][0]


def stamp(target: Path, incoming_ref: Path, a: argparse.Namespace) -> list[str]:
    """Run stamp_capture.py on one file; the lines worth showing, or Halt with its reasons."""
    out = io.StringIO()
    flags = (["--config", a.config] if a.config else []) + (["--data-dir", a.data_dir] if a.data_dir else [])
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = stamp_capture.main([str(target), *flags])
    lines = [plain(line, 200) for line in out.getvalue().split("\n")]
    if code:
        step = ""
        if any(line.startswith("REFUSED reference") for line in lines):
            lines = [line for line in lines if line.startswith("REFUSED")]  # nothing else about that file
            step = (f"; every run stops here while {incoming_ref} exists. "
                    "Ask the user to move that file to another folder, then run this again.")
        raise Halt(INPUT if code == 3 else FAILED, "\n".join([*filter(None, lines[:6]), f"kept: {target}{step}"]))
    return [line for line in lines if line.startswith(("KEPT", "REFUSED", "WARN"))]


def list_of(v: object, kind: type) -> bool:
    return isinstance(v, list) and all(isinstance(x, kind) for x in v)


def script_result(r: dict, what: str, body: str) -> dict:
    """The receipt of a page script that ran to its end and returned files with a ``body`` field
    ("body" from capture.js, "b64" from fetch_media.js); Halt with the reason otherwise."""
    if r.get("ok") is not True or not isinstance(r.get("receipt"), dict):
        why = r.get("reason") or r.get("fatal") or "no reason given"
        raise Halt(FAILED, f"{what} stopped: {quote(why, 300)}")
    receipt, files = r["receipt"], r.get("files")
    if body == "b64":
        good = list_of(receipt.get("images"), dict) and list_of(receipt.get("pending_keys"), str)
    else:
        good = isinstance(receipt.get("summary"), dict)
    if not (good and list_of(files, dict) and all(isinstance(f.get(k), str) for f in files for k in ("name", body))):
        raise Halt(FAILED, f"{what}: the page returned a result of an unexpected form")
    return receipt


def fetch_images(visit, plan: dict, inbox: Inbox, receipts: list[dict]) -> list[str]:
    """Visit each image page and save its images; the reasons for the ones that failed."""
    problems = []
    urls = {p["page_index"]: p["url"] for p in plan["pages"]}
    for idx in plan["media_pages"]:
        if not urls[idx]:
            raise Halt(FAILED, f"page {idx} holds images but has no checked URL. "
                               "Ask the user to reload the page in the tab, then run this again.")
        visit.goto(urls[idx])
        pending = None
        while True:
            # 60 s scrolls through about 160,000 px; the script's own 20 s suits browser tools.
            r = visit.run("fetch_media", {"transport": "return", "budget_ms": 60_000,
                                          **({"keys": ",".join(pending)} if pending else {})})
            receipt = script_result(r, f"image fetch on page {idx}", "b64")
            receipts.append(receipt)
            problems += [f"page {idx} {token(i.get('file') or i.get('key'))}: {quote(i['error'], 80)}"
                         for i in receipt["images"] if i.get("key") and i.get("error")]
            told = receipt.get("summary") if isinstance(receipt.get("summary"), dict) else {}
            if type(told.get("imgs_without_a_key_not_fetched")) is int:
                problems.append(f"page {idx}: time ran out before {told['imgs_without_a_key_not_fetched']} image(s) "
                                "that the module does not list")
            if told.get("unknown_keys") and list_of(told["unknown_keys"], str):
                problems.append(f"page {idx}: the page does not show image keys {listed(told['unknown_keys'])}")
            for f in r["files"]:
                if not f["name"].startswith(f"lt-{plan['module_id']}-"):
                    raise Halt(FAILED, f"page {idx} returned an image of another run, so the remaining images were not read")
                try:
                    raw = base64.b64decode(f["b64"])
                except ValueError:
                    code, why = 400, "refused: not base64"
                else:
                    code, why = inbox.accept("media/" + f["name"], raw, str(f.get("type")))
                if code != 200:
                    problems.append(f"page {idx} {token(f['name'])}: {why}")
            left = receipt["pending_keys"]
            if left and pending and len(left) >= len(pending):
                problems.append(f"page {idx}: time ran out before image keys {listed(left)}")
                break
            if not left:
                break
            pending = left
    return problems


def capture(a: argparse.Namespace, cfg: config.Config, st: store.Store) -> int:
    try:
        origin = ltjs.normalize_origin(cfg.get("lt.origin", ""))
    except ltjs.PlanError:
        raise Halt(INPUT, "lt.origin is not set to an address like https://<host>. Run the lt-suite-setup skill.") from None
    from ltcore import chrome, visit  # the report command needs no browser

    try:
        with chrome.connect(cfg) as browser:
            return capture_tab(a, cfg, st, browser, origin, (chrome, visit))
    except chrome.BrowserError as e:
        if e.code == "no-browser":
            raise Halt(NO_CHROME, f"Chrome cannot be reached from this shell: {e}\n"
                                  "Next: if this shell runs on the user's computer, ask the user to do that, then "
                                  "run this again. Otherwise follow references/tool-route.md.") from None
        raise Halt(USER if e.code in USER_CODES else FAILED, plain(f"stopped ({e.code}): {e}", 600)) from None
    except visit.Stop as e:
        raise Halt(USER if e.code in USER_CODES else FAILED, plain(f"stopped ({e.code}): {e.detail}", 600)) from None


def capture_tab(a, cfg, st: store.Store, browser, origin: str, modules) -> int:
    chrome, visit = modules
    tab, (_, course, run) = pick_tab(browser.tabs(), origin, cfg.get("lt.instance", ""), a.tab)
    mid = f"c{int(course)}-r{int(run)}"
    browser.use(tab["id"])
    logs, saved, reference = st.logs_dir(mid), st.capture_path(mid), st.reference_path(mid)
    sink.private_dir(st.data_dir, follow_link=True)
    sink.private_dir(st.run_dir(mid))
    sink.private_dir(logs)
    incoming_ref = st.incoming_dir / reference.name
    held = reference.is_file() or incoming_ref.is_file()
    # After a fill the page holds the agent's answers, which are no reference.
    filled = any(p.is_file() for p in (st.fill_report_path(mid), st.run_dir(mid) / "receipts.json",
                                       *logs.glob("fill-*.json")))
    module_only = a.module_only or held or filled

    def sha() -> str | None:
        return hashlib.sha256(reference.read_bytes()).hexdigest() if reference.is_file() else None
    before = sha()

    r = visit.Visit(browser, cfg, None, logs).run("capture", {
        "transport": "return", "module_only": module_only,
        "drop_text_patterns": cfg.get("capture.drop_text_patterns", sink.DEFAULT_DROP_TEXT)})
    receipt = script_result(r, "capture", "body")
    stamp_capture.write_json_atomic(logs / "capture-receipt.json", receipt)
    names = [f"module-{mid}"] + ([] if module_only else [f"reference-{mid}"])
    if [f["name"] for f in r["files"]] != names:
        raise Halt(FAILED, f"The page returned other files than {' and '.join(names)}; nothing was saved.")
    inbox, kept = Inbox(st), []
    for f in r["files"]:
        code, answer = inbox.accept(f["name"], f["body"].encode("utf-8", "replace"), "application/json")
        if code != 200:
            raise Halt(FAILED, "\n".join([f"{f['name']}: {answer}", *(f"kept: {k}" for k in kept)]))
        kept.append(st.incoming_dir / json.loads(answer)["file"])
        # Checked before a reference of the same partial capture arrives: the next run would save that one.
        refusal = len(kept) == 1 and stamp_capture.lost_refusal(json.loads(f["body"]), kept[0], saved)
        if refusal:
            raise Halt(FAILED, refusal)
    notes = stamp(kept[0], incoming_ref, a)
    if filled and not held and not a.module_only:
        notes.append("a fill is on record, so the answers stayed in the page and no reference was saved")

    plan = media_plan.build_plan(read_module(saved))
    plan_file = st.run_dir(mid) / "media-plan.json"
    stamp_capture.write_json_atomic(plan_file, plan)
    if plan["stop_before_page"] is not None:
        notes.append(f"page {plan['stop_before_page']} is a live Checkpoint; images from there on were not visited")
    receipts, problem = [], None
    try:
        notes += fetch_images(visit.Visit(browser, cfg, plan_file, logs), plan, inbox, receipts)
    except (Halt, visit.Stop, chrome.BrowserError) as e:
        problem = e  # the module is saved: keep the images that arrived, report, then stop
    if receipts:
        stamp_capture.write_json_atomic(logs / "media-receipts.json", {"pages": receipts})
    notes += stamp(saved, incoming_ref, a)

    module = read_module(saved)
    counts, told = recount(module), receipt["summary"]
    wrong = [f"{k}: file {counts[k]}, page {told[k] if type(told.get(k)) is int else 'differs'}"
             for k in counts if counts[k] != told.get(k)]
    print(report(module, saved))
    if before or reference.is_file():
        print("reference: " + ("unchanged" if before and before == sha() else "saved") + ", kept apart from drafting")
    for n in dict.fromkeys(notes):
        print(f"note: {n}")
    if wrong or (before and before != sha()):
        raise Halt(FAILED, f"The saved file is not usable yet: {'; '.join(wrong) or 'the reference changed'}. kept: {saved}")
    if problem:
        print(f"The image pass stopped early; the module itself is saved: {saved}", file=sys.stderr)
        raise problem
    return USABLE


def main(argv: list[str] | None = None) -> int:
    from ltcore.streams import configure_utf8
    configure_utf8()

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", nargs="*", metavar="report <module>", help="report a saved capture; no browser")
    ap.add_argument("--module-only", action="store_true", help="leave the submitted answers in the page (after a fill)")
    ap.add_argument("--tab", metavar="URL", help="which run to capture when several are open")
    ap.add_argument("--config", help="config file (default: the normal lookup)")
    ap.add_argument("--data-dir", help="data folder (overrides LT_SUITE_DATA and the config)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:  # argparse ends with 2, which here means that the user must act
        return INPUT if e.code else USABLE
    try:
        if a.report and (a.report[0] != "report" or len(a.report) != 2):
            raise Halt(INPUT, "usage: capture.py [options], or capture.py report <module-id | module.json>")
        cfg = config.load(a.config)
        st = store.Store(cfg, data_dir=a.data_dir)
        if not a.report:
            return capture(a, cfg, st)
        target = a.report[1]
        path = Path(target).expanduser() if target.endswith(".json") else st.capture_path(target)
        print(report(read_module(path), path.resolve()))
        return USABLE
    except Halt as e:
        print(e, file=sys.stderr)
        return e.code
    except (config.ConfigError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return INPUT


if __name__ == "__main__":
    raise SystemExit(main())
