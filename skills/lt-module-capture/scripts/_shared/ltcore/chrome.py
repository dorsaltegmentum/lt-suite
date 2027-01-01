# Generated from shared/ltcore/chrome.py by tools/sync_shared.py. Edit the source.
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Drive the user's signed-in Chrome over the DevTools protocol, without Node or an MCP server.

connect() finds the browser as shared/lt_chrome/lt-chrome.cjs does, from the same config keys:
browser.devtools_url (with browser.devtools_socket) or the DevToolsActivePort file in the
profile folder of browser.chromium. It talks to loopback addresses only. One connection is one
WebSocket, and Chrome asks the user once to allow it. Chromium leaves DevToolsActivePort behind
when it quits, and then any account on the machine can take the port. On Linux connect() refuses a
port that another account answers; macOS and Windows do not show that here, so it is not checked.

Every command goes through Chrome._post(), which sends only the methods in METHODS. That list
has no click, key, network, storage or cookie method (safety rule 7). Scripts run with a user
gesture: without one Chrome skips the page's beforeunload prompt, and a navigation would drop
an unsaved answer silently.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import stat
import struct
import sys
import time
from pathlib import Path, PurePath
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

from ltcore import paths

NEEDS: list[str] = []

METHODS = frozenset({
    "Target.getTargets", "Target.attachToTarget", "Target.detachFromTarget", "Target.createTarget",
    "Target.closeTarget", "Page.enable", "Page.setLifecycleEventsEnabled", "Page.navigate",
    "Page.handleJavaScriptDialog", "Page.getFrameTree", "Runtime.enable", "Runtime.evaluate",
    "Browser.getVersion",
    # A hidden tab runs no animation frame, so a page that paints on one never gets its root and
    # the guard refuses it. lt-chrome sends this method for the same reason.
    "Emulation.setFocusEmulationEnabled"})
OTHER_TOOLS = ("claude-in-chrome", "playwright-mcp", "manual-paste")
CALL_S = 30
MESSAGE_MAX = 256 * 1024 * 1024
WS_PATH = re.compile(r"/devtools/browser/[A-Za-z0-9-]+")
REMOTE = "chrome://inspect/#remote-debugging"


class BrowserError(Exception):
    """One line for the user; ``code`` is one of no-browser, not-allowed, closed, timeout, dialog,
    save-pending, navigation, script-error, other-profile, refused-method."""

    def __init__(self, code: str, message: str):
        # The text can quote the page, so control characters never reach the terminal.
        super().__init__(" ".join("".join(c if c.isprintable() else " " for c in message).split())[:600])
        self.code = code


# --------------------------------------------------------------------------- find the browser

def profile_dir(browser: str, platform: str | None = None, environ: Mapping[str, str] | None = None,
                home: str | None = None) -> PurePath | None:
    """The user data folder of a browser.chromium value; None for ``other``."""
    plat = paths.platform_name(platform)
    # A host that fills no placeholder passes "${NAME}" through; lt-chrome drops such values too.
    env = {k: v for k, v in (os.environ if environ is None else environ).items() if "$" not in v}
    column = ("linux", "darwin", "win32").index(plat)
    names = {
        "chrome": ("google-chrome", "Google/Chrome", "Google/Chrome"),
        "chrome-beta": ("google-chrome-beta", "Google/Chrome Beta", "Google/Chrome Beta"),
        "chrome-dev": ("google-chrome-unstable", "Google/Chrome Dev", "Google/Chrome Dev"),
        "chrome-canary": ("google-chrome-canary", "Google/Chrome Canary", "Google/Chrome SxS"),
        "chromium": ("chromium", "Chromium", "Chromium"),
        "edge": ("microsoft-edge", "Microsoft Edge", "Microsoft/Edge"),
        "brave": ("BraveSoftware/Brave-Browser",) * 3,
        "vivaldi": ("vivaldi", "Vivaldi", "Vivaldi"),
    }
    if browser not in names:
        return None
    if plat == "win32":
        return paths.cache_dir(plat, env, home).parent.parent / names[browser][column] / "User Data"
    base = paths.config_dir(plat, env, home).parent
    if plat == "linux" and browser.startswith("chrome") and browser != "chromium":
        base = type(base)(env.get("CHROME_CONFIG_HOME") or base)
    return base / names[browser][column]


