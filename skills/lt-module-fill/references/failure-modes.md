# Failure modes

Look up the receipt name or symptom. A fresh-load verify is the only proof of a save.

| Symptom | Cause and action |
|---|---|
| A page has text items but nothing to type into. | `div.studentAnswer` only displays the model. The rendered scripts write the model; never type. |
| A returned field reads `[BLOCKED: ...]`. | A browser tool's output filter hides field names containing `author`, hex of 32 or more digits, and camelCase words of 20 or more letters. `record` treats the value as redacted and binds by `source_payload_sha16`. No action. `tests/browser/redaction_triggers.js` tests new fields. |
| A tool call times out at 45 seconds. | Chromium may be holding a local-network permission prompt. Ask the user to allow it and wait. |
| The browser connection stops responding. | A native modal may be open. Return control to the user for inspection. |
| Local read-back matches, but a fresh load is empty. | The page was left before Lt saved. Re-run that page once, then verify again. |
| `save_signal: unconfirmed` or `error`. | Verify that page in a new tab before any other page. Reloading the filling tab can cancel its save. |
| `save_signal: fallback`. | The origin is uncalibrated. Only the fresh-load verify proves the save. |
| `calibration_stale: true`, `calibration-stale`. | `stale_reason: client`: Lt's build changed; run `emit_fill.py record`, then `scripts` again. `client-unknown`: no build marker was visible; records are kept. |
| History shows `client-sig-retired`. | A record from 0.2.3 or earlier was dropped once. The next scripts calibrate again. |
| Keys stay pending with `keys_weak` above 0. | Lt's save request named panels in a shape the suite cannot read. Report the `run_data` counts in `save_diag`; keep the fresh-load verify and never widen the match by hand. |
| `confirm_dialog.js` returns `refused: no-pending-upload`, `several-dialogs` or `several-ok-buttons`. | Nothing was clicked. Report the dialog to the user and wait. |
| The tool returns `{}` for a fill script. | The tool did not await the promise. Evaluate the whole rendered file in the form your adapter needs, then verify the page. |
| `check-url` says `recapture-needed`, "both claim" or "numbered pages reach it", or the plan prints `ROUTES REFUSED`. | The capture lacks reliable page routes, so a URL could land past a Checkpoint. Capture again with `capture.py --module-only` (by the tool route, render capture with `--arg module_only=true`) and re-plan. Never shift URL numbers or edit the plan by hand. |
| `forbidden-route` with the `route`, `fatal: wrong-run`, `preview-url`, `wrong-page`, `wrong-course`, `wrong-instance`, `wrong-origin` or `not-a-run-page`. | Nothing was written. Open the captured run at the planned page. Never write to a preview. |
| `other-origin`, `not-a-run-page`, `moved`. | The tab ended on another address, usually a login page. Ask the user to sign in and open the run, then run the same command. |
| `tab-moved`, `two-sign-ins`, `other-profile`. | The user moved the tab, the run is open under two sign-ins, or a new tab opens in another profile. The message names the step: ask the user for it, then run the same command. |
| `unplanned-checkpoint`. | Lt shows a Checkpoint that the capture lacks, so the plan is out of date. Tell the user, capture again with `--module-only`, then plan again and wait for approval. |
| `guard-missing`. | The page has an `LtGuard` of its own, so the guard did not install. Stop and report. |
| `complete`, `checkpoint`, `crosses-checkpoint`, `at-or-past-stop`, `crosses-stop`, `never-navigated`, `report-page`. | The move would reach or cross a one-way door. Stop and report. With `crosses-`, the tab is past the door already: ask the user to open an earlier page. Never edit the plan. |
| `bad-from-url`, `current-not-in-plan`, `page-not-in-plan`. | The tab or the target is no page of the plan. Ask the user to open a planned page of the run. |
| `bad-plan`, `refused-script`, `guard-failed`, `no-receipt`. | The plan or script was refused, or the page returned no guard receipt. What a script wrote before `no-receipt` is unknown until a fresh-load verify. Stop and report; never run the script another way. |
| `fatal: stub-hash-mismatch`. | The text changed in transit. Render again and evaluate the file unchanged. |
| `fatal: lib-integrity`. | Served mode fetched a source that differs from the build. Stop and resolve the mismatch. |
| `guard-degraded`. | The script may have written. Stop fill, verify, probe and check calls in that document. |
| `guard_trips` above 0. | A commit mutator was called and refused. Stop and report. Never retry through another mutator. |
| `fatal: lt-not-painted`. | Lt painted no page within `fill.save_wait.render_wait_ms`; nothing was written and this document cannot recover. Report it, quoting `guard_last` and `guard_late_define_blocked`. If the user agrees, run `check-url`, load the page again and run the guard next. |
| `refused-single-attempt`, `single-attempt-not-locked`. | The item lacks a recorded approval, or an earlier submitted item no longer reads read-only. Stop and ask. One on a RAT sheet page is the user's to enter. |
| `no-panel`. | The live page does not show that panel. Keep a TODO, or capture again. |
| Read-only, locked, changed title, header geometry, missing cell, unresolved pool. | The page differs from the plan. Capture again or keep a TODO. |

## Check Answer

| Name | Action |
|---|---|
| `verdict-unread`, `dialog-refused`, `dialog-stuck`, `guard-trip` | The call ended without another write. Load a fresh document before checking remaining items. |
| `fresh-document-required` | An unread verdict left a pending dialog. All checks in that document are blocked, including after a script reload. |
| `lt-changed-state`, `shape-changed`, `write-mismatch`, ownership failures | That item stops. Report it. |
| `save-fallback`, `save-unconfirmed`, `save-error` | Verify in a fresh tab before navigation. |
| `not-finished` | Resume with the prior receipts. |
| `rat-unmarked`, `rat-page` | Ask for the page's kind; settled RAT pages are never pressed. |
| `draft-index-unknown` | The fill receipt is too old to prove ownership. |
| Classification changed or missing pins | Load a fresh document, capture again and classify before new check scripts. |
