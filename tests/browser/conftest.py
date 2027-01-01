# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A headless Chromium with a temporary profile, and a synthetic site on loopback."""
from __future__ import annotations

import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from ltcore import config


def find_chromium() -> str | None:
    found = [os.environ.get("LT_TEST_CHROMIUM", ""), "/opt/pw-browsers/chromium"]
    root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright")
    for folder in sorted(root.glob("chromium-*")):
        found += [str(folder / d / "chrome") for d in ("chrome-linux64", "chrome-linux")]
    return next((f for f in found if f and os.path.isfile(f)), None)


@pytest.fixture(scope="session")
def chromium(tmp_path_factory):
    """The profile folder of a running headless Chromium."""
    exe = find_chromium()
    if exe is None:
        pytest.skip("no Chromium found; set LT_TEST_CHROMIUM")
    profile = tmp_path_factory.mktemp("profile")
    proc = subprocess.Popen(
        [exe, "--headless", "--no-sandbox", "--no-first-run", "--remote-debugging-port=0",
         f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "HOME": str(profile)})
    try:
        port_file = profile / "DevToolsActivePort"
        for _ in range(300):
            if port_file.is_file() and "\n" in port_file.read_text(encoding="utf-8"):
                break
            time.sleep(0.1)
        else:
            pytest.fail("Chromium wrote no DevToolsActivePort")
        yield profile
    finally:
        proc.kill()
        proc.wait()


@pytest.fixture
def make_cfg(tmp_path):
    """make_cfg(browser={...}, lt={...}) -> a validated ltcore Config."""
    def make(**tables):
        lines = []
        for table, values in tables.items():
            lines += [f"[{table}]"] + [f"{k} = '{v}'" for k, v in values.items()]
        f = tmp_path / "config.toml"
        f.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return config.load(f)
    return make


@pytest.fixture
def site():
    """site.pages maps a path to HTML, or to (seconds to wait, HTML). site.hits lists requests."""
    state = SimpleNamespace(pages={}, redirects={}, hits=[])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server naming)
            path = self.path.partition("?")[0]
            state.hits.append(path)
            if path in state.redirects:
                self.send_response(302)
                self.send_header("Location", state.redirects[path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            page = state.pages.get(path, f"<title>Synthetic {path}</title><p>page</p>")
            if isinstance(page, tuple):
                time.sleep(page[0])
                page = page[1]
            body = page.encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass  # the tab left before a slow page was ready

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield state
    server.shutdown()
    server.server_close()
