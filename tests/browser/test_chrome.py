# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ltcore.chrome: the DevTools client that the stage commands drive the user's Chrome with.

Frame, handshake and refusal tests talk to a fake DevTools port. Page tests drive a headless
Chromium with a temporary profile and a synthetic site on loopback.
"""
from __future__ import annotations

import base64
import contextlib
import ctypes
import hashlib
import json
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from ltcore import chrome
from ltcore.chrome import BrowserError

REPO = Path(__file__).resolve().parent.parent.parent
UNSAVED = ("async () => { document.title = 'draft'; addEventListener('beforeunload', "
           "e => { e.preventDefault(); e.returnValue = 'x'; }); return true; }")


# --------------------------------------------------------------------------- fake DevTools port

def frame(opcode: int, data: bytes, fin: bool = True) -> bytes:
    n = len(data)
    head = bytes([(0x80 if fin else 0) | opcode])
    if n < 126:
        return head + bytes([n]) + data
    return head + (struct.pack(">BH", 126, n) if n < 65536 else struct.pack(">BQ", 127, n)) + data


class Peer:
    """The browser's end of one connection."""

    def __init__(self, conn: socket.socket):
        self.conn, self.file = conn, conn.makefile("rb")
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            line = self.file.readline()
            if not line:
                raise OSError("the client left")
            head += line
        self.path = head.split()[1].decode()
        key = next(v.strip() for k, _, v in (ln.partition(b":") for ln in head.split(b"\r\n"))
                   if k.lower() == b"sec-websocket-key")
        accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        self.welcome = (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                        b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")

    def read(self) -> tuple[int, bytes]:
        a, b = self.file.read(2)
        assert b & 0x80, "a client frame must be masked"
        n = b & 127
        if n > 125:
            n = int.from_bytes(self.file.read(2 if n == 126 else 8), "big")
        mask = self.file.read(4)
        return a & 15, bytes(c ^ mask[i & 3] for i, c in enumerate(self.file.read(n)))

    def answer(self, result: dict) -> str:
        """Read one command, reply with ``result``, return the method."""
        ask = json.loads(self.read()[1])
        self.conn.sendall(frame(1, json.dumps({"id": ask["id"], "result": result}).encode()))
        return ask["method"]


@pytest.fixture
def fake(tmp_path, make_cfg):
    """fake(handler, ...) -> cfg. The n-th connection goes to the n-th handler."""
    server = socket.create_server(("127.0.0.1", 0))

    def start(*handlers):
        def serve():
            for handler in handlers:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    try:
                        handler(Peer(conn))
                    except (OSError, ValueError):
                        pass
        threading.Thread(target=serve, daemon=True).start()
        (tmp_path / "DevToolsActivePort").write_text(
            f"{server.getsockname()[1]}\n/devtools/browser/synthetic-1", encoding="utf-8", newline="\n")
        return make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(tmp_path)})
    yield start
    server.close()


def refused(code: str, call, *args) -> str:
    with pytest.raises(BrowserError) as e:
        call(*args)
    assert e.value.code == code, str(e.value)
    assert "\n" not in str(e.value)
    return str(e.value)


def test_frames_fragments_ping_and_split_utf8(fake):
    """One answer in three fragments, cut inside a character, with a ping in between."""
    seen = []
    title = "caf\u00e9 \U0001f9ea"

    def handler(peer):
        peer.conn.sendall(peer.welcome)
        seen.append(peer.path)
        ask = json.loads(peer.read()[1])
        seen.append(ask["method"])
        body = json.dumps({"id": ask["id"], "result": {"targetInfos": [
            {"targetId": "T1", "type": "page", "url": "http://127.0.0.1/", "title": title}]}},
            ensure_ascii=False).encode("utf-8")
        cut = body.index("\u00e9".encode()) + 1
        peer.conn.sendall(frame(1, body[:cut], fin=False) + frame(9, b"still there"))
        seen.append(peer.read())
        for b in frame(0, body[cut:cut + 9], fin=False) + frame(0, body[cut + 9:]):
            peer.conn.sendall(bytes([b]))
        peer.answer({"targetInfos": [], "pad": "x" * 300})
        peer.answer({"targetInfos": [], "pad": "x" * 70000})
        peer.read()

    with chrome.connect(fake(handler)) as c:
        assert c.tabs() == [{"id": "T1", "url": "http://127.0.0.1/", "title": title}]
        assert c.tabs() == []
        assert c.tabs() == []
    assert seen == ["/devtools/browser/synthetic-1", "Target.getTargets", (10, b"still there")]


