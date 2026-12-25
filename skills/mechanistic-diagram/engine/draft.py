#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Expand a text spec of about 1 KB into a case folder, then place its boxes with autoplace.py.

    python3 draft.py --pattern cascade > case.spec      # cascade, comparison, timeline
    python3 draft.py <case.spec> --check                # list every error with its line number
    python3 draft.py <case.spec> <case_dir>             # case.json, content.py, artifact_content.py, layout.py

Spec lines (a line starting with # is a comment):

    title: Fictional enzyme X deficiency                header: title, and optionally subtitle, slug, eyebrow,
                                                        aria, lede, caption, group, members (comma separated)
    [cause] CAUSE · from birth                          a stage: its id and title; its boxes follow
    rf_gene: Two faulty copies of gene XA | risk | n    id: label | role | source key(s)
    [treatments] TREATMENT                              a stage whose boxes have the role tx when none is given
    [edges]
    rf_gene -> m_low: lowers                            causes (the verb is optional and is drawn on the arrow)
    tx_enz -| m_build: blocks                           inhibits
    i_assay -x x_diet                                   argues against
    an_clear .. m_low                                   depends on normal anatomy or physiology
    [notes]
    cause: Both copies must be faulty.                  one line under a stage's title on the page
    [sources]
    n: Case notes | sources/case-notes.md               key: label, and optionally a file in the case folder

Roles: risk mech anat sign inv dx tx. Words after the role: key (bold), exam (a sign found on examination),
pitfall, urgent, high_yield. "48 µmol/L (normal 2–10)" in an inv label also becomes a lab range.

The spec is data: it is parsed line by line and written out as JSON or Python literals, never evaluated.
"""
import argparse, html, json, pathlib, re, sys

import _bootstrap  # noqa: F401  (engine and shared core on sys.path)
import themes

HEADER = ("title", "subtitle", "slug", "eyebrow", "aria", "lede", "caption", "group", "members")
SECTIONS = ("edges", "notes", "sources")
ARROWS = {"->": "stim", "-|": "inh", "-x": "excl", "..": "req"}
FLAGS = ("pitfall", "urgent", "high_yield")
WORDS = ("key", "exam") + FLAGS
ID = re.compile(r"[a-z][a-z0-9_]*")
EDGE = re.compile(r"(\S+)\s+(->|-\||-x|\.\.)\s+([^\s:]+)\s*(?::\s*(.*))?")
LAB = re.compile(r"(\d+(?:\.\d+)?) (\S+) \(normal (\d+(?:\.\d+)?)[–-](\d+(?:\.\d+)?)\)")
MAX_BYTES = 64_000

_END = """[sources]
s: Invented example; replace every line"""
PATTERNS = {
    "cascade": """title: Fictional enzyme X deficiency
[cause] CAUSE
gene: Two faulty copies of gene XA | risk | s
[mech] MECHANISM
low: Enzyme X activity falls | mech key | s
build: Substrate S builds up in muscle | mech key | s
[find] FINDINGS
tired: Tiredness after light exercise | sign | s
level: Blood substrate S 48 µmol/L (normal 2–10) | inv | s
[treatments] TREATMENT
enz: Enzyme X replacement | tx | s
[edges]
gene -> low
low -> build
build -> tired
build -> level
enz -| build
""",
    "comparison": """title: Fictional disease A and disease B compared
[a] DISEASE A
a_cause: Receptor A is missing | risk | s
a_step: Signal A stops | mech key | s
a_sign: Slow pulse | sign exam | s
[b] DISEASE B
b_cause: Receptor B is always on | risk | s
b_step: Signal B never stops | mech key | s
b_sign: Fast pulse | sign exam | s
[edges]
a_cause -> a_step
a_step -> a_sign
b_cause -> b_step
b_step -> b_sign
""",
    "timeline": """title: Fictional infection Q over ten days
[early] DAY 0
enter: Microbe Q enters the skin | risk | s
[mid] DAYS 1 TO 3
grow: Microbe Q multiplies | mech key | s
fever: Fever of 39 °C | sign exam | s
[late] DAYS 4 TO 10
immune: Antibody clears microbe Q | mech key | s
well: Fever settles | sign | s
[edges]
enter -> grow
grow -> fever
grow -> immune
immune -> well
""",
}


class SpecError(Exception):
    """Every error in a spec, one "line N: message" per entry of .errors."""

    def __init__(self, errors):
        self.errors = [f"line {n}: {m}" for n, m in sorted(errors)]
        super().__init__("\n".join(self.errors))


def parse(text):
    """The spec as a dict; raises SpecError listing every error."""
    errors, meta, stages, nodes, edges, notes, sources = [], {}, {}, {}, [], {}, {}
    section, seen, last = None, set(), 1

    def bad(n, msg):
        errors.append((n, msg))

    def claim(n, what, key):
        if (what, key) in seen:
            bad(n, f"{what} {key!r} is given twice")
            return False
        seen.add((what, key))
        return True

    for n, raw in enumerate(text.lstrip("\ufeff").split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        last = n
        if any(ord(ch) < 32 and ch != "\t" for ch in line):
            bad(n, "control character in the line")
            continue
        if "TODO" in line:
            bad(n, "replace the TODO placeholder")
        if line.startswith("["):
            m = re.fullmatch(r"\[([^\]]*)\]\s*(.*)", line)
            if not m or not ID.fullmatch(m[1]):
                bad(n, "a section is [id] TITLE; the id has lower-case letters, digits and _")
                section = "?"
                continue
            section = m[1]
            if claim(n, "section", section) and section not in SECTIONS:
                if not m[2]:
                    bad(n, f"stage [{section}] needs a title after the bracket")
                stages[section] = (n, m[2])
            continue
        if section == "?":
            continue
        if section == "edges":
            m = EDGE.fullmatch(line)
            if not m:
                bad(n, "an edge is: a -> b, a -| b, a -x b or a .. b, then optionally ': verb'")
            elif claim(n, "edge", f"{m[1]} to {m[3]}"):
                edges.append((n, m[1], m[3], ARROWS[m[2]], m[4] or None))
            continue
        key, _colon, value = (x.strip() for x in line.partition(":"))
        if not value:
            bad(n, "expected 'name: value'")
            continue
        if section is None:
            if key not in HEADER:
                bad(n, f"unknown header field {key!r}; use one of {', '.join(HEADER)}")
            elif claim(n, "header field", key):
                meta[key] = (n, value)
            continue
        if not ID.fullmatch(key):
            bad(n, f"id {key!r} must have lower-case letters, digits and _, starting with a letter")
            continue
        parts = [p.strip() for p in value.split("|")]
        if section == "notes":
            if claim(n, "note", key):
                notes[key] = (n, value)
        elif section == "sources":
            if len(parts) > 2 or not all(parts):
                bad(n, "a source is key: label, then optionally | path")
            elif claim(n, "source", key):
                sources[key] = (n, *parts)
        elif claim(n, "box", key):
            words = parts[1].split() if len(parts) > 1 else []
            if section == "treatments" and not words:
                words = ["tx"]
            if len(parts) != 3 or not all(parts[::2]):
                bad(n, f"box {key!r} needs: label | role | source")
            if not words or words[0] not in themes.ROLES:
                bad(n, f"box {key!r}: the role must be one of {', '.join(themes.ROLES)}")
            for w in words[1:]:
                if w not in WORDS:
                    bad(n, f"box {key!r}: unknown word {w!r} after the role; use {', '.join(WORDS)}")
            nodes[key] = dict(line=n, label=parts[0], role=words[0] if words else "", words=words[1:], stage=section,
                              sources=[s.strip() for s in parts[2].split(",")] if len(parts) > 2 and parts[2] else [])

    if "title" not in meta:
        bad(1, "no title: line")
    if "slug" in meta and not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", meta["slug"][1]):
        bad(meta["slug"][0], "slug must have lower-case letters, digits, dots and hyphens")
    if not nodes:
        bad(last, "no boxes; put 'id: label | role | source' under a [stage] line")
    for sid, (n, _t) in stages.items():
        if not any(nd["stage"] == sid for nd in nodes.values()):
            bad(n, f"stage [{sid}] has no boxes")
    joined = set()
    for n, a, b, _k, _v in edges:
        for end in (a, b):
            if end not in nodes:
                bad(n, f"no box {end!r}")
        if a == b:
            bad(n, f"{a!r} points at itself")
        joined |= {a, b}
    for nid, nd in nodes.items():
        if nid not in joined:
            bad(nd["line"], f"box {nid!r} has no arrow")
        for s in nd["sources"]:
            if s not in sources:
                bad(nd["line"], f"box {nid!r}: source {s!r} is not under [sources]")
    for sid, (n, _t) in notes.items():
        if sid not in stages:
            bad(n, f"note for {sid!r}, which is not a stage")
    for n, _label, *path in sources.values():
        if path and (path[0].startswith(("/", "\\")) or ":" in path[0] or ".." in re.split(r"[/\\]", path[0])):
            bad(n, "a source path must stay inside the case folder")
    if errors:
        raise SpecError(errors)
    return dict(meta={k: v for k, (_n, v) in meta.items()}, nodes=nodes, edges=[e[1:] for e in edges],
                stages={k: v for k, (_n, v) in stages.items()}, notes={k: v for k, (_n, v) in notes.items()},
                sources={k: v[1:] for k, v in sources.items()})


def expand(spec):
    """{file name: text} for case.json, content.py and artifact_content.py."""
    meta, nodes, title = spec["meta"], spec["nodes"], spec["meta"]["title"]
    slug = meta.get("slug") or re.sub(r"[^a-z0-9]+", "-", title.lower())[:60].strip("-") or "case"
    chain = [nd["label"] for nd in nodes.values() if "key" in nd["words"]] or [nd["label"] for nd in nodes.values()][:3]
    summary = f"{title}: " + "; ".join(chain) + "."
    case = {"slug": slug, "title": title, "aria_label": meta.get("aria", summary), "diagram_name": title}
    case.update({k: meta[k] for k in ("subtitle", "group") if k in meta})
    if "members" in meta:
        case["members"] = [m.strip() for m in meta["members"].split(",") if m.strip()]
    files = [{"label": v[0], "path": v[1]} for v in spec["sources"].values() if len(v) > 1]
    if files:
        case["sources"] = files

    out = ['"""Diagram content written by engine/draft.py from a text spec."""',
           "from casekit import NBSP, UNIT_RULE, PLUS_RULE, Content", "", "CLUSTERS = {"]
    out += [f"    {k!r}: {v!r}," for k, v in spec["stages"].items()]
    out += ["}", '_BIND = [UNIT_RULE, PLUS_RULE, (r"(\\d) %", r"\\1" + NBSP + "%")]', "ITALIC = ()",
            "C = Content(bind_rules=_BIND)", "NODES, EDGES = C.nodes, C.edges", "n, e = C.n, C.e", ""]
    for nid, nd in nodes.items():
        extra = ", bold=True" if "key" in nd["words"] else ""
        flags = tuple(w for w in nd["words"] if w in FLAGS)
        if flags:
            extra += f", flags={flags!r}"
        lab = LAB.search(nd["label"]) if nd["role"] == "inv" else None
        if lab:
            num = [float(x) if "." in x else int(x) for x in (lab[1], lab[3], lab[4])]
            extra += f", lab={[dict(value=num[0], lo=num[1], hi=num[2], unit=lab[2], at=lab[1])]!r}"
        out.append(f"n({nid!r}, {nd['role']!r}, {nd['label']!r}, {nd['stage']!r}{extra})")
    out += [""] + [f"e({a!r}, {b!r}, {k!r}" + (f", {v!r})" if v else ")") for a, b, k, v in spec["edges"]]
    out += ["", "# the source of each box, as labelled in the spec", "NODE_SOURCES = {"]
    out += [f"    {nid!r}: {[spec['sources'][s][0] for s in nd['sources']]!r}," for nid, nd in nodes.items()] + ["}"]

    why = {}
    for a, b, kind, _v in spec["edges"]:
        if kind == "stim":
            why.setdefault(b, nodes[a]["label"])
    found = [("Investigation" if nd["role"] == "inv" else "Examination" if "exam" in nd["words"] else "History",
              nd["label"], why[nid]) for nid, nd in nodes.items() if nd["role"] in ("sign", "inv") and nid in why]
    from new_case import settings
    eyebrow = settings()[1]
    page = {"OUT_NAME": slug + ".html", "PAGE_TITLE": title,
            "EYEBROW": meta.get("eyebrow") or (eyebrow if "{n}" not in eyebrow else "") or "Mechanism diagram",
            "HEADING": title,
            "LEDE": html.escape(meta.get("lede") or meta.get("subtitle")
                                or "Stages: " + "; ".join(spec["stages"].values()) + "."),
            "FIGCAPTION": html.escape(meta.get("caption") or summary), "FINDINGS": found,
            "SOURCES": [": ".join(v) for v in spec["sources"].values()], "STAGE_NOTES": spec["notes"]}
    art = ['"""Page words written by engine/draft.py from a text spec."""'] + [f"{k} = {v!r}" for k, v in page.items()]
    return {"case.json": json.dumps(case, indent=2, ensure_ascii=False) + "\n",
            "content.py": "\n".join(out) + "\n", "artifact_content.py": "\n".join(art) + "\n"}


def main(argv):
    from ltcore.streams import configure_utf8
    configure_utf8()
    ap = argparse.ArgumentParser(description="Expand a short text spec into a case folder and place its boxes.")
    ap.add_argument("spec", nargs="?")
    ap.add_argument("case_dir", nargs="?")
    ap.add_argument("--pattern", choices=sorted(PATTERNS), help="print a starting spec and stop")
    ap.add_argument("--check", action="store_true", help="check the spec and write nothing")
    ap.add_argument("--no-place", action="store_true", help="skip autoplace.py (no layout.py is written)")
    ap.add_argument("--config", help="lt-suite config file (default: the usual lookup)")
    ap.add_argument("--trust-case", action="store_true", help="run the written case's Python from any location")
    a = ap.parse_args(argv)
    if a.pattern:
        print(PATTERNS[a.pattern] + _END)
        return 0
    if not a.spec or not (a.case_dir or a.check):
        ap.error("give <case.spec> <case_dir>, <case.spec> --check, or --pattern NAME")
    import style
    from case import CaseError, header_rules
    try:
        data = pathlib.Path(a.spec).read_bytes()
        if len(data) > MAX_BYTES:
            raise SystemExit(f"{a.spec} is over {MAX_BYTES} bytes")
        style.configure(a.config)
        spec = parse(data.decode("utf-8").replace("\r\n", "\n"))
        missing = [k for k in header_rules()[0] if k in HEADER and k != "slug" and k not in spec["meta"]]
        if missing:
            raise SpecError([(1, f"the config requires header field {k!r}") for k in missing])
        files = expand(spec)
    except SpecError as ex:
        print("\n".join(f"{a.spec}: {m}" for m in ex.errors), file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError, style.StyleError) as ex:
        raise SystemExit(f"{a.spec}: {ex}")
    if a.check:
        print(f"{a.spec}: OK, {len(spec['nodes'])} boxes, {len(spec['edges'])} arrows, {len(spec['stages'])} stages")
        return 0
    d = pathlib.Path(a.case_dir).resolve()
    if d.exists() and (not d.is_dir() or any(d.iterdir())):
        raise SystemExit(f"{d} must be a new or empty folder; not overwriting any files")
    d.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {', '.join(files)} in {d}")
    if a.no_place:
        return 0
    from autoplace import autoplace
    try:
        res = autoplace(d, out="layout.py", quiet=True, trust=a.trust_case)
    except CaseError as ex:
        raise SystemExit(str(ex))
    print(f"wrote layout.py: {'clean' if res['ok'] else 'problems left, listed at the top of the file'}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    _bootstrap.entry()
    sys.exit(main(sys.argv[1:]))
