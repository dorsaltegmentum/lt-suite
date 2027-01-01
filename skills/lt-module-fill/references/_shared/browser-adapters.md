<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Browser adapters

Use the user's existing signed-in Lt tab. `LTJS` below means
`python3 "$SKILL_DIR/scripts/_shared/ltcore/ltjs.py"`.

Tools differ per host. Run `LTJS adapter <host>` once and read only its output. Hosts:
`claude-in-chrome`, `lt-chrome`, `playwright-mcp`, `manual-paste`, `codex`, `gemini`, `copilot`,
`vscode`, `cursor`, `antigravity`.

| Verb | Contract | `lt-chrome` |
|---|---|---|
| `tab` | Select the open Lt tab; never open one. To verify in a new tab: `check-url` exit 0, ask the user to open that page in a new tab, select it, guard next. | `list_pages`, `select_page` |
| `navigate` | `check-url` exit 0 first; guard next. | `navigate_page`, `type="url"`, `handleBeforeUnload="dismiss"` |
| `eval_file` | Run a file `LTJS render` wrote; read its receipt. | `evaluate_script`, `sourcePath`, `format="function"` |
| `upload` | Rendered `upload` script after `check-upload`. | through `eval_file` |
| `screenshot` | Optional. | `take_screenshot(filePath)` |

## One guarded visit

```text
LTJS check-url --plan plan.json --from "<current URL>" "<target URL>"
LTJS render <name> --with-guard --brief --form function --no-stub --plan plan.json --arg key=value
```

1. `check-url`: 0 navigate; 1 forbidden; 2 error. On 1 or 2 stop and tell the user.
   `recapture-needed`: capture again, then rebuild the plan.
2. Navigate. If the tab did not move, a save is pending: verify in a new tab.
3. Run the printed `guard` file as the next browser call. Require `ok: true`.
4. Run the second file. Each line is `<name> <path> <sha12> <next verb>`.

## Upload

```text
LTJS check-upload "<data>/figure.png"
LTJS render upload --form function --no-stub --plan plan.json --arg panel=<key> --file "<data>/figure.png"
```

## Inline protocol

Hosts without `sourcePath` pass the file's text. `LTJS adapter <host>` prints their steps.
`need: "payload"` means nothing ran: follow those steps.

### Body server

`browser.body_server` lets a loader fetch its body from loopback. The user installs it on the
host; never start it yourself.

### Fill call protocol

Inline hosts run `calls[].rendered`, then `runner_payload` on a miss.

## Rules

- One run at a time, no parallel requests; never enumerate courses or runs.
- Never click, type or press keys in the Lt tab. Never submit, commit or finish.
- Run only rendered files. Never pass `initScript`, build page code by hand or work around a refusal.
- Login page or CAPTCHA: ask the user and wait.
- Any `fatal`, `ok: false` or `guard_trips > 0`: stop, tell the user and wait.
- `unsafe js_tmp_dir` (exit 2): tell the user; never loosen the folder's permissions.
- The guard answers No to `confirm()`; hand that step to the user.
