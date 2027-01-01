# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Windows PowerShell 5 starts a UTF-8 file with a byte order mark; no tool may refuse the file for it."""
import hashlib
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FIX = REPO / "tests" / "fixtures"
SKILLS = REPO / "skills"
MID = {"approvals": "c1-r104"}
TOOLS = {
    "stamp": [SKILLS / "lt-module-capture/scripts/stamp_capture.py", "module-c1-r108.json"],
    "media_plan": [SKILLS / "lt-module-capture/scripts/media_plan.py", "module.json", "--out", "out.json"],
    "plan_fill": [SKILLS / "lt-module-fill/scripts/plan_fill.py", "module.json", "--answers", "answers.json"],
    "payload": [SKILLS / "lt-module-fill/scripts/emit_fill.py", "payload", "--module", "module.json",
                "--answers", "answers.json"],
    "fill_report": [SKILLS / "lt-module-fill/scripts/make_fill_report.py", "--module", "module.json",
                    "--answers", "answers.json", "--out", "out.json"],
    "reconcile": [SKILLS / "lt-module-answer/scripts/reconcile.py", "prepare", "--module", "module.json",
                  "--answers", "answers.json", "--fill-report", "fill-report.json", "--out", "out.json"],
    "reconciled": [SKILLS / "lt-module-answer/scripts/reconcile.py", "check", "--module", "module.json",
                   "--answers", "answers.json", "--fill-report", "fill-report.json", "--reconciled", "reconciled.json"],
    "resolve_week": [SKILLS / "lt-module-answer/scripts/resolve_week.py", "--module", "module.json"],
    "export": [SKILLS / "lt-module-export/scripts/export_module.py", "--module", "module.json",
               "--answers", "answers.json", "--fill-report", "fill-report.json", "--no-pdf"],
    "page_kinds": [SKILLS / "lt-module-fill/scripts/page_kinds.py", "classify",
                   "--module", "module.json", "--answers", "answers.json"],
    "approvals": ["-m", "ltcore.approvals", "check", "--module", "module.json", "--answers", "answers.json",
                  "--approvals", "approvals.json"],
    "quarantine": ["-m", "ltcore.quarantine", "--graph", "graph", "--module", "module.json"],
    "args_file": ["-m", "ltcore.ltjs", "render", str(SKILLS / "lt-suite-setup/scripts/browser/ping.js"),
                  "--args-file", "args.json", "--out-dir", "js"],
    "plan": ["-m", "ltcore.ltjs", "check-url", "--plan", "plan.json",
             "--from", "https://lt.example.com/i/demo/login", "https://lt.example.com/i/demo/login"],
    "upload": ["-m", "ltcore.ltjs", "render", str(SKILLS / "lt-module-fill/scripts/browser/upload.js"), "--no-stub",
               "--arg", "panel=none", "--module", "module.json", "--answers", "answers.json", "--out-dir", "js"],
}


def run(tool, folder, mark, run_py):
    """Exit code and output of one tool on fixture files that start with ``mark``."""
    mid = MID.get(tool, "c1-r108")
    sources = {"module": f"modules/module-{mid}.json", "answers": f"answers/answers-{mid}.json",
               "fill-report": f"fill-reports/fill-report-{mid}.json", "reconciled": "runs/c1-r108/reconciled.json",
               "approvals": "approvals/approvals-c1-r104.json", "plan": "../browser/fixtures/plan-demo.json"}
    (folder / "graph").mkdir(parents=True)
    (folder / "data" / "runs" / mid).mkdir(parents=True)
    (folder / "args.json").write_bytes(mark + b"{}")
    pins = {}
    for name, source in sources.items():     # in pin order: each file names the sha256 of the files before it
        raw = (FIX / source).read_bytes()
        new = raw
        for old_pin, new_pin in pins.items():
            new = new.replace(old_pin, new_pin)
        new = mark + new
        pins[hashlib.sha256(raw).hexdigest().encode()] = hashlib.sha256(new).hexdigest().encode()
        (folder / f"{name}.json").write_bytes(new)
    (folder / f"module-{mid}.json").write_bytes((folder / "module.json").read_bytes())
    script, *args = TOOLS[tool]
    r = run_py(str(script), *args, cwd=folder, env={"LT_SUITE_DATA": str(folder / "data")})
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("tool", TOOLS)
def test_a_byte_order_mark_changes_no_result(tool, tmp_path, run_py):
    plain, out = run(tool, tmp_path / "plain", b"", run_py)
    marked, got = run(tool, tmp_path / "marked", b"\xef\xbb\xbf", run_py)
    assert "Traceback" not in out + got
    assert "usage:" not in out, out
    assert (marked, "BOM" in got) == (plain, False), json.dumps([out[-600:], got[-600:]], indent=1)


def test_an_approval_reaches_a_marked_answers_file(tmp_path, run_py):
    path, raw = tmp_path / "answers.json", (FIX / "modules/module-c1-r104.json").read_bytes()
    (tmp_path / "module.json").write_bytes(raw)
    path.write_bytes((FIX / "answers/answers-c1-r104.json").read_bytes())
    module = json.loads(raw)
    single = {i["item_id"] for p in module["pages"] for i in p["items"] if i.get("attempts") != "multi"}
    drafted = [i["item_id"] for i in json.loads(path.read_bytes())["items"]
               if i["item_id"] in single and i.get("status") == "drafted"]
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    r = run_py(str(SKILLS / "lt-module-fill/scripts/emit_fill.py"), "approve", "--module", "module.json", "--answers",
               "answers.json", "--item", drafted[0], "--quote", f"Yes, fill {drafted[0]}", cwd=tmp_path,
               env={"LT_SUITE_DATA": str(tmp_path / "data")})
    assert r.returncode == 0, r.stdout + r.stderr
    row = next(i for i in json.loads(path.read_text(encoding="utf-8-sig"))["items"] if i["item_id"] == drafted[0])
    assert row["single_attempt_approval"]["approval_id"] == r.stdout.strip()
