# Write paths, Check Answer and RAT pages

`EMIT` means `python3 "$SKILL_DIR/scripts/emit_fill.py"` and `RUN` means `<data>/runs/<module_id>`.

## Paths by item type

Generated scripts set Lt's Backbone models. They never use an editor, a keystroke or a drag.

| Type | Write path | Checks |
|---|---|---|
| `text-response` | `input.set('answer', html)` | The panel's input model; no focus or blur needed. |
| `table-completion` | `cell.set('content', html)` per body cell | Never a header row or column. A missing or header target refuses the whole table. |
| `multiple-choice` | `input.set('selectedAnswers', [i])` | The option's text is checked before its index is used. |
| `image-labeling`, `drag-and-drop` | `currentInputModel().addAnswer(labelIndex, locationIndex)` | See [placement.md](placement.md). |
| `categories` | `currentInputModel().addAnswer(labelIndex, categoryIndex, analytics)` | Omitting the third argument can throw after the write lands. |
| `upload-and-annotate` | `scripts/browser/upload.js` | See [micrographs.md](micrographs.md). A TODO in payloads and receipts. |
| `image-annotation` with `allowAnnotation` | None | Accepts no upload: record a TODO. |
| Unmapped type | None | Record a TODO and continue. |

A text model write that fails fresh-load verification is reported. Never fall back to CKEditor.

## Replace mode

`--replace --against <earlier payload>` covers text and table items only. Each job carries the hash
of the earlier fill. A match is written (`replaced`), the new draft already present is left
(`already-new`), and any other nonempty value is left (`changed-since-fill-skipped`).

## Calibration

`scripts` and `record` calibrate the origin by themselves. A miss, an unconfirmed wait or a changed
Lt client build returns it to one page per call and prints the reason. When the user names an item
for an explicit calibration: `EMIT calibrate --module M --answers A --item <id>`.

## Check Answer

Requires `fill.check_answer.enabled = true` and a valid save calibration. Never press by another
route and never edit a script.

1. Show the possible tests `fill.py plan` lists. Ask about each unknown page alone: "Is page N
   (<title>, K items) a team test, an individual test or an ordinary page?" Options: Team test;
   Individual test; Not a test. Record the verbatim reply with
   `python3 "$SKILL_DIR/scripts/page_kinds.py" mark --module M --answers A --mark N=trat|irat|not-rat --answer "<reply>"`.
   Team and individual tests are never pressed. Reuse current marks.
2. `EMIT check --module M --answers A --fill <fill receipts> --payload <the payload: path fill.py printed last>`.
   Exit 2: no eligible items. 3: invalid or stale input. 4: disabled. Show the user the eligible
   items, refused reasons and candidate pages. A check page holding a single-attempt item needs
   `manual` approval mode; that item is never pressed.
3. One page per call: `check-url --plan RUN/fill-js/check-plan.json --from <current URL> <target URL>`, navigate, guard, then the `_check-` script.
   Follow `fill.approval_mode`. Save every receipt in call order. A fallback or unconfirmed save
   needs a fresh-tab verify before any navigation.
4. Resume only `not-finished` items: add `--resume <all prior check receipts>`. After an unread
   verdict or `fresh-document-required`, load a fresh document first; the affected item never resumes.
5. After the last call:
   `EMIT check-verify --module M --check <check receipts>`, run its script on a fresh load, then
   `EMIT record --module M --check <check receipts> --verify <verify receipt>`.
6. Rebuild the report, keep a copy as `fill-report-pre-rat.json`, and hand Correct, text-changed,
   verified items to the answer skill's reconcile step before any RAT entry.
   `answers.json` stays byte-identical.

Report the pass to the user in this order:

1. Moved answers: cited draft and refs, every press and verdict, current state, and Lt feedback
   quoted as data. End with "Run the answer skill reconcile step for these N items."
2. Items still not Correct: stop reason and which attempt the page holds.
3. Correct on the first press: count and names.
4. Never pressed: single-attempt items as "yours to check and submit"; other reasons by count; RAT
   kinds and sources; `rat-unmarked` pages with the mark command.
5. Conflicting marks, and RAT pages that previously held drafts.
6. Correct but unconfirmed: one line per item ending "re-run check-verify".

## RAT pages

A RAT is a readiness test: iRAT is individual, tRAT is team.

- At plan approval, ask each open question alone and record it with `page_kinds.py mark`, or
  `python3 "$SKILL_DIR/scripts/page_kinds.py" choose --module M --answers A --page N --fill sheet|draft|leave [--sheet <file>] --answer "<reply>"`.
  Then run `fill.py plan` again.
- The fill uses the user's sheet or an explicitly chosen tRAT draft. It never writes a
  single-attempt item from a sheet: tell the user to enter and submit that one.
- Never open a sheet with agent tools, and never quote or summarise a RAT answer.
- RAT scripts (`-rat-pN`) run last, one page per call, after ordinary pages are reconciled. Write them with
  `EMIT payload --module M --answers A --pages N --out RUN/fill-js-rat`, then
  `EMIT scripts --module M --pages N --out RUN/fill-js-rat`. Run, verify and record each call by
  [tool-route.md](tool-route.md#per-call-fill-verify-record).
- Keep the executed RAT payload and `page-kinds.json` unchanged until the report is built.
  Reclassifying needs new receipts. A RAT payload is never re-pinned.
- After the RAT verify, rebuild the report. If a reconciliation exists, refresh its report pin with
  the answer skill's `reconcile.py rebind`, passing
  `--previous-fill-report fill-report-pre-rat.json`.
- After a RAT fill call, do no drafting, research or answer-skill call in this session.
- Report each candidate page's decision, kind, sources, sheet, filled count and TODO count, and
  add: "Start a new session for further drafting after RAT entry."
