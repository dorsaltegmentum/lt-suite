<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Capture through a browser tool

Use this route only after `capture.py` exited with 4. The safety rules in `SKILL.md` apply to every step. Run `capture.js` unedited, and never print or return `reference-*.json`. One run at a time, no parallel requests; never enumerate courses or runs.

`$SKILL_DIR` is the absolute folder of `SKILL.md`. `LTJS` below means `python3 "$SKILL_DIR/scripts/_shared/ltcore/ltjs.py"`.

## Browser calls

`FLAGS` is `--form function --no-stub` for lt-chrome: run `evaluate_script` with `sourcePath` = the printed `path`, `format="function"`. For any other tool, run `LTJS adapter <host>` (`auto` lists the hosts) and use the flags it prints.

## Steps

1. `python3 "$SKILL_DIR/scripts/_shared/ltcore/config.py" get lt.origin`. Empty: stop, run lt-suite-setup. Ask the user to open a content page of the run (`.../run/page/<n>` or `/run/background`) and select that tab. Its origin must match. Never guess a URL.
2. Run `python3 "$SKILL_DIR/scripts/sink.py"` in the background until the end; it prints `ARGS` ("render args"). If the shell is sandboxed or `browser.transport` is `download`, skip the sink: `ARGS` is `--arg transport=download`.
3. `LTJS render capture FLAGS ARGS`, then run the file in the tab. Save the receipt to `<data>/runs/<module_id>/logs/capture-receipt.json`. Continue only on `ok: true`.
   - After a fill, add `--arg module_only=true`; the SHA-256 of `<data>/captures/reference-<module_id>.json` must be equal before and after.
   - Call times out: the browser's local-network prompt is waiting. Ask the user to allow it, then rerun.
   - Show the user `untrusted_flags.item_ids` before any drafting.
4. Download route only: `python3 "$SKILL_DIR/scripts/collect_downloads.py" <module_id>`. File missing: ask the user to allow automatic downloads for the site, then recapture.
5. `python3 "$SKILL_DIR/scripts/stamp_capture.py" <module_id>`. Non-zero exit: report the errors and stop. Keep the question digest.
6. `python3 "$SKILL_DIR/scripts/media_plan.py" <module_id>` writes `PLAN` (`<data>/runs/<module_id>/media-plan.json`) and prints the image pages. For each, in order:
   1. `LTJS check-url --plan PLAN --from <current-url> <url>` must exit 0. Navigate.
   2. Next call: `LTJS render guard FLAGS --plan PLAN`, run it, require `ok: true`.
   3. `LTJS render fetch_media FLAGS ARGS --plan PLAN`, run it. While `pending_keys` is not empty, repeat with `--arg keys=<comma-separated pending_keys>`. Report `imgs_without_a_key_not_fetched` and `unknown_keys` when present. `ok: false`: stop and report.

   Then repeat step 4 (download route) and step 5.
7. Compare pages, items per type and `answered` in the report below with the receipt's `summary`. A mismatch means the capture is not usable yet.

## Report

Run `python3 "$SKILL_DIR/scripts/capture.py" report <module_id>` and give the user every line, as `SKILL.md` says.

On any other failure, read `transport.md` in this folder.
