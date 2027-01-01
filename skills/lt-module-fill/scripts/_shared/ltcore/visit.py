# Generated from shared/ltcore/visit.py by tools/sync_shared.py. Edit the source.
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The only way a stage command moves the Lt tab or runs code in it.

goto() applies check-url, navigates, applies check-url to the address the tab really reached,
and runs the guard. run() runs a bundled page script, or a file ltjs.py rendered, and keeps its
receipt. Stop means: halt the stage here and tell the user. A BrowserError from ltcore.chrome
(save-pending, dialog, closed, ...) passes through and also ends the stage.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from ltcore import chrome as devtools, ltjs

NEEDS: list[str] = []


# lt_guard.js leaves an LtGuard it finds alone. This tells its own marks from a page's variable of that
# name; a page that copies the marks can still pass.
GUARDED = """() => { const own = n => Object.getOwnPropertyDescriptor(globalThis, n) || {};
  return [own('LtGuard'), own('__ltGuard')].every(d => d.value && d.value.version === 2 && !d.configurable && !d.writable); }"""


class Stop(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def _run_of(url: str) -> tuple | None:
    """(origin, instance, course, run) of an address inside a run; None for any other address."""
    u = urlsplit(url)
    m = ltjs.RUN_RE.match(u.path)
    return (u.scheme, u.netloc, *m.groups()[:3]) if m else None


class Visit:
    def __init__(self, chrome, cfg, plan: str | os.PathLike | None, log_dir: str | os.PathLike):
        self.chrome, self.cfg, self.log_dir = chrome, cfg, Path(log_dir)
        try:
            self.plan = None if plan is None else ltjs.load_plan(plan)
        except ltjs.PlanError as exc:
            raise Stop("bad-plan", str(exc)) from None
        self._tabs: tuple[str, str] | None = None  # (first tab, fresh tab) while a fresh tab is open
        self._at: str | None = None  # the address goto() reached last
        here = _run_of(chrome.url()) if chrome.tab else None
        twins = {t["id"] for t in chrome.tabs() if here and _run_of(t["url"]) == here} - {chrome.tab}
        if twins and {chrome.context(t) for t in twins} != {chrome.context(chrome.tab)}:
            raise Stop("two-sign-ins", "this run is open in two browser profiles or windows that may hold different "
                                       "accounts; ask the user to close one of them")

    def _check(self, url: str, start: str, ended: bool = False) -> int:
        """Flow index of ``url``; Stop when check-url does not allow the move from ``start``."""
        code, res = ltjs.check_url(url, self.plan, origin=self.cfg.get("lt.origin", "") or None,
                                   instance=self.cfg.get("lt.instance", "") or None, from_url=start)
        if code != ltjs.EXIT_OK:
            raise Stop(res["reason"], ("the tab ended on " if ended else "") + res.get("url", "")
                       + (f" ({res['error']})" if res.get("error") else ""))
        return res["page_index"]

    def goto(self, url: str, fresh_tab: bool = False) -> dict:
        """Open a planned page and return the guard receipt. ``fresh_tab`` loads it in a new
        background tab; the next goto(), or close(), closes that tab and returns to the first.
        A tab that no longer shows the run was taken by the user."""
        self.close()
        start = self.chrome.url()
        if _run_of(start) != _run_of(self._at or url):
            raise Stop("tab-moved", f"ask the user to open the run in that tab again; it now shows {ltjs._shown(start)}")
        want = self._check(url, start)
        if not self._at:  # Lt's page list shows a new Checkpoint on every page, once the page is loaded again
            here = start.partition("#")[0]
            at, final = self._check(here, here), self.chrome.navigate(here)
            if self._check(final, here, ended=True) != at:
                raise Stop("moved", "the open page now leads to another page")
            if self.run("guard", timeout=60).get("route") == "unplanned-checkpoint":
                raise Stop("unplanned-checkpoint", "the run now holds a Checkpoint that the saved module does not show; "
                                                   "capture the run again")
        if fresh_tab:
            first = self.chrome.tab
            self._tabs = (first, self.chrome.open_tab())
        if self._at or fresh_tab or here != url:
            final = self.chrome.navigate(url)
        if self._check(final, start, ended=True) != want:
            raise Stop("moved", f"the tab ended on another page: {ltjs._shown(final)}")
        self._at = final
        receipt = self.run("guard", timeout=60)
        if receipt.get("ok") is not True:
            raise Stop(str(receipt.get("fatal") or "guard-failed"), json.dumps(receipt)[:300])
        if self.chrome.call(GUARDED, 10) is not True:
            raise Stop("guard-missing", "the page has an LtGuard of its own, so the guard did not install")
        return receipt

    def close(self) -> None:
        """Close the fresh tab, if one is open, and go back to the first tab. Stop when the guard
        blocked something in either tab after the last receipt."""
        trips = self._trips()
        if self._tabs:
            first, fresh = self._tabs
            if fresh in [t["id"] for t in self.chrome.tabs()]:  # the user may have closed it
                self.chrome.close_tab(fresh)
            self._tabs = None
            self.chrome.use(first)
            trips += self._trips()
        if trips:
            raise Stop("guard-trip", f"{trips} blocked after the last receipt")

    def _trips(self) -> int:
        """What the guard blocked so far in the current tab, when that tab still shows the run."""
        try:
            if not self._at or _run_of(self.chrome.url()) != _run_of(self._at):
                return 0
            return int(self.chrome.call("() => globalThis.LtGuard ? LtGuard.trips() : 0", 10))
        except devtools.BrowserError as exc:
            if exc.code != "closed":
                raise
            return 0  # the tab is gone

    def _hold(self) -> None:
        """Stop when the tab no longer shows the page goto() checked."""
        url = self.chrome.url()
        if self._at and (_run_of(url), urlsplit(url).path.rstrip("/")) != (
                _run_of(self._at), urlsplit(self._at).path.rstrip("/")):
            raise Stop("tab-moved", f"ask the user to open the run in that tab again; it left the checked page and shows {ltjs._shown(url)}")

    def run(self, target: str | os.PathLike, args: Mapping[str, Any] | None = None, save_as: str | None = None,
            timeout: float = 180, **render) -> dict:
        """Run a bundled page script (by name or path) or a file ltjs.py rendered; return its
        receipt. ``render`` goes to ltjs.render (net, file, data_dir). The JSON is written to
        <log_dir>/<save_as>, replacing an older one, before the receipt is judged."""
        if save_as is not None and (not save_as or save_as == ".." or Path(save_as).name != save_as):
            raise Stop("bad-name", f"{save_as!r} is not a file name")
        source = self._source(target, args, render)
        self._hold()
        receipt = self.chrome.call(source, timeout)
        if save_as:
            self.log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not self.log_dir.is_symlink():
                self.log_dir.chmod(0o700)
            tmp, _ = ltjs._write(self.log_dir, save_as, json.dumps(receipt) + "\n")
            os.replace(tmp, self.log_dir / save_as)
        self._hold()
        if not isinstance(receipt, dict) or not isinstance(receipt.get("guard_trips"), int):
            raise Stop("no-receipt", "the script returned no guarded receipt")
        if receipt["guard_trips"] > 0:
            raise Stop("guard-trip", f"{receipt['guard_trips']} blocked, last: {receipt.get('guard_last')}")
        return receipt

    def _source(self, target: str | os.PathLike, args: Mapping[str, Any] | None, render: dict) -> str:
        """Script text for ``target``. Only bundled scripts are rendered and only files from
        ltjs.py's private output folder are read, so no downloaded file reaches the signed-in tab."""
        try:
            path, _ = ltjs.resolve_target(str(target))
            if ltjs.cacheable_target(path):
                info = ltjs.render(str(target), args=args, form="function", stub=False, cfg=self.cfg,
                                   **{"plan": self.plan, **render})
                file = Path(info["path"])
                try:
                    return file.read_text(encoding="utf-8")
                finally:
                    file.unlink()
            if args is not None or render:
                raise Stop("refused-script", f"{path} is already rendered; it takes no arguments")
            return self._rendered(path)
        except (ltjs.RenderRefused, ltjs.PlanError, OSError, UnicodeDecodeError) as exc:
            raise Stop("refused-script", str(exc)) from None

    def _rendered(self, path: Path) -> str:
        folder = ltjs.private_dir(ltjs.out_dir_for(self.cfg))
        if path.is_symlink() or os.path.realpath(path.parent) != os.path.realpath(folder):
            raise Stop("refused-script", f"{path} is not in the folder ltjs.py renders into")
        text = path.read_text(encoding="utf-8")
        if not text.startswith("async () => {\n") or "globalThis.LtGuard.run(" not in text:
            raise Stop("refused-script", f"{path} was not rendered with --form function --no-stub")
        return text
