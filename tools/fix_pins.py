#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rewrite stale pins in a folder of fixtures, such as tests/fixtures/examples.

    python3 tools/fix_pins.py <dir>           rewrite stale pins
    python3 tools/fix_pins.py --check <dir>   report them, write nothing

``answers*.json`` pins the capture at ``source_module.path``; ``fill-report*.json`` pins the
answers file at ``source_answers.path``. A maintainer tool: a run's pins are never rewritten.

Exit codes: 0 ok, 1 a pin is stale (--check), 2 usage, 3 file error.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared"))
from ltcore.digest import _parse, dump_json, question_digest, resolve_pinned, write_atomic  # noqa: E402


def plan_pins(folder: Path) -> tuple[dict[Path, str], list[str], list[str]]:
    """({path: new text} for files whose pins change, change lines, error lines).

    Answers files are pinned first, in memory, so a fill report pins the answers
    bytes that will be on disk after the fix.
    """
    folder = Path(folder)
    new_text: dict[Path, str] = {}
    changes: list[str] = []
    errors: list[str] = []

    def current_bytes(p: Path) -> bytes:
        return new_text[p].encode("utf-8") if p in new_text else p.read_bytes()

    files = sorted(folder.rglob("*.json"))
    answers = [p for p in files if p.name.startswith("answers")]
    reports = [p for p in files if p.name.startswith("fill-report")]
    for p in answers:
        try:
            doc = _parse(p.read_bytes())
        except (OSError, ValueError) as e:
            errors.append(f"{p}: {e}")
            continue
        src = doc.get("source_module") or {}
        mod_path = resolve_pinned(p.parent, src.get("path", ""))
        if mod_path is None:
            errors.append(f"{p}: source_module.path {src.get('path')!r} does not resolve")
            continue
        try:
            mod_bytes = current_bytes(mod_path.resolve())
            mod = _parse(mod_bytes)
        except (OSError, ValueError) as e:
            errors.append(f"{p}: {mod_path}: {e}")
            continue
        sha, qd = hashlib.sha256(mod_bytes).hexdigest(), question_digest(mod)
        if src.get("sha256") != sha:
            changes.append(f"{p}: source_module.sha256 {str(src.get('sha256'))[:12]} -> {sha[:12]}")
            src["sha256"] = sha
        if "question_digest" in src and src.get("question_digest") != qd:
            changes.append(f"{p}: source_module.question_digest "
                           f"{str(src.get('question_digest'))[:12]} -> {qd[:12]}")
            src["question_digest"] = qd
        text = dump_json(doc)
        if text.encode("utf-8") != p.read_bytes():
            new_text[p.resolve()] = text
    for p in reports:
        try:
            doc = _parse(p.read_bytes())
        except (OSError, ValueError) as e:
            errors.append(f"{p}: {e}")
            continue
        src = doc.get("source_answers")
        if not src:
            continue
        ans_path = resolve_pinned(p.parent, src.get("path", ""))
        if ans_path is None:
            errors.append(f"{p}: source_answers.path {src.get('path')!r} does not resolve")
            continue
        sha = hashlib.sha256(current_bytes(ans_path.resolve())).hexdigest()
        if src.get("sha256") != sha:
            changes.append(f"{p}: source_answers.sha256 {str(src.get('sha256'))[:12]} -> {sha[:12]}")
            src["sha256"] = sha
        text = dump_json(doc)
        if text.encode("utf-8") != p.read_bytes():
            new_text[p.resolve()] = text
    return new_text, changes, errors


def _show(p: Path) -> str:
    """A path relative to the current folder when it lies inside it."""
    try:
        return str(Path(p).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(p)


def fix_pins(folder: str | Path, *, check: bool = False, out=None) -> int:
    """Rewrite stale pins under ``folder``; with ``check`` only report them."""
    out = out or sys.stdout
    folder = Path(folder)
    if not folder.is_dir():
        print(f"FATAL: {folder} is not a folder", file=sys.stderr)
        return 3
    new_text, changes, errors = plan_pins(folder)
    for e in errors:
        print(f"FATAL: {e}", file=sys.stderr)
    if errors:
        return 3
    if check:
        for c in changes:
            print(f"stale pin: {c}", file=out)
        for p in sorted(new_text):
            shown = _show(p)
            if not any(c.startswith(f"{shown}:") or c.startswith(f"{p}:") for c in changes):
                print(f"not in canonical form: {shown}", file=out)
        if new_text:
            print(f"{len(new_text)} file(s) need python3 tools/fix_pins.py {folder}",
                  file=out)
            return 1
        print(f"OK: every pin under {folder} is current", file=out)
        return 0
    for p, text in sorted(new_text.items()):
        write_atomic(p, text)
    for c in changes:
        print(f"fixed: {c}", file=out)
    print(f"{len(new_text)} file(s) rewritten under {folder}", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--check", action="store_true", help="report stale pins, write nothing, exit 1 if any")
    args = ap.parse_args(argv)
    return fix_pins(args.folder, check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