def _check_adapter(cfg) -> None:
    adapter = cfg.get("browser.adapter", "auto")
    if adapter in OTHER_TOOLS:
        raise BrowserError("no-browser", f"browser.adapter is {adapter}, so this command does not open Chrome; "
                                         "use that tool, or set browser.adapter to auto")
    if cfg.source.startswith("cwd "):
        from ltcore import config
        platform = Path(str(paths.config_file()))
        try:
            chosen = config.read_toml(platform).get("browser", {}).get("adapter") if platform.is_file() else None
        except config.ConfigError as exc:
            raise BrowserError("no-browser", str(exc)) from None
        if chosen in OTHER_TOOLS:
            raise BrowserError("no-browser", f"the platform config chose {chosen}; a workspace "
                                             "lt-suite.toml cannot switch this command to Chrome")


def _hang_up(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _answers(opener: Callable[[float], socket.socket], host: str, timeout: float) -> str | None:
    """The WebSocket path from GET /json/version, or None. No HTTP proxy setting applies."""
    import http.client
    import threading
    conn = http.client.HTTPConnection("127.0.0.1", timeout=timeout)
    limit = None
    try:
        sock = conn.sock = opener(timeout)
        # The socket's own timeout starts again with every byte; this one ends the whole exchange.
        limit = threading.Timer(timeout, _hang_up, (sock,))
        limit.start()
        conn.request("GET", "/json/version", headers={"Host": host})
        reply = conn.getresponse()
        doc = json.loads(reply.read(65536)) if reply.status == 200 else {}
        path = urlsplit(doc.get("webSocketDebuggerUrl", "")).path
    except (OSError, ValueError, AttributeError, TypeError, RecursionError, http.client.HTTPException):
        return None
    finally:
        if limit:
            limit.cancel()
        conn.close()
    return path if WS_PATH.fullmatch(path) else None


def _socket_unsafe(path: str) -> str:
    """Why another account could stand behind this Unix socket; "" when none could."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return (f"the DevTools port does not answer here and no socket exists at {path}; start the host "
                "socket proxy and mount the socket into this sandbox")
    except OSError as exc:
        return f"{path} cannot be checked ({exc.strerror})"
    if not stat.S_ISSOCK(st.st_mode):
        return f"{path} is not a Unix socket"
    if st.st_uid != os.getuid():
        return f"{path} belongs to another account (uid {st.st_uid})"
    try:  # inside a user namespace, root and every unmapped account show as the overflow uid
        overflow = int(Path("/proc/sys/kernel/overflowuid").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        overflow = 65534
    folders: dict[Path, None] = {}
    for start in (Path(path).parent, Path(os.path.realpath(os.path.dirname(path))), Path(os.path.realpath(path)).parent):
        folders.update(dict.fromkeys((start, *start.parents)))
    for folder in folders:
        try:
            info = os.stat(folder)
        except OSError as exc:
            return f"{folder} cannot be checked ({exc.strerror})"
        if info.st_uid not in (os.getuid(), 0, overflow):
            return f"{folder} belongs to another account (uid {info.st_uid})"
        if info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
            return f"{folder} is writable by other accounts; keep the socket in a folder only your account can change"
    return ""


def _endpoint(cfg) -> tuple[Callable[[float], socket.socket], str, str]:
    """(open a socket, Host header, WebSocket path) of the configured browser."""
    url = cfg.get("browser.devtools_url", "")
    if url:
        m = re.fullmatch(r"http://(127\.0\.0\.1|\[::1\]):([0-9]{1,5})/?", url)
        if not m or not 1 <= int(m[2]) <= 65535:
            raise BrowserError("no-browser", "browser.devtools_url: value hidden; use a loopback http address "
                                             "with port 1 to 65535")
        address, host = (m[1].strip("[]"), int(m[2])), f"{m[1]}:{m[2]}"
        path = cfg.get("browser.devtools_socket", "")

        def tcp(timeout: float) -> socket.socket:
            return socket.create_connection(address, timeout)

        def unix(timeout: float) -> socket.socket:
            s = socket.socket(socket.AF_UNIX)
            try:
                s.settimeout(timeout)
                s.connect(path)
            except BaseException:
                s.close()
                raise
            return s

        if path and sys.platform == "win32":
            raise BrowserError("no-browser", "browser.devtools_socket works on Linux and macOS only")
        ws = _answers(tcp, host, 1 if path else 3)
        if ws:
            return tcp, host, ws
        if not path:
            raise BrowserError("no-browser", "no DevTools answer on browser.devtools_url; start the browser "
                                             "with its DevTools port")
        unsafe = _socket_unsafe(path)
        if unsafe:
            raise BrowserError("no-browser", f"browser.devtools_socket: {unsafe}")
        ws = _answers(unix, host, 3)
        if not ws:
            raise BrowserError("no-browser", f"browser.devtools_socket: the socket at {path} does not reach a "
                                             "DevTools listener; start the browser with its DevTools port")
        return unix, host, ws
    folder = cfg.get("browser.chromium_user_data_dir", "") or profile_dir(cfg.get("browser.chromium", "chrome"))
    if not folder:
        raise BrowserError("no-browser", "browser.chromium_user_data_dir is required for browser.chromium other")
    file = Path(str(folder)) / "DevToolsActivePort"
    try:
        lines = file.read_text(encoding="utf-8").split("\n")
    except OSError as exc:
        raise BrowserError("no-browser", f"cannot read {file} ({exc.strerror}); start the browser and turn on "
                                         f"remote debugging at {REMOTE}") from None
    except UnicodeDecodeError:
        lines = []
    port, ws = (lines + ["", ""])[0].strip(), (lines + ["", ""])[1].strip()
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535 or not WS_PATH.fullmatch(ws):
        raise BrowserError("no-browser", f"{file} is not a DevTools port file; restart the browser")
    return lambda timeout: socket.create_connection(("127.0.0.1", int(port)), timeout), f"127.0.0.1:{port}", ws


# --------------------------------------------------------------------------- WebSocket

def _closed(why: str = "the browser closed the DevTools connection") -> BrowserError:
    return BrowserError("closed", why)


class _WebSocket:
    """Client frames over one socket. Bytes of an unfinished frame survive a timeout."""

    def __init__(self, sock: socket.socket, host: str, path: str, timeout: float):
        self.sock, self.buf, self.parts, self.size = sock, bytearray(), [], 0
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        accept = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
        end, said = time.monotonic() + timeout, False
        sock.settimeout(CALL_S)
        sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
        while b"\r\n\r\n" not in self.buf:
            try:
                self._fill(end if said else min(end, time.monotonic() + 1))
            except TimeoutError:
                if time.monotonic() >= end:
                    raise BrowserError("timeout", f"the browser did not accept the DevTools connection in {timeout:g} s; "
                                                  "answer its remote debugging prompt with Allow, then retry") from None
                said = True
                print("Waiting for the browser: click Allow in its remote debugging prompt.", file=sys.stderr, flush=True)
            if len(self.buf) > 65536 and b"\r\n\r\n" not in self.buf:
                raise BrowserError("no-browser", "the DevTools port sent no WebSocket answer")
        at = self.buf.index(b"\r\n\r\n")
        head = self.buf[:at].decode("latin-1")
        del self.buf[:at + 4]
        got = re.search(r"^sec-websocket-accept:[ \t]*(\S+)", head, re.I | re.M)
        if not head.startswith("HTTP/1.1 101 ") or not got or got[1] != accept:
            raise BrowserError("not-allowed", f"the browser refused the DevTools connection ({head[:80]}); "
                                              f"allow remote debugging at {REMOTE}, then retry")

    def _fill(self, end: float) -> None:
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self.sock.settimeout(left)
        try:
            data = self.sock.recv(1 << 20)
        except TimeoutError:
            raise
        except OSError:
            data = b""
        if not data:
            raise _closed()
        self.buf += data

    def send(self, opcode: int, data: bytes) -> None:
        n, mask = len(data), secrets.token_bytes(4)
        head = bytes([0x80 | opcode]) + (struct.pack(">B", 0x80 | n) if n < 126 else struct.pack(">BH", 0xFE, n)
                                         if n < 65536 else struct.pack(">BQ", 0xFF, n))
        key = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big")
        try:
            self.sock.settimeout(CALL_S)
            self.sock.sendall(head + mask + body)
        except OSError:
            raise _closed() from None

    def receive(self, end: float) -> dict:
        """The next DevTools message. TimeoutError at ``end``; BrowserError closed on a bad frame."""
        while True:
            opcode, fin, data = self._frame(end)
            if opcode == 8:
                raise _closed()
            if opcode == 9:
                self.send(10, data)
            elif opcode in (0, 1):
                if (opcode == 0) != bool(self.parts):
                    raise _closed("the browser sent WebSocket fragments out of order")
                self.parts.append(data)
                self.size += len(data)
                if self.size > MESSAGE_MAX:
                    raise _closed("the browser sent a DevTools message over 256 MB")
                if fin:
                    whole, self.parts, self.size = b"".join(self.parts), [], 0
                    try:
                        msg = json.loads(whole.decode("utf-8"))
                    except (ValueError, RecursionError):
                        msg = None
                    if not isinstance(msg, dict):
                        raise _closed("the browser sent an unreadable DevTools message")
                    return msg
            elif opcode != 10:
                raise _closed("the browser sent an unknown WebSocket frame")

    def _frame(self, end: float) -> tuple[int, bool, bytes]:
        buf, at = self.buf, 2
        while len(buf) < at:
            self._fill(end)
        if buf[1] & 0x80 or buf[0] & 0x70:
            raise _closed("the browser sent a masked or extended WebSocket frame")
        n = buf[1] & 127
        if n > 125:
            at = 4 if n == 126 else 10
            while len(buf) < at:
                self._fill(end)
            n = int.from_bytes(buf[2:at], "big")
        if n > MESSAGE_MAX:
            raise _closed("the browser sent a DevTools message over 256 MB")
        while len(buf) < at + n:
            self._fill(end)
        opcode, fin, data = buf[0] & 15, bool(buf[0] & 0x80), bytes(memoryview(buf)[at:at + n])
        del buf[:at + n]
        return opcode, fin, data


# --------------------------------------------------------------------------- the browser

def _stranger(sock: socket.socket) -> int | None:
    """The uid of another account at the far end of a loopback TCP connection; None when it is this
    account or root, or when the system does not say. Only Linux says: the accepted socket of the
    peer stands in /proc/net with the uid of the process that accepted it."""
    if sock.family == getattr(socket, "AF_UNIX", None):
        return None  # _socket_unsafe() has checked the owner
    here, there = sock.getsockname()[1], sock.getpeername()[1]
    for table in ("tcp", "tcp6"):
        try:
            rows = Path("/proc/net", table).read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            local, remote, state, uid = (row.split()[i] for i in (1, 2, 3, 7))
            if (state == "01" and int(local.rpartition(":")[2], 16) == there
                    and int(remote.rpartition(":")[2], 16) == here and int(uid) not in (os.getuid(), 0)):
                return int(uid)
    return None


def connect(cfg, timeout: float = 90) -> "Chrome":
    """Connect to the configured browser. Waits up to ``timeout`` s for the user's Allow click."""
    _check_adapter(cfg)
    opener, host, path = _endpoint(cfg)
    try:
        sock = opener(CALL_S)
    except OSError as exc:
        raise BrowserError("no-browser", f"cannot reach the browser on {host} ({exc.strerror or 'no answer'}); "
                                         f"start it and turn on remote debugging at {REMOTE}") from None
    try:
        ws = _WebSocket(sock, host, path, timeout)
        uid = _stranger(sock)
        if uid is not None:
            raise BrowserError("not-allowed", f"another account (uid {uid}) answers on {host}, so nothing was sent to "
                                              "it; start your browser again, then retry")
        return Chrome(ws)
    except OSError:
        sock.close()
        raise _closed() from None
    except BaseException:
        sock.close()
        raise


class Chrome:
    """One DevTools connection. ``tab`` is the id of the current tab, or None before use()."""

    def __init__(self, ws: _WebSocket):
        self._ws, self._next = ws, 0
        self._sessions: dict[str, str] = {}   # tab id -> DevTools session
        self._dialogs: dict[str, str] = {}    # session -> type of the dialog open in it
        self._opened: set[str] = set()
        self._crashed: dict[str, str] = {}    # session -> tab id, until the user reloads the tab
        self._nav: dict[str, Any] | None = None
        self._dead: BrowserError | None = None
        self.tab: str | None = None

    def __enter__(self) -> "Chrome":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        """Drop the connection. Tabs, and a script still running in one, stay as they are."""
        if not self._dead:
            try:
                self._ws.send(8, b"\x03\xe8")
            except BrowserError:
                pass
        self._dead = self._dead or _closed("this DevTools connection is closed")
        self._ws.sock.close()

    # -- protocol ---------------------------------------------------------------

    def _post(self, method: str, params: dict | None = None, session: str | None = None) -> int:
        """Send one command. Every command of this module goes through here."""
        if method not in METHODS:
            raise BrowserError("refused-method", f"{method} is not a DevTools method lt-suite may use")
        if self._dead:
            raise self._dead
        self._next += 1
        msg = {"id": self._next, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self._ws.send(1, json.dumps(msg).encode("utf-8"))
        return self._next

    def _pump(self, end: float) -> dict:
        """Read one message; note what it says about tabs, dialogs and the navigation under way."""
        try:
            msg = self._ws.receive(end)
            self._note(msg)
        except BrowserError as exc:
            self._dead = exc
            raise
        except (KeyError, TypeError, AttributeError):
            self._dead = _closed("the browser sent an unreadable DevTools message")
            raise self._dead from None
        return msg

    def _note(self, msg: dict) -> None:
        if (not msg.keys() & {"id", "method"} or not isinstance(msg.get("result", {}), dict)
                or not isinstance(msg.get("error", {}), dict)):
            raise TypeError
        method, p, session = msg.get("method"), msg.get("params") or {}, msg.get("sessionId")
        nav = self._nav if self._nav and self._nav["session"] == session else None
        if method in ("Target.detachedFromTarget", "Inspector.targetCrashed"):
            gone = p.get("sessionId", session)
            if method == "Inspector.targetCrashed":
                self._crashed.update({s: t for t, s in self._sessions.items() if s == gone})
            self._dialogs.pop(gone, None)
            self._sessions = {t: s for t, s in self._sessions.items() if s != gone}
        elif method == "Inspector.targetReloadedAfterCrash":
            self._crashed.pop(session, None)
        elif method == "Page.javascriptDialogOpening":
            if nav and p["type"] == "beforeunload":
                nav["blocked"] = True
                self._post("Page.handleJavaScriptDialog", {"accept": False}, session)
            else:
                self._dialogs[session] = p["type"]
        elif method == "Page.javascriptDialogClosed":
            self._dialogs.pop(session, None)
        elif nav and method == "Page.frameNavigated" and not p["frame"].get("parentId"):
            nav["at"] = p["frame"]["loaderId"]
            nav["seen"].add(nav["at"])
        elif nav and method == "Page.lifecycleEvent" and p["name"] == "load":
            nav["loaded"].add(p["loaderId"])

    def _ask(self, method: str, params: dict | None = None, session: str | None = None,
             timeout: float = CALL_S) -> dict:
        """Send one command and wait for its answer. A dialog in the tab ends the wait at once."""
        want, end = self._post(method, params, session), time.monotonic() + timeout
        while True:
            try:
                msg = self._pump(end)
            except TimeoutError:
                raise BrowserError("timeout", f"{method} gave no answer in {timeout:g} s") from None
            if msg.get("id") == want:
                if "error" in msg:
                    raise _Refused(str(msg["error"].get("message", "")))
                return msg.get("result") or {}
            self._check(session)

    def _check(self, session: str | None) -> None:
        """Raise when a dialog is open in the session's tab or the tab has gone."""
        if session in self._dialogs:
            raise BrowserError("dialog", f"a {self._dialogs[session]} dialog is open in the tab; the user must "
                                         "answer it, and a script that was running may still finish")
        if session and session not in self._sessions.values():
            raise _closed("the tab was closed or crashed")

    def _session(self) -> str:
        session = self._sessions.get(self.tab or "")
        if not session:
            raise _closed("the tab was closed or crashed" if self.tab else "no tab is selected")
        self._check(session)
        return session

    # -- tabs -------------------------------------------------------------------

    def tabs(self) -> list[dict]:
        found = self._ask("Target.getTargets").get("targetInfos", [])
        return [{"id": t["targetId"], "url": t["url"], "title": t["title"]} for t in found
                if t["type"] == "page" and not t["url"].startswith(("devtools:", "chrome-extension:"))]

    def context(self, tab_id: str | None) -> str:
        """The browser context of a tab: a profile, or an Incognito window, with its own sign-in."""
        found = self._ask("Target.getTargets").get("targetInfos", [])
        return next((t.get("browserContextId", "") for t in found if t["targetId"] == tab_id), "")

    def use(self, tab_id: str) -> None:
        """Make ``tab_id`` the current tab."""
        if tab_id not in self._sessions:
            if tab_id not in [t["id"] for t in self.tabs()]:
                raise _closed("that tab is not open")
            try:
                session = self._ask("Target.attachToTarget", {"targetId": tab_id, "flatten": True})["sessionId"]
            except _Refused:  # Chrome can still list a tab that is closing
                raise _closed("that tab is not open") from None
            self._sessions[tab_id] = session
            try:
                self._ask("Page.enable", {}, session, 10)
                self._ask("Page.setLifecycleEventsEnabled", {"enabled": True}, session, 10)
                self._ask("Emulation.setFocusEmulationEnabled", {"enabled": True}, session, 10)
            except BrowserError as exc:
                self._sessions.pop(tab_id, None)
                if exc.code != "timeout":
                    raise
                raise BrowserError("dialog", "the tab does not answer; close any dialog that is open in it") from None
        self.tab = tab_id

    def open_tab(self) -> str:
        """A new background tab on about:blank, with the sign-in of the current tab. It becomes the
        current tab."""
        blank, home = {"url": "about:blank", "background": True}, self.context(self.tab)
        try:
            tab = self._ask("Target.createTarget", {**blank, "browserContextId": home} if home else blank)["targetId"]
        except _Refused:  # Chrome may take only the ids of contexts that DevTools made
            tab = self._ask("Target.createTarget", blank)["targetId"]
        try:
            if home and self.context(tab) != home:
                raise BrowserError("other-profile", "a new tab does not open in the profile or window of the Lt tab; "
                                                    "ask the user to open the run in a normal window, then retry")
            self.use(tab)
        except BaseException:  # the tab is blank, so closing it loses nothing
            self._post("Target.closeTarget", {"targetId": tab})
            raise
        self._opened.add(tab)
        return tab

    def close_tab(self, tab_id: str) -> None:
        """Close a tab this connection opened. Unsaved work in it raises save-pending."""
        if tab_id not in self._opened:
            raise BrowserError("refused-method", "only a tab that this command opened may be closed")
        before = self.tab
        try:
            self.tabs()  # reads what the browser said since the last command, a crash or a reload
            if tab_id not in self._crashed.values():
                self.use(tab_id)
                self._go("about:blank", CALL_S)  # closeTarget skips beforeunload; a navigation does not
        except BrowserError:
            if tab_id not in self._crashed.values():  # a crashed page holds no work
                self.tab = before
                raise
        end = time.monotonic() + CALL_S
        self._ask("Target.closeTarget", {"targetId": tab_id})
        while tab_id in self._sessions:  # the answer comes before the tab has gone
            try:
                self._pump(end)
            except TimeoutError:
                raise BrowserError("timeout", f"the tab did not close in {CALL_S} s") from None
        self._opened.discard(tab_id)
        self.tab = before

    # -- the current tab --------------------------------------------------------

    def url(self) -> str:
        frame = self._ask("Page.getFrameTree", {}, self._session())["frameTree"]["frame"]
        return frame["url"] + frame.get("urlFragment", "")

    def navigate(self, url: str, timeout: float = CALL_S) -> str:
        """Load ``url`` and return the URL after the load event, script redirects followed."""
        if not isinstance(url, str) or not re.match(r"https?://[^/\s]", url, re.I) or re.search(r"[\x00-\x20\x7f]", url):
            raise BrowserError("navigation", "only an http or https address can be opened")
        return self._go(url, timeout)

    def _go(self, url: str, timeout: float) -> str:
        session, end = self._session(), time.monotonic() + timeout
        nav = self._nav = {"session": session, "blocked": False, "at": None, "seen": set(), "loaded": set()}
        try:
            reply = self._ask("Page.navigate", {"url": url}, session, timeout)
            if nav["blocked"]:
                raise BrowserError("save-pending", "the page has unsaved work, so the tab did not move; its unload "
                                                   "prompt was dismissed")
            if reply.get("errorText"):
                raise BrowserError("navigation", f"the page did not open: {reply['errorText']}")
            loader = reply.get("loaderId")  # absent when only the #fragment changed
            while loader and not (loader in nav["seen"] and nav["at"] in nav["loaded"]):
                try:
                    self._pump(end)
                except TimeoutError:
                    raise BrowserError("timeout", f"the page did not finish loading in {timeout:g} s") from None
                self._check(session)
        finally:
            self._nav = None
        return self.url()

    def call(self, source: str, timeout: float = 180) -> Any:
        """Run a function expression in the page and return its JSON value."""
        try:
            reply = self._ask("Runtime.evaluate", {
                "expression": "(\n" + source.rstrip().removesuffix(";") + "\n)()",
                "userGesture": True, "awaitPromise": True, "returnByValue": True}, self._session(), timeout)
        except _Refused as exc:
            if re.search(r"navigat|context", str(exc), re.I):
                raise BrowserError("navigation", f"the page left while the script ran ({exc})") from None
            raise BrowserError("script-error", f"the browser could not return the script's value ({exc})") from None
        failed, result = reply.get("exceptionDetails"), reply.get("result", {})
        if failed:
            e = failed.get("exception", {})
            text = e.get("description") or str(e.get("value", failed.get("text", "")))
            said = json.dumps(text.split("\n    at ")[0][:120], ensure_ascii=False)
            raise BrowserError("script-error", f"the script failed; the page said (data): {said}")
        if "unserializableValue" in result:
            raise BrowserError("script-error", "the script returned a value that is not JSON")
        return result.get("value")


class _Refused(BrowserError):
    """Chrome answered a command with an error."""

    def __init__(self, message: str):
        super().__init__("navigation", message or "the browser refused the command")
