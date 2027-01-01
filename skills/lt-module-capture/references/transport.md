<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Capture failures and transport

The page writes the module, the reference and the images to disk itself. The browser tool gets a short receipt. If both routes fail, stop and say which failed and why. Never have the page return the module or reference through the browser tool: that breaks the reference quarantine.

## Failures

| Symptom | Cause and action |
|---|---|
| Browser call times out, page still answers other scripts | The local-network prompt is open. The user answers it, then run the same file again. |
| `ok: false`, no Lt lesson | Wrong tab, or Lt is still loading. |
| `fatal: "forbidden-route"` | Completion, checkpoint, preview or report page. Ask the user to open a content page. |
| `fatal: "stub-hash-mismatch"` | The text changed on its way to the page. Render again and pass the file as is. |
| `fatal: "sink-unauthenticated"` | The listener did not prove its secret; nothing was sent. Restart the sink and render again, or choose the download route. |
| `fatal: "lt-not-painted"` | Lt painted no page in `fill.save_wait.render_wait_ms`; nothing was fetched. Report it. If the user agrees, navigate again and run the guard next. |
| `transport[]` status 401, 403 or 421 | Authentication, Origin or Host refused. Run `sink.py --print-args` again and compare `lt.origin`. |
| Status 409 on the reference | The run already has a reference. The module entry is separate and still valid. |
| Status 413 | Body over 64 MB (`sink.py --max-bytes`). |
| Network error on every POST while `sink.py` runs | The sandboxed shell has its own loopback. Use the download route; set `browser.transport = "download"` for later captures. |
| `routes.unverified_pages` lists every content page | The tab URL and the painted page disagree. Reload the content page and capture again. |
| `recapture-needed`, `routes refused:` or `no checked url` | The capture has no measured routes. Capture again with `module_only=true`, then rebuild the plan. |
| `check-url` exit 2: "both claim" or "numbered pages reach it" | The routes conflict. Capture again; never edit routes by hand. |
| Recount differs from Lt's page list | The walk missed a panel shape. Find it before using the file. |
| Downloads never arrive | The site needs permission for automatic downloads, or the browser saves elsewhere (`paths.downloads_dir`). |
| `REFUSED: the new capture lacks ...` | The saved module held more and stays. Do the printed `next:` step. |
| One image is missing after stamping | Go to its page again, run `fetch_media` with `--arg keys=<key>`, then collect and stamp. |
| Image blocked cross-origin | The user can save it with "Save image as". |

`post_ms` (30 s by default) turns a blocked POST into a named error.

## Routes

- **Sink:** `sink.py --help` documents authentication, limits, file names and exit codes. For new arguments run `sink.py --print-args`, with `--module-only` after a fill.
- **Download:** a failed sink never switches to it; choose it explicitly. Chromium lets a site start one scripted download before it asks the user. `downloads_confirmed: false` is normal: the page cannot see whether a file landed.
- **Reference:** written once, from the first capture of a run. The sink, the collector and the stamp all refuse to replace it. With `module_only=true` the page never builds it.

`fetch_media` stops after 20,000 ms and returns the rest in `pending_keys`. Lower it with `--arg-json budget_ms=<ms>` if the browser tool times out sooner. Downloads wait 250 ms between files and 2,000 ms after every 8 (`download_gap_ms`, `download_pause_ms`; the pause must exceed the gap).

## Captured text

Capture drops comments, executable elements, hidden subtrees and Unicode format characters, and records the count in `hidden_text_dropped`. Visible text aimed at an agent stays and gets `suspect_text` codes; the receipt lists the ids in `untrusted_flags`.

## Body server

Applies only when `browser.body_server` is set. It serves rendered script bodies to the page from `http://127.0.0.1:<port>/b/<sha256>` and receives nothing. See "Body server" in `references/_shared/browser-adapters.md`.

- `server-timeout` after 8 s: the local-network prompt is waiting. The chunk fallback runs meanwhile.
- `server-unreachable`: the user refused the site, or the page's Content-Security-Policy blocks the address.
- It answers only `lt.origin` and serves only regular files whose decoded bytes match the SHA-256 in the name. The page checks the hash again before it runs anything.

## Host helpers run from a host-only copy

`sink.py`, `emit_fill.py serve` and the body server run on the host with the user's full rights. A sandboxed agent could edit a copy in the repository or data folder, so do not start them from there.

- Body server, from a repository clone (the release archive has no `tools/`): `python3 tools/install_body_server.py --dest <folder>` checks it against `packaging/host-files.sha256` (and `--expect-sha256` from a signed release) and copies it read-only outside the repository and data folder. It writes `lt-body-server.service` and never enables it.
- `sink.py` and `emit_fill.py serve`: start them with `python3 -I` from a release archive unpacked on the host after its `SHA256SUMS` line was checked.
