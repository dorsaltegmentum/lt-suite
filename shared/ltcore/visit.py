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

from ltcore import ltjs

NEEDS: list[str] = []


class Stop(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


class Visit:
    def __init__(self, chrome, cfg, plan: str | os.PathLike | None, log_dir: str | os.PathLike):
        self.chrome, self.cfg, self.log_dir = chrome, cfg, Path(log_dir)
        try:
            self.plan = None if plan is None else ltjs.load_plan(plan)
        except ltjs.PlanError as exc:
            raise Stop("bad-plan", str(exc)) from None
        self._tabs: tuple[str, str] | None = None  # (first tab, fresh tab) while a fresh tab is open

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
        background tab; the next goto(), or close(), closes that tab and returns to the first."""
        self.close()
        start = self.chrome.url()
        want = self._check(url, start)
        if fresh_tab:
            first = self.chrome.tab
            self._tabs = (first, self.chrome.open())
        final = self.chrome.navigate(url)
        if self._check(final, start, ended=True) != want:
            raise Stop("moved", f"the tab ended on another page: {ltjs._shown(final)}")
        receipt = self.run("guard", timeout=60)
        if receipt.get("ok") is not True:
            raise Stop(str(receipt.get("fatal") or "guard-failed"), json.dumps(receipt)[:300])
        return receipt

    def close(self) -> None:
        """Close the fresh tab, if one is open, and go back to the first tab."""
        if self._tabs:
            first, fresh = self._tabs
            if fresh in [t["id"] for t in self.chrome.tabs()]:  # the user may have closed it
                self.chrome.close_tab(fresh)
            self._tabs = None
            self.chrome.use(first)

    def run(self, target: str | os.PathLike, args: Mapping[str, Any] | None = None, save_as: str | None = None,
            timeout: float = 180, **render) -> dict:
        """Run a bundled page script (by name or path) or a file ltjs.py rendered; return its
        receipt. ``render`` goes to ltjs.render (net, file, data_dir). The JSON is written to
        <log_dir>/<save_as>, replacing an older one, before the receipt is judged."""
        if save_as is not None and (not save_as or save_as == ".." or Path(save_as).name != save_as):
            raise Stop("bad-name", f"{save_as!r} is not a file name")
        receipt = self.chrome.call(self._source(target, args, render), timeout)
        if save_as:
            self.log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not self.log_dir.is_symlink():
                self.log_dir.chmod(0o700)
            tmp, _ = ltjs._write(self.log_dir, save_as, json.dumps(receipt) + "\n")
            os.replace(tmp, self.log_dir / save_as)
        if not isinstance(receipt, dict) or not isinstance(receipt.get("guard_trips"), int):
            raise Stop("no-receipt", "the script returned no guarded receipt")
        if receipt["guard_trips"] > 0:
            raise Stop("guard-trip", f"{receipt['guard_trips']} blocked, last: {receipt.get('guard_last')}")
        return receipt

    def _source(self, target: str | os.PathLike, args: Mapping[str, Any] | None, render: dict) -> str:
        """Script text for ``target``. Only bundled scripts are rendered and only files from a
        private lt-suite folder are read, so no downloaded file reaches the signed-in tab."""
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
        from ltcore import store
        folder = Path(os.path.realpath(path.parent))
        data = Path(os.path.realpath(store.Store(self.cfg).data_dir))
        if path.is_symlink() or (folder != Path(os.path.realpath(ltjs.out_dir_for(self.cfg)))
                                 and data not in (folder, *folder.parents)):
            raise Stop("refused-script", f"{path} is not in the folder ltjs.py renders into")
        ltjs.private_dir(folder)
        text = path.read_text(encoding="utf-8")
        if not text.startswith("async () => {\n") or "globalThis.LtGuard.run(" not in text:
            raise Stop("refused-script", f"{path} was not rendered with --form function --no-stub")
        return text