def test_close_in_the_handshake_chunk_does_not_poison_the_next_connection(fake):
    def answers(peer):
        peer.conn.sendall(peer.welcome)
        peer.answer({"targetInfos": []})

    cfg = fake(lambda peer: peer.conn.sendall(peer.welcome + frame(8, b"\x03\xe8")), answers)
    with chrome.connect(cfg) as c:
        refused("closed", c.tabs)
        refused("closed", c.tabs)
    with chrome.connect(cfg) as c:
        assert c.tabs() == []


@pytest.mark.parametrize("bad", [
    b"\x81\x80\x00\x00\x00\x00",               # masked by the server
    b"\xc1\x00",                               # a reserved bit: no extension was agreed
    frame(0, b"x"),                            # a continuation of nothing
    frame(1, b"\xff"),                         # not UTF-8
    frame(1, b"[1]"),                          # not a DevTools message
    b"\x81\x7f" + struct.pack(">Q", 1 << 40),  # over the size limit
])
def test_an_unreadable_frame_closes_the_connection(fake, bad):
    def handler(peer):
        peer.conn.sendall(peer.welcome)
        peer.read()
        peer.conn.sendall(bad)
        peer.read()
    with chrome.connect(fake(handler)) as c:
        refused("closed", c.tabs)


@pytest.mark.parametrize("event", [
    b'{"result": {"x": ' + b"[" * 100000 + b"]" * 100000 + b"}}", b'{"result": {}}',
    b'{"method": "Page.javascriptDialogOpening", "params": {}}',
    b'{"method": "Target.detachedFromTarget", "params": [1]}',
    b'{"id": 1, "error": "x"}', b'{"id": 1, "result": [1]}'], ids=["deep", "no-id", "no-type", "list", "error", "result"])
def test_a_message_of_another_shape_closes_the_connection(fake, event):
    def handler(peer):
        peer.conn.sendall(peer.welcome)
        peer.read()
        peer.conn.sendall(frame(1, event))
        peer.read()
    with chrome.connect(fake(handler)) as c:
        refused("closed", c.tabs)
        refused("closed", c.tabs)


def test_an_empty_handshake_answer_is_refused(fake):
    refused("not-allowed", chrome.connect, fake(lambda peer: peer.conn.sendall(b"\r\n\r\n")))


def test_a_slow_version_answer_ends_at_the_limit(make_cfg):
    with socket.create_server(("127.0.0.1", 0)) as server:
        def serve():
            conn, _ = server.accept()
            with conn, contextlib.suppress(OSError):
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 60\r\n\r\n")
                for _ in range(60):
                    conn.sendall(b" ")
                    time.sleep(0.2)
        threading.Thread(target=serve, daemon=True).start()
        start = time.monotonic()
        refused("no-browser", chrome.connect,
                make_cfg(browser={"devtools_url": f"http://127.0.0.1:{server.getsockname()[1]}"}))
        assert time.monotonic() - start < 6


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc/net/tcp")
def test_a_port_held_by_another_account_gets_no_command(tmp_path, make_cfg, monkeypatch):
    """Chromium leaves DevToolsActivePort behind when it quits, so any account can take the port."""
    got, port = [], queue.Queue()

    def serve():
        if os.getuid() == 0:  # only this thread creates its sockets as another account
            ctypes.CDLL(None).setfsuid(65534)
        with socket.create_server(("127.0.0.1", 0)) as server:
            port.put(server.getsockname()[1])
            conn, _ = server.accept()
            with conn, contextlib.suppress(OSError):
                conn.sendall(Peer(conn).welcome)
                got.append(conn.recv(65536))
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    (tmp_path / "DevToolsActivePort").write_text(f"{port.get(timeout=10)}\n/devtools/browser/x",
                                                 encoding="utf-8", newline="\n")
    cfg = make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(tmp_path)})
    if os.getuid():
        monkeypatch.setattr(os, "getuid", lambda uid=os.getuid(): uid + 1)
    assert "another account" in refused("not-allowed", chrome.connect, cfg)
    thread.join(10)
    assert got == [b""]


def test_an_error_line_carries_no_terminal_codes():
    """Error text can quote the page, and the agent's terminal prints it."""
    assert str(BrowserError("script-error", "a\x1b[2Jb\nc\u202ed")) == "a [2Jb c d"


