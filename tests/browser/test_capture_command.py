# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""capture.py as an agent runs it, against a real Chromium and a synthetic run on loopback."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from ltcore import chrome

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "skills" / "lt-module-capture" / "scripts"
RUN = "/i/inst0001/student/courses/1/runs/9/run"
ANSWER = "An invented submitted answer"

pytestmark = pytest.mark.skipif(not (SCRIPTS / "_shared" / "ltcore" / "visit.py").is_file(),
                                reason="run tools/sync_shared.py first")


def page_html(current: int, pages: int) -> str:
    """One page of a run: every page holds an author image and an answered question. The image
    is a PNG the page draws itself, so the site serves HTML only."""
    return f"""<!DOCTYPE html><title>Synthetic run</title><div class="pageList"><p id="figure"></p></div><script>
const panel = (pluginKey, panelKey, content, input) =>
  ({{pluginKey, panelKey, panelState: input ? {{content, input}} : {{content}}}});
const flow = Array.from({{length: {pages}}}, (_, i) => i + 1).map(n => ({{
  title: `Synthetic page ${{n}}`, rows: [], dataKey: n, current: n === {current}, allPanels: [
    panel('image', `${{n}}1`, {{imageResourceKey: String(100 + n), caption: 'Figure'}}),
    panel('text-question', `${{n}}2`, {{question: `Question ${{n}}`, singleAttempt: false,
      assessmentType: 'noAssessment'}}, {{answer: '{ANSWER}'}})]}}));
const commit = () => {{ navigator.sendBeacon('/committed'); }};
const $root = {{lessonFlowPages: () => flow, lessonTitleDisplay: 'Synthetic module', hasCompletionPage: () => false,
  checkpointPageContainer: {{pages: []}}, commitClicked: commit, setCheckpointCommitState: commit,
  removeCommittedCheckpoints: () => {{}}, removePagesAfterUncommittedCheckpoints: () => {{}}}};
window.kuraCloudGlobals = {{pageLessonId: 1, pageCourseLongName: 'Example Course'}};
window.ko = {{isObservable: () => false, contextFor: () => ({{$root}}),
  dataFor: n => n.id === 'figure' ? flow[{current} - 1].allPanels[0] : null}};
const c = document.createElement('canvas');
c.width = c.height = {current} * 10;
c.toBlob(b => {{ const i = new Image(); i.src = URL.createObjectURL(b); document.getElementById('figure').append(i); }});
</script>"""


# The config accepts an https origin only, and the synthetic site has no certificate.
LOOPBACK = """import runpy, sys
shared, script, origin = sys.argv[1:4]
sys.path.insert(0, shared)
from ltcore import config
load = config.load
def patched(*args, **kw):
    cfg = load(*args, **kw)
    cfg.values["lt"]["origin"] = origin
    return cfg
config.load = patched
sys.argv = [script, *sys.argv[4:]]
runpy.run_path(script, run_name="__main__")"""


def capture(tmp_path: Path, profile: Path, site, *argv: str) -> subprocess.CompletedProcess:
    cfg = tmp_path / "lt-suite.toml"
    cfg.write_text(f"schema_version = 1\n[browser]\nchromium_user_data_dir = '{profile}'\n",
                   encoding="utf-8", newline="\n")
    return subprocess.run([sys.executable, "-c", LOOPBACK, str(SCRIPTS / "_shared"), str(SCRIPTS / "capture.py"),
                           site.url, "--config", str(cfg), "--data-dir", str(tmp_path / "data"), *argv],
                          capture_output=True, text=True, encoding="utf-8", timeout=180, cwd=tmp_path,
                          env={**os.environ, "LT_SUITE_NO_INSTALL": "1"})


def test_capture_of_a_run_with_images(chromium, make_cfg, site, tmp_path):
    pages = 3
    for n in range(1, pages + 1):
        site.pages[f"{RUN}/page/{n}"] = page_html(n, pages)
    with chrome.connect(make_cfg(browser={"chromium_user_data_dir": chromium})) as browser:
        tab = browser.open_tab()
        browser.navigate(f"{site.url}{RUN}/page/1")
        r = capture(tmp_path, chromium, site)
        assert r.returncode == 0, r.stdout + r.stderr
        assert ANSWER not in r.stdout + r.stderr
        assert f"pages: {pages}" in r.stdout and "missing images:" not in r.stdout.replace("none: unmapped", "")
        captures = tmp_path / "data" / "captures"
        doc = json.loads((captures / "module-c1-r9.json").read_text(encoding="utf-8"))
        files = [captures / p["content"][0]["media"][0]["local_path"] for p in doc["pages"]]
        # Width in the PNG header: each page drew its own size, so every file is its page's image.
        assert [int.from_bytes(f.read_bytes()[16:20], "big") for f in files] == [10, 20, 30]
        assert ANSWER in (captures / "reference-c1-r9.json").read_text(encoding="utf-8")
        runs = [h for h in site.hits if h.startswith("/i/")]
        assert runs == [f"{RUN}/page/{n}" for n in (1, 1, 2, 3)]
        assert "/committed" not in site.hits
        report = capture(tmp_path, chromium, site, "report", "c1-r9")
        assert report.returncode == 0 and report.stdout.splitlines() == r.stdout.splitlines()[:-1]
        browser.close_tab(tab)


def test_a_sign_in_page_on_the_way_goes_back_to_the_user(chromium, make_cfg, site, tmp_path):
    site.pages[f"{RUN}/page/1"] = page_html(1, 2)
    site.redirects[f"{RUN}/page/2"] = "/login"
    with chrome.connect(make_cfg(browser={"chromium_user_data_dir": chromium})) as browser:
        tab = browser.open_tab()
        browser.navigate(f"{site.url}{RUN}/page/1")
        r = capture(tmp_path, chromium, site)
        assert r.returncode == 2 and "/login" in r.stderr, r.stdout + r.stderr
        assert "missing images: page 2 key 102" in r.stdout
        browser.close_tab(tab)
