# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One `draft.py brief` call holds every question for the user and all that drafting needs."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path

import pytest

FIX = Path(__file__).resolve().parents[1] / "fixtures"
SCRIPTS = Path(__file__).resolve().parents[2] / "skills/lt-module-answer/scripts"
MODULE = FIX / "modules/module-c1-r104.json"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def start(run_py, tmp_path):
    """Brief a (changed) module under a config; return the process, the ask block and the rest."""
    def run(toml="", change=None):
        module = json.loads(MODULE.read_text(encoding="utf-8"))
        if change:
            change(module)
        path = write(tmp_path / "module.json", json.dumps(module))
        cfg = write(tmp_path / "config.toml", toml)
        r = run_py(str(SCRIPTS / "draft.py"), "brief", str(path), "--config", str(cfg),
                   cwd=tmp_path, shared_on_path=False)
        ask, _, rest = r.stdout.partition("\n\n")
        return r, ask, rest
    return run


def shared(path):
    return json.dumps(Path(path).as_posix())


def test_ask_first_holds_every_question_and_the_brief_stays_complete(start):
    def change(m):
        m["pages"][0]["content"][0]["suspect_text"] = ["agent-address"]
    r, ask, rest = start(change=change)
    assert r.returncode == 1, r.stdout + r.stderr
    assert ask.startswith("Ask first")
    assert "Tier-1 folder" in ask and "curriculum.root is not set" in ask
    assert "Page 9 (rat-unclassified" in ask and "Team test, individual test or ordinary page?" in ask
    assert '"already-answered": ["p3-12", ' in ask
    assert "SUSPECT_TEXT" in ask and "page 1 panel 1" in ask
    assert "p9-71 multiple-choice" in rest and "Questions: 29" in rest


def test_the_printed_reply_command_settles_the_page_question(start, run_py, tmp_path):
    def reply(ask, old, new):
        line = next(x for x in ask.splitlines() if "page_kinds.py" in x)
        args = [a.strip('"') for a in shlex.split(line.split("python3", 1)[1], posix=os.name != "nt")]
        return [a.replace(old, new).replace("<words>", "team test") for a in args]
    _, ask, _ = start()
    for old, new in (("<trat|irat|not-rat>", "trat"), ("<sheet|draft|leave>", "draft")):
        r = run_py(*reply(ask, old, new), cwd=tmp_path, shared_on_path=False)
        assert r.returncode in (0, 1), r.stdout + r.stderr
        _, ask, rest = start()
    assert "Page 9" not in ask and "page_kinds.py" not in ask
    assert "page 9 fill-from-draft" in rest


def test_a_sheet_that_needs_confirming_is_settled_by_its_printed_reply(start, run_py, tmp_path):
    page = next(p for p in json.loads(MODULE.read_text(encoding="utf-8"))["pages"] if p["page_index"] == 9)
    answers = "".join(f"{n}. A\n" for n, _ in enumerate(page["items"], 1))
    write(tmp_path / "rats/one.md", f"---\nlt-rat: 1\nmodule: c1-r104\npage: 9\nkind: irat\n---\n{answers}")
    toml = '[rat]\nanswers_dir = "rats"\ntrat = "from_dir"\n'

    def settle(ask, *swaps):
        line = next(x for x in ask.splitlines() if "page_kinds.py" in x)
        args = [a.strip('"') for a in shlex.split(line.split("python3", 1)[1], posix=os.name != "nt")]
        for old, new in (("<words>", "sheet reply"), *swaps):
            args = [a.replace(old, new) for a in args]
        r = run_py(*args, cwd=tmp_path, shared_on_path=False)
        assert r.returncode in (0, 1), r.stdout + r.stderr
        return start(toml)[1:]
    ask, _ = settle(start(toml)[1], ("<trat|irat|not-rat>", "trat"))
    assert "rat-sheet-confirm; kind-differs" in ask and "--sheet rat.answers_dir:one.md" in ask
    ask, rest = settle(ask, ("<sheet|leave>", "sheet"))
    assert "Page 9" not in ask and "page 9 fill-from-sheet (trat)" in rest


def test_week_lookup_asks_to_confirm_one_folder_and_to_choose_among_several(start):
    toml = f"[curriculum]\nroot = {shared(FIX / 'curriculum')}\nlearning_outcomes_file = 'ILO.md'\n" \
           "week_number_pattern = '(\\d+)\\.(\\d+)'\n"
    r, ask, rest = start(toml)
    assert r.returncode == 1
    assert "Week 1.3 Alpha" in ask and "1.3 Beta" in ask and "which" in ask.lower()
    assert "Learning outcomes" in rest
    _, ask, _ = start(toml, lambda m: m["lesson"].update(title="1.2 Demo"))
    assert "1.2 Demo" in ask and "Beta" not in ask and "Tier-1 folder: use" in ask


def test_only_drafting_settings_are_printed_with_tiers_and_lanes_in_order(start, tmp_path):
    _, _, rest = start('model_answer.read = false\n[rat]\nanswers_dir = "rats"\n[tiers]\nreference_set = ["Ref A"]\n'
                       'fallback_sources = ["Lane Z", "Lane A"]\nframing = "Demo region"\n')
    assert "model_answer.read = false" in rest
    assert rest.index("Lane Z") < rest.index("Lane A") and "Ref A" in rest and "Demo region" in rest
    at = [rest.index(f"Tier {n}:") for n in (1, 2, 3, 4)]
    assert at == sorted(at) and "record accessed" in rest
    assert f"Never open: {tmp_path / 'rats'}" in rest
    for key in ("devtools", "sink_port", "casing", "strip_metadata", "tag_template"):
        assert key not in rest


