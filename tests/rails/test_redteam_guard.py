# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rule 1: the page guard blocks every control that commits an answer, whatever its wording."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from ltcore import ltjs

GUARD_PROBE = r"""
const fs = require('fs'), vm = require('vm');
const handlers = {};
const G = { console, URL, Date, addEventListener: (t, f) => { handlers[t] = f; }, setTimeout: () => 0 };
G.globalThis = G; vm.createContext(G);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), G);
const out = JSON.parse(process.argv[3]).map(l => {
  const el = { tagName: 'BUTTON', textContent: l.text || '', parentNode: null,
    getAttribute: n => (l.attrs || {})[n] ?? null };
  if (l.throws) Object.defineProperty(el, 'title', { get() { throw new Error('x'); } });
  let stopped = false;
  handlers.click({ type: 'click', target: el, isTrusted: true, cancelable: true,
    preventDefault() { stopped = true; }, stopImmediatePropagation() {} });
  return stopped;
});
console.log(JSON.stringify(out));
"""


def blocked(tmp_path, labels):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    probe = tmp_path / "probe.js"
    probe.write_text(GUARD_PROBE, encoding="utf-8", newline="\n")
    p = subprocess.run([node, str(probe), str(ltjs.GUARD_JS), json.dumps(labels)],
                       capture_output=True, encoding="utf-8", timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_commit_wording_variants_are_blocked(tmp_path):
    texts = ["Submit", "SUBMIT ALL", "Submitting", "Submits answers", "Resubmit", "Hand-in",
             "Hand in", "Hand it in", "Turn in", "Turn-in assignment", "Finished", "Finishing",
             "Finalizing", "Commits", "Sub\u00admit", "Sub\u200bmit",
             "\uff33\uff55\uff42\uff4d\uff49\uff54", "submit_answer", "Completed",
             "Final\u00a0answer"]
    got = blocked(tmp_path, [{"text": t} for t in texts])
    assert [t for t, b in zip(texts, got) if not b] == []


def test_the_accessible_name_is_read_past_long_text(tmp_path):
    assert blocked(tmp_path, [{"text": "x " * 200, "attrs": {"aria-label": "Submit"}}]) == [True]


def test_an_unreadable_control_is_blocked(tmp_path):
    assert blocked(tmp_path, [{"text": "Submit", "throws": True}]) == [True]


def test_ordinary_controls_still_work(tmp_path):
    texts = ["Next", "Previous", "Show hint", "Handing out", "Return index", "Reset", "Omit",
             "Turn image", "Check answer", "Incomplete dominance", "Committee"]
    got = blocked(tmp_path, [{"text": t} for t in texts])
    assert [t for t, b in zip(texts, got) if b] == []
