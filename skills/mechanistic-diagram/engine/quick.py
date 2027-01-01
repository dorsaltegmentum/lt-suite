#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The quick route: one text file in, one A4 figure out (SVG, PDF, PNG). Standard library only.

    python3 quick.py CASE.txt [--out DIR] [--palette NAME] [--check]

    title: Fictional enzyme X deficiency
    source: case notes                      the source of every box that names none
    [mech] MECHANISM                        a stage; stages are numbered in this order
    low: Enzyme X is low | mech key         id: text | role, then flags (key = bold)
    lev: Substrate S 48 µmol/L ↑ | inv = lab report
    low -> lev: substrate S                 -> causes, -| blocks, -x argues against, .. is needed for

quick.js lays the boxes out in a headless browser with elkjs (elk.bundled.js) and draws them.
Exit: 0 drawn; 1 drawn, a check failed; 2 errors in the text or a file in the way, nothing written;
3 no Chrome, Edge or Chromium; 4 the browser failed.
"""
import argparse
import base64
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
import _bootstrap  # noqa: E402
import style  # noqa: E402
import textrules  # noqa: E402
import themes  # noqa: E402
from casekit import PLUS_RULE, binder  # noqa: E402
from icons import ICONS  # noqa: E402

KINDS = {"->": "stim", "-|": "inh", "-x": "excl", "..": "req"}
FLAGS = ("key", *themes.FLAG_ORDER)
MIN_PT = 7
EDGE = 20    # empty px round the PNG; the PDF has its page margin
MARK = "<!-- lt-suite quick.py: change the text file and run it again -->"
BOX = re.compile(r"(\w+): *(.+?) *\| *([^|=]+?)(?: *= *(.+))?")
ARROW = re.compile(r"(\w+) *(->|-\||-x|\.\.) *(\w+)(?:: *(.+))?")
BIND = binder([*textrules.range_rules(), *textrules.unit_rules(), PLUS_RULE, (r" (?=[↑↓]|[A-Z]\b)", "\u00a0")])
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
            "microsoft-edge-stable", "chrome", "msedge")
PLACES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
          "/Applications/Chromium.app/Contents/MacOS/Chromium",
          r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
          r"Chromium\Application\chrome.exe")


class BrowserError(Exception):
    """The browser did not start, ran too long or returned no figure."""


def parse(text):
    """(case, ["line N: what is wrong and what was expected"])."""
    case, errors, boxes, pairs, source = {"title": "", "stages": [], "arrows": []}, [], {}, {}, ""

    def bad(n, message):
        errors.append(f"line {n}: {message}")
    for n, line in enumerate((raw.strip() for raw in text.splitlines()), 1):
        if not line or line[0] == "#":
            continue
        if line.startswith("title:"):
            case["title"] = line[6:].strip()
        elif line.startswith("source:"):
            source = line[7:].strip()
        elif m := re.fullmatch(r"\[(.+?)\] *(.*)", line):
            if line != "[edges]":
                case["stages"].append({"title": m[2] or m[1], "line": n, "boxes": []})
        elif m := ARROW.fullmatch(line):
            a, mark, b, label = m.groups()
            case["arrows"].append({"a": a, "b": b, "kind": KINDS[mark], "label": label or "", "line": n})
        elif m := BOX.fullmatch(line):
            nid, words, (role, *flags), own = m[1], m[2], m[3].split(), m[4]
            if role not in themes.ROLES:
                bad(n, f"role {role!r}; expected one of risk, mech, anat, sign, inv, dx, tx")
            elif wrong := [f for f in flags if f not in FLAGS]:
                bad(n, f"flag {wrong[0]!r}; expected {', '.join(FLAGS)}")
            elif set(flags) - {"key"} and not own:
                bad(n, "a flag needs its own '= reason' at the end of the line")
            elif not (own or source):
                bad(n, "no source; end the line with '= source' or put 'source: ...' above it")
            elif set(flags) - {"key"} and not source:
                bad(n, "no source: after a flag '=' gives the reason; put 'source: ...' above the box")
            if nid in boxes:
                bad(n, f"box {nid!r} is already on line {boxes[nid]['line']}")
            elif not case["stages"]:
                bad(n, "a box before the first stage; expected '[id] STAGE TITLE' above it")
            else:
                why = own if set(flags) - {"key"} else ""
                boxes[nid] = {"id": nid, "text": BIND(words), "role": role, "flags": flags, "why": BIND(why) if why else "",
                              "source": source if why else own or source, "line": n}
                case["stages"][-1]["boxes"].append(boxes[nid])
        else:
            bad(n, "expected '[id] STAGE TITLE', 'id: text | role flags = source' or 'a -> b: label' "
                   "(arrows -> -| -x ..; ids are letters, digits and _)")
    if not case["title"]:
        bad(1, "expected 'title: ...'")
    for s in case["stages"]:
        if not s["boxes"]:
            bad(s["line"], f"stage {s['title']!r} has no box")
    for e in case["arrows"]:
        a, b, n = e["a"], e["b"], e["line"]
        gone = [x for x in (a, b) if x not in boxes]
        if gone:
            bad(n, f"no box {gone[0]!r}")
        elif a == b:
            bad(n, "an arrow needs two different boxes")
        elif (a, b) in pairs:
            bad(n, f"{a} and {b} are already joined on line {pairs[a, b]}")
        elif e["kind"] == "req" and boxes[a]["role"] != "anat":
            bad(n, f"'..' starts at normal anatomy or physiology; expected role anat for {a}")
        elif e["kind"] == "excl" and boxes[b]["role"] != "dx":
            bad(n, f"'-x' ends at a diagnosis; expected role dx for {b}")
        pairs.setdefault((a, b), n)
    return case, errors


def problems(case):
    """[(line, text)]: boxes the arrows leave unexplained (references/grammar.md)."""
    into = {e["b"] for e in case["arrows"]}
    out_of = {e["a"] for e in case["arrows"]}
    found = []
    for b in (b for s in case["stages"] for b in s["boxes"]):
        if b["id"] not in into and b["role"] in ("sign", "inv", "dx"):
            found.append((b["line"], f"no arrow ends in {b['id']}; join it to its cause or delete it"))
        elif b["id"] not in into | out_of:
            found.append((b["line"], f"no arrow at {b['id']}"))
    role = {b["id"]: b["role"] for s in case["stages"] for b in s["boxes"]}
    found += [(e["line"], f"{e['b']} already points at the step it acts on; delete this arrow") for e in case["arrows"]
              if (role[e["a"]], role[e["b"]]) == ("dx", "tx") and e["b"] in out_of]
    return found


def split_hint(stages):
    """Where to cut a case that is too big: after the stage that leaves the two halves most equal."""
    if len(stages) < 2:
        return "split the case into two stages and draw each"
    sizes = [len(s["boxes"]) for s in stages]
    k = min(range(1, len(sizes)), key=lambda i: abs(sum(sizes[:i]) - sum(sizes[i:])))
    return f"split the case after stage {k} ({stages[k - 1]['title']})"


# ------------------------------------------------------------------ the pages
def _html(head, body, title):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">{head}<title>{html.escape(title)}</title>'
            f"</head><body>{body}</body></html>")


def _fonts_css():
    """The configured sans and mono faces (Noto by default) as data, so the page loads nothing."""
    css = []
    for role, weight in (("sans", 500), ("sans", 700), ("mono_bold", 700)):
        data = base64.b64encode(style.font_path(role, weight).read_bytes()).decode()
        css.append(f"@font-face{{font-family:'{style.font_family(role)}';font-weight:{weight};"
                   f"src:url(data:font/ttf;base64,{data})}}")
    return "".join(css)


def layout_page(data):
    """The page that measures, lays out and draws; the case is JSON data, never markup."""
    nonce = secrets.token_hex(16)
    head = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
            f"font-src data:; script-src 'nonce-{nonce}'\"><style>{_fonts_css()}</style>")
    for name in ("elk.bundled.js", "quick.js"):
        head += f'<script nonce="{nonce}">{(ENGINE / name).read_text(encoding="utf-8")}</script>'
    data = json.dumps(data).replace("<", "\\u003c")
    return _html(head, f'<script type="application/json" id="case">{data}</script>'
                       f'<script nonce="{nonce}">run()</script>', "layout")


def print_page(fig, title):
    """The finished SVG alone: one A4 page in print, the bare figure on screen. No script may run."""
    head = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
            f"font-src data:\"><style>{_fonts_css()}@page{{size:A4 {fig['page']};margin:10mm}}"
            "html,body{margin:0}svg{display:block;margin:0 auto}"
            f"@media print{{svg{{width:{fig['w'] * fig['scale']:.2f}pt;height:{fig['h'] * fig['scale']:.2f}pt}}}}"
            f"@media screen{{svg{{width:calc(100vw - {2 * EDGE}px);height:calc(100vh - {2 * EDGE}px);padding:{EDGE}px}}}}</style>")
    return _html(head, fig["svg"], title)


# ------------------------------------------------------------------ the browser
def find_browser():
    """Chrome, Edge or Chromium: PATH first, then the usual places on macOS and Windows; None when absent."""
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    places = [p if p[0] == "/" else os.path.join(r, p) for p in PLACES for r in (roots if p[0] != "/" else [""]) if r is not None]
    return next(filter(None, map(shutil.which, BROWSERS)), None) or next(filter(os.path.isfile, places), None)


def chrome(browser, page, folder, *flags):
    """Open one page headless in a throwaway profile with no network; returns what it printed."""
    (folder / "page.html").write_text(page, encoding="utf-8", newline="\n")
    cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
           "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={folder / 'profile'}", "--virtual-time-budget=20000"]
    if getattr(os, "geteuid", lambda: 1)() == 0:
        cmd.append("--no-sandbox")       # Chrome refuses to start as root with its sandbox on
    try:
        r = subprocess.run([*cmd, *flags, (folder / "page.html").as_uri()], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise BrowserError(str(ex)[:200]) from ex
    if r.returncode:
        raise BrowserError(f"exit {r.returncode}: {r.stderr.decode(errors='replace').strip()[-200:]}")
    return r.stdout.decode("utf-8", "replace")


def lab_colour(direction, theme):
    """The colour of an up or down arrow, moved away from the box fills until it reads on all of them."""
    dark = themes.is_dark(theme)
    L, C, hue = themes.srgb_to_oklch(theme["roles"][themes.LAB_ROLE_DARK[direction]][1] if dark
                                     else themes.accent(themes.LAB_ACCENT[direction], theme))
    fills = [theme["key_fill"], *(theme["roles"][r][0] for r in themes.ROLES)]
    while 0 < L < 1 and min(themes.contrast(themes.oklch_to_hex(L, C, hue), f) for f in fills) < 4.5:
        L += 0.02 if dark else -0.02
    return themes.oklch_to_hex(min(max(L, 0), 1), C, hue)


def draw(browser, case, theme, folder):
    """Lay the case out and draw it: {svg, w, h, page, scale, pt, crossings, hits}."""
    lab = {mark: lab_colour(d, theme) for d, mark in themes.LAB_MARK.items()}
    badge = max((theme["canvas"], theme["ink"]), key=lambda c: themes.contrast(c, theme["roles"]["tx"][1]))
    data = {**case, "mark": MARK, "theme": theme, "lab": lab, "badge": badge, "names": themes.ROLE_NAME,
            "icons": {r: ICONS[i] for r, i in themes.ROLE_ICON.items()}}
    dom = chrome(browser, layout_page(data), folder, "--dump-dom")
    m = re.search(r"<body>(\{.*\})</body>", dom, re.S)
    if not m:
        raise BrowserError("the page returned no figure")
    fig = json.loads(html.unescape(m[1]))
    if "error" in fig:
        raise BrowserError(fig["error"][:200])
    return fig


# ------------------------------------------------------------------ the command
def say(lines, limit=600):
    """Print the lines that fit in limit bytes and count the rest."""
    kept, used = [], 0
    for i, line in enumerate(lines):
        used += len(line.encode()) + 1
        if used > limit - 20:
            kept.append(f"and {len(lines) - i} more")
            break
        kept.append(line)
    print("\n".join(kept))


def main(argv=None):
    _bootstrap.configure_utf8()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("case", type=Path)
    ap.add_argument("--out", type=Path, help="folder for the three files (default: beside CASE.txt)")
    ap.add_argument("--palette", help="a palette id (default: style.print_palette)")
    ap.add_argument("--check", action="store_true", help="lay out and report; write nothing")
    args = ap.parse_args(argv)
    out = (args.out or args.case.parent).resolve()
    files = {ext: out / f"{args.case.stem}.{ext}" for ext in ("pdf", "png", "svg")}   # the marked file last
    try:
        case, errors = parse(args.case.read_text(encoding="utf-8").removeprefix("\ufeff"))
        theme = themes.THEMES[args.palette or themes.print_palette()]
        ours = files["svg"].is_file() and MARK in files["svg"].read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError, style.StyleError) as ex:
        case, errors, ours = None, [str(ex)], False
    if case and (taken := [p for p in files.values() if p.exists() and not ours and not args.check]):
        errors.append(f"{taken[0]} exists and is not from this command; name another folder with --out")
    if errors:
        say(errors)
        return 2
    browser = find_browser()
    if not browser:
        print("No Chrome, Edge or Chromium found. Install one, or use references/full-route.md, which needs none.")
        return 3
    try:
        with tempfile.TemporaryDirectory(prefix="lt-quick-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp)
            fig = draw(browser, case, theme, tmp)
            if not args.check:
                chrome(browser, print_page(fig, case["title"]), tmp, f"--print-to-pdf={tmp / 'fig.pdf'}", "--no-pdf-header-footer",
                       f"--screenshot={tmp / 'fig.png'}", f"--window-size={fig['w'] + 2 * EDGE:.0f},{fig['h'] + 2 * EDGE:.0f}",
                       "--force-device-scale-factor=2")
                (tmp / "fig.svg").write_text(fig["svg"], encoding="utf-8", newline="\n")
                if not all((tmp / f"fig.{ext}").is_file() for ext in files):
                    raise BrowserError("the browser wrote no PDF or PNG")
                out.mkdir(parents=True, exist_ok=True)
                for ext, path in files.items():
                    shutil.copyfile(tmp / f"fig.{ext}", path)
    except BrowserError as ex:
        print(f"The browser failed ({browser}): {ex}")
        return 4
    except OSError as ex:
        print(f"{ex.filename or out}: {ex.strerror or ex}. Close the file, or name another folder with --out.")
        return 2
    found = [f"line {n}: {text}" for n, text in sorted(problems(case) + [tuple(h) for h in fig["hits"]])]
    if round(fig["pt"], 1) < MIN_PT:
        found.insert(0, f"the text is under {MIN_PT} pt: shorten the longest chain and its labels, or {split_hint(case['stages'])}")
    say([*([] if args.check else [f"wrote {files['svg']}, .pdf, .png"]),
         f"smallest text {fig['pt']:.1f} pt on A4 {fig['page']}, {fig['crossings']} crossings", *found])
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
