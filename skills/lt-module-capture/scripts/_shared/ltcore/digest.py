# Generated from shared/ltcore/digest.py by tools/sync_shared.py. Edit the source.
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Question digest of a capture.

``answers.source_module.sha256`` hashes the whole ``module.json``. That hash cannot
tell "the questions changed" from "the student answered them": every re-capture
after a fill moves it, because ``answered`` flags, media and geometry change. The
question digest hashes only the fields that carry the question, so a post-fill
re-capture keeps it and a real edit to a question changes it:

    item_id, type, prompt_text, options[], the authored half of constraints

Left out on purpose:

* ``answered``, ``answered_evidence``, ``commit_state``, ``read_only``: state.
* ``media[]``, ``target_geometry``: a student upload lands in both. The author's own
  stimulus image lands there too, so a swapped figure is not seen here. The
  whole-file sha256 still sees it and the validator reports that as a note.
* page titles and the text of content panels, such as a case. They can change what a
  question asks, and nothing here sees it; the validator's note and --diff say so.
* ``constraints.note``: one string mixes authored facts and state. Parsing the
  authored half back out of prose would be fragile, so the whole note is excluded.
* ``attempts``, ``assessment_type``, ``maximum_grade``, ``automation``, ``degrade``,
  ``mirror_of``, ``ilo_refs``: these steer the fill; the question stays the same.

All exclusions lean one way: the digest can miss a change that the whole-file hash
still catches, and it never reports a change that did not happen.

CLI:
    python3 -m ltcore.digest <module.json>                  print the digest
    python3 -m ltcore.digest <module.json> --view           print the canonical view
    python3 -m ltcore.digest <old.json> --diff <new.json>   name the questions that changed

Pins: ``answers*.json`` records ``source_module.sha256`` and ``question_digest`` of
the capture at ``source_module.path``; ``fill-report*.json`` records
``source_answers.sha256`` of the answers file at ``source_answers.path``. A relative
path resolves against the pinned file's own folder.

