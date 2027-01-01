# Tool route

Filling through the host's browser tool, one script at a time. Use it when `fill.py` exits 4, and for
the work `fill.py` leaves alone: placements, uploads, replacements, RAT pages, Check Answer and Lt's
model answer. Never use it to get past a refused or unanswered prompt, or a stop of `fill.py`.
`EMIT`, `LTJS`, M, A and RUN are defined in `SKILL.md`.

## Every page load

1. `LTJS check-url --plan <plan.json> --from <current URL> <target URL>`. Navigate only on exit 0. Dismiss any "Leave site?" prompt (`handleBeforeUnload: "dismiss"`); if the tab stays, a save is pending, so verify that call in a new tab. Never pass an init script.
2. `LTJS render guard --plan <plan.json>`, run as the very next call in that tab. Continue only on `ok: true`.
3. Run rendered files with the action `references/_shared/browser-adapters.md` lists for your tool. On `need:'payload'`, send the listed runner chunks in order, check each receipt, then run the fallback stub.
4. Save each returned JSON unchanged under `RUN/logs/`.

## Payload and scripts

```bash
EMIT payload --module M --answers A [--pages 4-11] [--exclude ITEM ...] [--anchors F] [--out RUN/fill-js-<name>]
EMIT scripts --module M [--pages 4-11] [--out RUN/fill-js-<name>]
```

`payload` writes `fill-payload.json` and `plan.json`, the plan for `check-url` and the guard, to
`RUN/fill-js`. Exit 3 is a refusal: fix the printed cause.

- After `fill.py` has run, `RUN/fill-js` holds the record of that fill. Give `--out` a new folder whose name starts with `fill-js-`; never pass `--force` over a payload that was filled.
- Labels or categories: read [placement.md](placement.md) before `payload`, and pass the other items to `--exclude`.
- Upload panels stay TODO here: read [micrographs.md](micrographs.md).

## Replace text this suite wrote

Ask the user about each target first. Then
`EMIT payload ... --replace --against <earlier fill-payload.json>` and
`EMIT scripts --module M --payload <folder>/replace-payload.json`. Only a target that still holds the
earlier text is written; see [write-paths.md](write-paths.md#replace-mode).

## Per call: fill, verify, record

1. Load the page (above) and run the fill script. `LTJS render probe_panels` reads occupancy without writing.
2. `save_signal` `unconfirmed` or `error`: go to no other page before this call's verify.
3. Load the page fresh, in a new tab while a save is unconfirmed, and run the call's `_verify` script. It must return `fresh_load: true`.
4. `EMIT record --module M --fill <receipts> --verify <receipt>`.
5. An uncalibrated origin gets one page per call. After recording the first call, run `EMIT scripts --module M --pages <the rest>`; repeat after the 2-page trial it emits.

| Result | Next step |
|---|---|
| `written`, `replaced`, `already-new` | the fresh-load verify confirms it |
| `write-threw`, `save-error`, `write-mismatch`, `write-not-visible`, `partial` | verify, re-run the page once, verify again |
| `changed-since-fill-skipped`, `occupancy-unknown-skipped`, `occupied-skipped` | ask before any replacement |
| any other name, `fatal`, `ok: false` | stop; look it up in [failure-modes.md](failure-modes.md); never bypass the guard |

`guard_trips` above 0: stop everything and report.
