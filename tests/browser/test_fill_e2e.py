# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""fill.py end to end: the real script, a headless Chromium and a synthetic run page on loopback
that saves each answer with a PUT and asks before it is left with unsaved work."""
from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.request import Request, urlopen

import pytest

from ltcore import chrome, config

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "fill"))
from fillkit import ORIGIN, Kit, answers, drafted, module, text_pages  # noqa: E402

RUN = "/i/inst0001/student/courses/1/runs/101/run"
PAGE = """<!DOCTYPE html><title>Synthetic run</title><script src="/app.js"></script>
<div class="pageList"></div><button onclick="ltRoot.commitClicked()">Submit</button><script>
const DATA = __DATA__, now = __PAGE__;
const obs = v => Object.assign(() => v, {__obs: true});
let pending = 0;
class Model {
  constructor(key, answer) { this.key = key; this.attributes = {answer}; this.ev = []; }
  get(k) { return this.attributes[k]; }
  on(n, f, c) { this.ev.push([n, f, c]); return this; }
  off(n, f) { this.ev = this.ev.filter(e => e[0] !== n || (f && e[1] !== f)); return this; }
  trigger(n, ...a) { for (const [m, f, c] of this.ev.slice()) if (m === n) f.apply(c || this, a); return this; }
  set(k, v) {
    this.attributes[k] = v;
    pending++;
    setTimeout(() => {
      const x = new XMLHttpRequest(), o = {};
      x.open('PUT', '/api/panels/' + this.key + '/state');
      x.onloadend = () => { if (x.status === 200) pending--; this.trigger(x.status === 200 ? 'sync' : 'error', this, {}, o); };
      x.send(JSON.stringify({uuid: this.key, answer: v}));
      this.trigger('request', this, x, o);
    }, 50);
    return this;
  }
}
const pages = DATA.map((p, i) => ({title: obs(p.title), current: obs(i + 1 === now), allPanels: obs(p.panels.map(q => ({
  attributes: {panelKey: q.key, pluginKey: 'text-question',
               panelState: {uuids: q.uuid, isReadOnly: false, content: {question: 'Q', singleAttempt: false}, input: new Model(q.uuid, q.answer)}}})))}));
const commit = () => fetch('/commit', {method: 'POST'});
const ltRoot = {lessonFlowPages: obs(pages), commitClicked: commit, setCheckpointCommitState: commit,
  removeCommittedCheckpoints: commit, removePagesAfterUncommittedCheckpoints: commit};
const ko = {isObservable: f => typeof f === 'function' && f.__obs === true, contextFor: () => ({$root: ltRoot})};
window.ko = ko;
window.jQuery = {active: 0};
addEventListener('beforeunload', e => { if (pending) { e.preventDefault(); e.returnValue = 'x'; } });
</script>"""


@pytest.fixture
def lt():
    """A run of eight pages with one text item each. lt.fail holds keys whose next PUT gets a 500."""
    state = SimpleNamespace(answers={}, fail=[], commits=0, loads=[])

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body="", kind="text/html"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802 (http.server naming)
            m = re.fullmatch(RUN + r"/page/(\d+)", self.path)
            if self.path == "/app.js":
                return self.reply(200, "window.synthetic = true;", "text/javascript")
            if not m:
                return self.reply(404)
            state.loads.append(int(m[1]))
            data = [{"title": f"Page {p}", "panels": [{"key": str(p * 10), "uuid": f"9f1c2e4a-0000-4000-8000-{p:012}",
                     "answer": state.answers.get(p, "")}]} for p in range(1, 9)]
            self.reply(200, PAGE.replace("__DATA__", json.dumps(data).replace("<", "\\u003c")).replace("__PAGE__", m[1]))

        def do_PUT(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            page = int(body["uuid"][-12:])
            if page in state.fail:
                state.fail.remove(page)
                return self.reply(500)
            state.answers[page] = body["answer"]
            self.reply(200, "{}", "application/json")

        def do_POST(self):  # noqa: N802
            state.commits += 1
            self.reply(200)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def run(tmp_path, chromium, lt):
    """run() is the real command; run.open_tab() and run.shut() are the user opening and closing tabs."""
    kit = Kit(tmp_path)
    toml = kit.config(f"[browser]\nchromium = 'other'\nchromium_user_data_dir = '{chromium}'\n"
                      f"js_tmp_dir = '{tmp_path / 'js'}'\n")
    kit.write("module.json", json.loads(json.dumps(module(text_pages(8), route_source="datakey+location")).replace(ORIGIN, lt.url)))
    kit.write("answers.json", answers([drafted(f"p{p}-{p * 10}") for p in range(1, 9)]))
    port = (chromium / "DevToolsActivePort").read_text(encoding="utf-8").split("\n")[0]

    def devtools(path):
        urlopen(Request(f"http://127.0.0.1:{port}/json/{path}", method="PUT"), timeout=10).close()

    def run():
        return kit.run("fill.py", "--module", "module.json", "--answers", "answers.json",
                       "--approval-mode", "manual", timeout=300)

    def tabs():
        with chrome.connect(config.load(toml)) as browser:
            return [t["id"] for t in browser.tabs() if t["url"].startswith(lt.url)]

    def shut():
        left = tabs()
        for tab in left:
            devtools(f"close/{tab}")
        return left
    run.open_tab, run.shut = lambda: devtools(f"new?{lt.url}{RUN}/page/1"), shut
    run.open_tab()
    yield run
    assert len(shut()) == 1, "a tab that the command opened stayed open"


def test_eight_pages_are_filled_and_confirmed_by_one_command(run, lt):
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "8 of 8" in r.stdout and "report: " in r.stdout and len(r.stdout.encode()) <= 1500
    assert sorted(lt.answers) == list(range(1, 9)) and "Draft p8-80" in lt.answers[8]
    assert lt.commits == 0


def test_a_lost_save_goes_to_the_user_and_the_same_command_completes(run, lt):
    lt.fail.append(1)
    r = run()
    assert r.returncode == 2, r.stdout + r.stderr
    assert "0 of 8" in r.stdout and "unsaved work" in r.stdout and "p1-10 page 1: unconfirmed" in r.stdout
    assert lt.answers == {} and set(lt.loads) == {1}
    assert len(run.shut()) == 1
    run.open_tab()
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(lt.answers) == list(range(1, 9)) and lt.commits == 0