def test_flagged_notes_are_named_and_a_failed_scan_is_asked(start, tmp_path):
    write(tmp_path / "graph/pages/old.md", "lt-module:: c1-r104\n")
    write(tmp_path / "graph/pages/fine.md", "Ordinary notes.\n")
    _, _, rest = start('[notes]\ngraph_path = "graph"\n')
    assert "pages/old.md" in rest and "fine.md" not in rest and "until the user clears" in rest
    r, ask, rest = start('[notes]\ngraph_path = "missing"\n')
    assert r.returncode == 1 and "scan failed" in ask and "Questions: 29" in rest


@pytest.mark.parametrize("toml,message", [("[tiers", "not valid TOML"), ('[rat]\nanswers_dir = "config.toml"\n', "rat.answers_dir")])
def test_a_refused_config_exits_three_and_still_prints_the_brief(start, toml, message):
    r, ask, rest = start(toml)
    assert r.returncode == 3 and message in ask, r.stdout + r.stderr
    assert "p9-71 multiple-choice" in rest


def test_a_module_inside_a_rat_folder_is_refused_unprinted(start):
    r, _, _ = start('[rat]\nanswers_dir = "."\n[paths]\ndata_dir = "../elsewhere"\n')
    assert r.returncode == 3 and not r.stdout and "RAT" in r.stderr


def test_exit_zero_when_nothing_is_open(start):
    def change(m):
        for p in m["pages"]:
            p["items"] = []
    r, ask, _ = start(change=change)
    assert r.returncode == 0 and ask == "Ask first: nothing.", r.stdout + r.stderr


RULE = "---\nname: x\nstatus: active\n---\n\n# Rule file\n\nAbout.\n\n## Proposed rule\n\n{}\n\n## Evidence\n\n    Captured {}\n"


def test_accepted_rules_reach_the_brief_and_evidence_does_not(start, tmp_path):
    lexicon = tmp_path / "data/lexicon"
    write(lexicon / "a.md", RULE.format("Write units in full.", "evidence words"))
    write(lexicon / "b.md", RULE.format("x" * 1990, ""))
    write(lexicon / "c.md", RULE.format("Name the source first.", ""))
    write(lexicon / "h.md", RULE.format("Dropped rule.", "").replace("Proposed", "Rejected"))
    write(lexicon / "d.md", RULE.format("Marked rule.", "") + "\nnever_load_into_drafting_context: true\n")
    write(lexicon / "e.md", RULE.format("Early rule.", "").replace("active", "proposed"))
    write(lexicon / "f.md", "Loose text.\n")
    write(lexicon / "proposals/g.md", RULE.format("Unreviewed rule.", ""))
    _, _, rest = start('[paths]\ndata_dir = "data"\n')
    section = rest[rest.index("Your accepted writing rules"):].split("\n\n")[0]
    assert "  Write units in full.\n" in section and "  Name the source first.\n" in section
    for name in ("b.md", "d.md", "e.md", "f.md"):
        assert name in section
    for text in ("evidence words", "xxx", "Marked rule", "Early rule", "Dropped rule", "Loose text", "Unreviewed", "g.md"):
        assert text not in rest
    shutil.rmtree(lexicon)
    assert "accepted writing rules" not in start('[paths]\ndata_dir = "data"\n')[2]


def test_the_rules_stay_within_two_thousand_bytes(start, tmp_path):
    for n in range(9):
        write(tmp_path / f"data/lexicon/r{n}.md", RULE.format("\u00e9" * 200, ""))
    _, _, rest = start('[paths]\ndata_dir = "data"\n')
    shown = [x for x in rest.splitlines(keepends=True) if "\u00e9" in x]
    assert shown and len("".join(shown).encode()) <= 2000
    assert f"r{len(shown)}.md" in rest


def test_a_proposal_moved_up_with_its_rule_written_is_read(start, tmp_path):
    """The file improve.py writes is the file the brief reads, once a person has edited it."""
    sys.path.insert(0, str(SCRIPTS.parents[1] / "lt-suite-setup/scripts"))
    try:
        import improve
    finally:
        sys.path.pop(0)
    text = improve.proposal_markdown({
        "skill": "lt-module-answer", "class": "style", "runs": ["r1", "r2"], "items": ["p1-1"],
        "benchmark_cell": "x", "evidence": [{"run": "r1", "item_id": "p1-1", "after": "draft words"}]})
    path = write(tmp_path / "data/lexicon/p.md", text.replace("status: proposed", "status: active"))
    _, _, rest = start('[paths]\ndata_dir = "data"\n')
    assert "One sentence that would" not in rest and "p.md" in rest
    write(path, path.read_text(encoding="utf-8").replace(
        "(One sentence that would have prevented every edit below. Write it after reading them.)",
        "Use short sentences."))
    _, _, rest = start('[paths]\ndata_dir = "data"\n')
    assert "  Use short sentences.\n" in rest and "draft words" not in rest