Exit codes: 0 ok (no question changed), 1 questions differ, 2 usage, 3 file error.
"""
from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402

NEEDS: list[str] = []

# Hashed with the payload. Bump it when a change of the fields could let a digest stored by
# an older version agree by accident. authored_cells joined them without a bump: a module
# without such cells keeps its digest and its drafts, and one with them gets another digest.
DIGEST_VERSION = 1

# The authored half of `constraints`: stimulus the author wrote. None of these moves
# when a student answers.
AUTHORED_CONSTRAINTS = (
    "word_limit", "char_limit", "rows", "cols",
    "column_headers", "row_headers", "options_count", "categories",
    "authored_cells",
)


def normalise_text(s):
    """Collapse whitespace. Lt returns the same prompt with a no-break space or stray
    line breaks depending on how the panel rendered; a prompt that differs only in
    spacing is the same question."""
    if not isinstance(s, str):
        return s
    return " ".join(s.split())


def item_view(item: dict) -> dict:
    v = {
        "item_id": item.get("item_id"),
        "type": item.get("type"),
        "prompt_text": normalise_text(item.get("prompt_text")),
    }
    opts = item.get("options")
    if opts:
        # option_id is positional in the sorted pool and means nothing to the live page,
        # but answers.json cites it, so a re-ordering is a change the drafter must see.
        v["options"] = [[o.get("option_id"), normalise_text(o.get("text"))] for o in opts]
    cons = item.get("constraints") or {}
    authored = {k: cons[k] for k in AUTHORED_CONSTRAINTS if k in cons}
    if authored:
        v["constraints"] = authored
    return v


def question_view(module: dict) -> dict:
    """The canonical question-bearing view of a capture, in document order.

    Order is kept: the sequence a student meets the items in is part of the module.
    """
    items = []
    for pg in module.get("pages") or []:
        for it in pg.get("items") or []:
            items.append(item_view(it))
    return {"digest_version": DIGEST_VERSION, "module_id": module.get("module_id"),
            "items": items}


def canonical_bytes(view: dict) -> bytes:
    return json.dumps(view, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def question_digest(module: dict) -> str:
    return hashlib.sha256(canonical_bytes(question_view(module))).hexdigest()


def digest_before_cells(module: dict) -> str:
    """The digest that versions before authored_cells stored. It explains a refusal and accepts nothing."""
    view = question_view(module)
    for item in view["items"]:
        if item.get("constraints", {}).pop("authored_cells", None) and not item["constraints"]:
            del item["constraints"]
    return hashlib.sha256(canonical_bytes(view)).hexdigest()


def write_atomic(path: str | Path, text: str) -> None:
    """Replace ``path`` with UTF-8 ``text`` in one step; a failed write keeps the old file."""
    import tempfile
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, scratch = tempfile.mkstemp(prefix=f".{path.stem}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(scratch, path)
    finally:
        if os.path.exists(scratch):
            os.unlink(scratch)


def _parse(raw: bytes) -> dict:
    """The JSON object in ``raw``, with or without a byte order mark; ValueError otherwise."""
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc, dict):
        raise ValueError("not a JSON object")
    return doc


def digest_of_file(path: str | Path) -> str:
    return question_digest(_parse(Path(path).read_bytes()))


def question_diff(old: dict, new: dict) -> list[str]:
    """Which questions changed, in words, item by item."""
    out = []
    if old.get("module_id") != new.get("module_id"):
        out.append(f"module_id: {old.get('module_id')!r} -> {new.get('module_id')!r}")
    a = {i["item_id"]: i for i in question_view(old)["items"]}
    b = {i["item_id"]: i for i in question_view(new)["items"]}
    for iid in a:
        if iid not in b:
            out.append(f"{iid}: item is gone from the new capture")
    for iid in b:
        if iid not in a:
            out.append(f"{iid}: item is new in this capture")
    for iid, av in a.items():
        bv = b.get(iid)
        if bv is None or av == bv:
            continue
        for field in ("type", "prompt_text", "options", "constraints"):
            if av.get(field) != bv.get(field):
                out.append(f"{iid}: {field}\n    - {json.dumps(av.get(field), ensure_ascii=False)}"
                           f"\n    + {json.dumps(bv.get(field), ensure_ascii=False)}")
    old_order = [i["item_id"] for i in question_view(old)["items"]]
    new_order = [i["item_id"] for i in question_view(new)["items"]]
    if set(old_order) == set(new_order) and old_order != new_order:
        out.append("the items are the same but their order changed")
    return out


# --- pins -------------------------------------------------------------------------

def dump_json(doc) -> str:
    """The on-disk form of every pinned file: one-space indent, UTF-8, final newline."""
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def resolve_pinned(base: Path, rel: str | None) -> Path | None:
    """The file a pin names: absolute, else relative to the pinned file's folder."""
    if not rel:
        return None
    try:
        p = base / Path(rel).expanduser()
        return p if p.is_file() else None
    except (OSError, RuntimeError):  # an overlong path, or ~ with no home folder
        return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    from ltcore.streams import configure_utf8
    configure_utf8()

    ap = argparse.ArgumentParser(prog="python3 -m ltcore.digest", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, help="module.json")
    ap.add_argument("--diff", type=Path, metavar="NEW",
                    help="compare the question-bearing fields of two captures")
    ap.add_argument("--view", action="store_true", help="print the canonical view, not the hash")
    args = ap.parse_args(argv)

    try:
        doc = _parse(args.path.read_bytes())
    except (OSError, ValueError) as e:
        print(f"FATAL: {args.path}: {e}", file=sys.stderr)
        return 3
    if args.diff:
        try:
            new = _parse(args.diff.read_bytes())
        except (OSError, ValueError) as e:
            print(f"FATAL: {args.diff}: {e}", file=sys.stderr)
            return 3
        diffs = question_diff(doc, new)
        print(f"{args.path.name}: {question_digest(doc)}")
        print(f"{args.diff.name}: {question_digest(new)}")
        if not diffs:
            print("\nNo question-bearing field differs. A draft bound to one is bound to the "
                  "other. Page text and images are not compared: read them again if the file changed.")
            return 0
        print(f"\n{len(diffs)} question-bearing difference(s). A draft written against the "
              f"first does not answer the second:")
        for d in diffs:
            print(f"  - {d}")
        return 1
    if args.view:
        print(json.dumps(question_view(doc), indent=2, ensure_ascii=False))
        return 0
    print(question_digest(doc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