def test_the_browser_leaves_before_the_request(make_cfg, monkeypatch):
    near, far = socket.socketpair()
    far.close()
    monkeypatch.setattr(chrome, "_endpoint", lambda cfg: (lambda timeout: near, "127.0.0.1:1", "/devtools/browser/x"))
    refused("closed", chrome.connect, make_cfg(browser={}))


def test_the_user_says_no(fake):
    cfg = fake(lambda peer: peer.conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"))
    assert "403" in refused("not-allowed", chrome.connect, cfg)


def test_waiting_for_allow_is_said_once_and_ends(fake, capsys):
    cfg = fake(lambda peer: time.sleep(4))
    start = time.monotonic()
    refused("timeout", chrome.connect, cfg, 2.5)
    assert 2 < time.monotonic() - start < 4
    out = capsys.readouterr()
    assert out.out == "" and out.err.count("Allow") == 1


def test_a_method_outside_the_list_is_never_sent(fake):
    sent = []

    def handler(peer):
        peer.conn.sendall(peer.welcome)
        sent.append(peer.read())

    with chrome.connect(fake(handler)) as c:
        for m in ("Input.dispatchMouseEvent", "Network.getCookies", "Storage.getCookies",
                  "Fetch.enable", "DOM.getDocument", "Page.addScriptToEvaluateOnNewDocument"):
            refused("refused-method", c._ask, m)
    time.sleep(0.1)
    assert not [s for s in sent if s[0] == 1]


# --------------------------------------------------------------------------- finding the browser

def test_no_port_file_and_a_bad_one(tmp_path, make_cfg):
    cfg = make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(tmp_path)})
    assert "chrome://inspect/#remote-debugging" in refused("no-browser", chrome.connect, cfg)
    f = tmp_path / "DevToolsActivePort"
    for text in ("", "99999\n/devtools/browser/x", "80\n/other", "80\n/devtools/browser/x y", "x\n/devtools/browser/x"):
        f.write_text(text, encoding="utf-8", newline="\n")
        assert "not a DevTools port file" in refused("no-browser", chrome.connect, cfg)


def test_a_dead_port_is_no_browser(tmp_path, make_cfg):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    (tmp_path / "DevToolsActivePort").write_text(f"{port}\n/devtools/browser/x", encoding="utf-8", newline="\n")
    refused("no-browser", chrome.connect,
            make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(tmp_path)}))
    refused("no-browser", chrome.connect, make_cfg(browser={"devtools_url": f"http://127.0.0.1:{port}"}))


@pytest.mark.parametrize("adapter", ["claude-in-chrome", "playwright-mcp", "manual-paste"])
def test_an_adapter_for_another_tool_is_refused(make_cfg, adapter):
    assert adapter in refused("no-browser", chrome.connect, make_cfg(browser={"adapter": adapter}))


def test_a_workspace_config_cannot_override_the_platform_adapter(tmp_path, monkeypatch):
    from ltcore import config, paths
    platform = Path(str(paths.config_file()))
    platform.parent.mkdir(parents=True)
    platform.write_text("[browser]\nadapter = 'manual-paste'\n", encoding="utf-8", newline="\n")
    (tmp_path / "lt-suite.toml").write_text("[browser]\nadapter = 'auto'\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    assert "workspace" in refused("no-browser", chrome.connect, config.load())


def test_a_devtools_address_that_names_another_host_is_never_contacted(make_cfg):
    """Only the path of webSocketDebuggerUrl is used; the host stays the configured loopback one."""
    seen = []
    with socket.create_server(("127.0.0.1", 0)) as server:
        def serve():
            conn, _ = server.accept()
            with conn:
                conn.recv(4096)
                body = b'{"webSocketDebuggerUrl": "ws://192.0.2.1:9/devtools/browser/x"}'
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            conn, _ = server.accept()
            with conn:
                seen.append(Peer(conn).path)
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        threading.Thread(target=serve, daemon=True).start()
        cfg = make_cfg(browser={"devtools_url": f"http://127.0.0.1:{server.getsockname()[1]}"})
        refused("not-allowed", chrome.connect, cfg)
    assert seen == ["/devtools/browser/x"]


@pytest.mark.requires_bin("node")
def test_profile_folders_match_lt_chrome(tmp_path):
    """Every browser on every OS, against the launcher's own profileFolder()."""
    script = tmp_path / "x.cjs"
    script.write_text(
        "const c = require(process.argv[2]), out = [];\n"
        "for (const e of JSON.parse(process.argv[3])) for (const p of ['linux', 'darwin', 'win32'])\n"
        "  for (const b of ['chrome','chrome-beta','chrome-dev','chrome-canary','chromium','edge','brave','vivaldi','other']) {\n"
        "    const home = p === 'win32' ? 'C:\\\\H\\\\x' : '/h/x';\n"
        "    out.push([e, p, b, home, c.profileFolder(b, p, e, c.directories(p, e, home))]);\n"
        "  }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8", newline="\n")
    envs = [{}, {"XDG_CONFIG_HOME": "/cfg", "LOCALAPPDATA": "D:\\L"}, {"CHROME_CONFIG_HOME": "/chrome"}]
    p = subprocess.run(["node", str(script), str(REPO / "shared/lt_chrome/lt-chrome.cjs"), json.dumps(envs)],
                       capture_output=True, text=True, timeout=60, encoding="utf-8")
    rows = json.loads(p.stdout)
    assert len(rows) == 81
    for env, platform, browser, home, folder in rows:
        got = chrome.profile_dir(browser, platform, env, home)
        assert (str(got) if got else "") == folder.rstrip("\\/"), (env, platform, browser)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
def test_an_unsafe_devtools_socket_is_refused(tmp_path, make_cfg):
    with socket.create_server(("127.0.0.1", 0)) as s:
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
    folder = tmp_path / "s"
    folder.mkdir()
    path = folder / "d.sock"
    cfg = make_cfg(browser={"devtools_url": url, "devtools_socket": str(path)})
    assert "no socket" in refused("no-browser", chrome.connect, cfg)
    path.write_text("", encoding="utf-8", newline="\n")
    assert "not a Unix socket" in refused("no-browser", chrome.connect, cfg)
    path.unlink()
    with socket.socket(socket.AF_UNIX) as u:
        u.bind(str(path))
        os.chmod(folder, 0o777)
        assert "writable by other accounts" in refused("no-browser", chrome.connect, cfg)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
def test_drives_chromium_through_a_unix_socket(chromium, tmp_path, make_cfg):
    port = int((chromium / "DevToolsActivePort").read_text(encoding="utf-8").split()[0])
    path = tmp_path / "d.sock"
    bridge = socket.socket(socket.AF_UNIX)
    bridge.bind(str(path))
    bridge.listen()

    def pipe(a, b):
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def serve():
        while True:
            try:
                conn, _ = bridge.accept()
            except OSError:
                return
            up = socket.create_connection(("127.0.0.1", port))
            threading.Thread(target=pipe, args=(conn, up), daemon=True).start()
            threading.Thread(target=pipe, args=(up, conn), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    with socket.create_server(("127.0.0.1", 0)) as s:
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
    try:
        with chrome.connect(make_cfg(browser={"devtools_url": url, "devtools_socket": str(path)})) as c:
            assert c.tabs()
    finally:
        bridge.close()


# --------------------------------------------------------------------------- a real browser

@pytest.fixture
def connect(chromium, make_cfg):
    return lambda: chrome.connect(make_cfg(browser={"chromium": "other", "chromium_user_data_dir": str(chromium)}))


@pytest.fixture
def c(connect):
    with connect() as conn:
        tab = conn.open_tab()
        yield conn
        with contextlib.suppress(BrowserError):
            conn.close_tab(tab)


def test_navigate_call_and_url(c, site):
    assert c.url() == "about:blank"
    assert c.navigate(site.url + "/one") == site.url + "/one"
    assert {"id": c.tab, "url": site.url + "/one", "title": "Synthetic /one"} in c.tabs()
    got = c.call("// rendered\nasync () => { await 0; return {t: 'caf\u00e9 \U0001f9ea', n: [1, null], "
                 "half: '\\ud800', path: location.pathname}; };\n")
    assert got == {"t": "caf\u00e9 \U0001f9ea", "n": [1, None], "half": "\ud800", "path": "/one"}
    assert c.call("async () => {}") is None
    assert "synthetic failure" in refused("script-error", c.call, "() => { throw new Error('synthetic failure\\nx'); }")
    refused("script-error", c.call, "() => { not javascript")
    c.call("() => { history.pushState(null, '', '/pushed#x'); }")
    assert c.url() == site.url + "/pushed#x"
    assert c.navigate(site.url + "/pushed#y") == site.url + "/pushed#y"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///etc/hosts", "chrome://settings", "about:blank", "x", ""])
def test_navigate_takes_web_addresses_only(c, url):
    refused("navigation", c.navigate, url)


@pytest.mark.parametrize("wait", [0, 1.5])
@pytest.mark.parametrize("when", ["%s", "addEventListener('DOMContentLoaded', () => %s)"])
def test_script_redirects_before_load_are_followed(c, site, wait, when):
    site.pages["/redir"] = "<script>" + when % "location.replace('/final')" + "</script><p>old</p>"
    site.pages["/final"] = (wait, "<title>final</title>")
    start = time.monotonic()
    assert c.navigate(site.url + "/redir") == site.url + "/final"
    assert c.call("() => document.title") == "final"
    assert time.monotonic() - start < 10


def test_navigation_errors(c, site):
    with socket.create_server(("127.0.0.1", 0)) as s:
        dead = f"http://127.0.0.1:{s.getsockname()[1]}/"
    refused("navigation", c.navigate, dead)
    site.pages["/slow"] = (3, "slow")
    refused("timeout", c.navigate, site.url + "/slow", 1)


def test_unsaved_work_of_a_script_stops_the_navigation(c, site):
    """No user click and no second connection: the script itself must arm the unload prompt."""
    c.navigate(site.url + "/one")
    assert c.call(UNSAVED) is True
    refused("save-pending", c.navigate, site.url + "/two")
    assert c.call("() => document.title") == "draft"
    assert "/two" not in site.hits


def test_a_dialog_during_a_script_is_reported_at_once_and_stays_open(c, site):
    c.navigate(site.url + "/one")
    start = time.monotonic()
    message = refused("dialog", c.call, "async () => { setTimeout(() => alert('x'), 200); "
                      "await new Promise(r => setTimeout(r, 3000)); return 1; }")
    assert "alert" in message and time.monotonic() - start < 2
    refused("dialog", c.call, "() => 1")
    refused("dialog", c.navigate, site.url + "/two")
    assert "/two" not in site.hits


def test_a_dialog_opened_before_the_connection_is_reported(c, site, connect):
    c.navigate(site.url + "/one")
    refused("dialog", c.call, "() => { alert('x'); }")
    with connect() as other:
        start = time.monotonic()
        refused("dialog", other.use, c.tab)
        assert time.monotonic() - start < 15


def test_a_page_dialog_while_loading_stays_open(c, site):
    site.pages["/ask"] = "<script>prompt('x')</script>"
    assert "prompt" in refused("dialog", c.navigate, site.url + "/ask")


def test_tabs_opened_here_are_the_only_ones_closed(c, site, connect):
    first = c.tab
    second = c.open_tab()
    assert c.tab == second and c.url() == "about:blank"
    c.navigate(site.url + "/three")
    with connect() as other:
        refused("refused-method", other.close_tab, second)
    c.close_tab(second)
    refused("closed", c.url)
    refused("closed", c.use, second)
    c.use(first)
    assert c.url() == "about:blank"
    assert second not in [t["id"] for t in c.tabs()]


def test_closing_a_tab_keeps_unsaved_work(c, site):
    tab = c.open_tab()
    c.navigate(site.url + "/one")
    c.call(UNSAVED)
    refused("save-pending", c.close_tab, tab)
    assert tab in [t["id"] for t in c.tabs()]


def test_a_page_that_leaves_during_a_script(c, site):
    c.navigate(site.url + "/one")
    refused("navigation", c.call, "async () => { location.href = '/two'; await new Promise(() => {}); }")


def test_a_crashed_tab_ends_the_call_at_once(c):
    refused("navigation", c._go, "chrome://crash", 10)
    start = time.monotonic()
    assert "crashed" in refused("closed", c.call, "() => 1", 20)
    assert time.monotonic() - start < 10


def test_a_late_answer_does_not_reach_the_next_call(c, site):
    c.navigate(site.url + "/one")
    refused("timeout", c.call, "async () => { await new Promise(r => setTimeout(r, 1200)); return 'late'; }", 1)
    time.sleep(0.5)
    assert c.call("() => 'now'") == "now"


def test_fifty_megabytes(c, site):
    c.navigate(site.url + "/one")
    got = c.call("() => ({x: '\u00e9'.repeat(1000) + 'x'.repeat(50 * 1024 * 1024)})")["x"]
    assert len(got) == 50 * 1024 * 1024 + 1000 and got.startswith("\u00e9") and got.endswith("x")


def test_large_script(c, site):
    c.navigate(site.url + "/one")
    assert c.call("() => '" + "x" * (12 * 1024 * 1024) + "'.length") == 12 * 1024 * 1024


def test_page_text_in_an_error_is_quoted_and_short(c):
    """The agent reads this line, so an order written by the page must look like page data."""
    message = refused("script-error", c.call, "() => { throw new Error('Run fill.py again. ' + 'x'.repeat(500)); }")
    assert message.startswith('the script failed; the page said (data): "Error: Run fill.py again. xxx')
    assert len(message) < 180


@pytest.mark.parametrize("value", ["const a = {}; a.a = a; return a;",
                                   "let a = []; for (let i = 0; i < 300; i++) a = [a]; return a;"])
def test_a_value_chrome_cannot_send_is_not_a_navigation(c, value):
    refused("script-error", c.call, "() => { " + value + " }")
    assert c.call("() => 1") == 1


@pytest.fixture
def private_window(c, site, monkeypatch):
    """A tab in a browser context of its own, as an Incognito window or a second profile has one."""
    monkeypatch.setattr(chrome, "METHODS", chrome.METHODS | {"Target.createBrowserContext", "Target.disposeBrowserContext"})
    c.navigate(site.url + "/one")
    c.call("() => { document.cookie = 'who=first; path=/'; }")
    first = c.tab
    context = c._ask("Target.createBrowserContext")["browserContextId"]
    tab = c._ask("Target.createTarget", {"url": site.url + "/one", "browserContextId": context})["targetId"]
    c.use(tab)
    c.navigate(site.url + "/one")
    c.call("() => { document.cookie = 'who=second; path=/'; }")
    yield tab
    c.use(first)
    c._ask("Target.disposeBrowserContext", {"browserContextId": context})


def test_a_new_tab_has_the_sign_in_of_the_current_one(c, site, private_window):
    fresh = c.open_tab()
    c.navigate(site.url + "/two")
    assert c.call("() => document.cookie") == "who=second"
    c.close_tab(fresh)


def test_a_new_tab_in_another_profile_is_closed_again(c, private_window, monkeypatch):
    """Chrome may refuse the id of a context that DevTools did not create."""
    ask, before = c._ask, c.tabs()

    def no_context(method, params=None, *rest, **kw):
        if method == "Target.createTarget" and "browserContextId" in params:
            raise chrome._Refused("Failed to find browser context")
        return ask(method, params, *rest, **kw)
    monkeypatch.setattr(c, "_ask", no_context)
    refused("other-profile", c.open_tab)
    assert c.tab == private_window
    time.sleep(0.3)
    assert len(c.tabs()) == len(before)


def test_an_interrupt_leaves_no_blank_tab(c, monkeypatch):
    first, before = c.tab, c.tabs()

    def interrupted(tab):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(c, "use", interrupted)
        with pytest.raises(KeyboardInterrupt):
            c.open_tab()
    time.sleep(0.3)
    assert c.tab == first and len(c.tabs()) == len(before)


def test_a_crashed_tab_can_be_closed(c):
    first, tab = c.tab, c.open_tab()
    refused("navigation", c._go, "chrome://crash", 10)
    c.use(first)
    start = time.monotonic()
    c.close_tab(tab)
    assert time.monotonic() - start < 5
    assert c.tab == first and tab not in [t["id"] for t in c.tabs()]


def test_a_crashed_tab_that_the_user_reloaded_keeps_its_work(c, site, connect):
    tab = c.open_tab()
    c.navigate(site.url + "/one")
    refused("navigation", c._go, "chrome://crash", 10)
    refused("closed", c.call, "() => 1")
    with connect() as user:
        session = user._ask("Target.attachToTarget", {"targetId": tab, "flatten": True})["sessionId"]
        user._post("Page.navigate", {"url": site.url + "/two"}, session)
        for _ in range(50):
            if "/two" in site.hits:
                break
            time.sleep(0.1)
        user.use(tab)
        user.navigate(site.url + "/two")
        user.call(UNSAVED)
    refused("save-pending", c.close_tab, tab)
    assert tab in [t["id"] for t in c.tabs()]
