<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Setup questions

Ask each value separately. Show the loaded value or default. Skip a key the user leaves empty.

## Base

- `lt.origin`: scheme and host only, such as `https://example.lt.app`.
- `institution.name`, optional `institution.unit_code`.
- `paths.data_dir`: default from `locate`.
- Optional `notes.graph_path`, then `notes.format`: logseq, obsidian or markdown.
  Set `export.outputs.notes_graph = true` only if the user wants graph output.
- Optional `curriculum.root`.
- `export.outputs.flashcard_source`, then `export.outputs.tracker_handoff`: yes or no.
- `tiers.tier`: keep the 4 neutral tiers or supply edited labels.
- `model_answer.read`, default true: reads Lt's model answer from page data into a separate reference.

## RAT

1. "Do you keep RAT answer sheets in folders the agent may read to enter into Lt?"
   No (default) or Yes. Sheets never feed drafting.
2. If yes, one folder per line. First: `rat.answers_dir`; rest: `rat.answers_dirs`.
   Add `--verbose` to the doctor step and show each root with its file count. A folder must not overlap the data folder,
   notes graph or curriculum root; if one is refused, name its key and ask again.
3. Team RAT: From my sheets (`from_dir`); Ask each time (`ask`, default); Leave (`skip`). Key `rat.trat`.
4. Individual RAT: Leave (`skip`, default); Enter my sheets (`from_dir`); Ask (`ask`). Key `rat.irat`.
   An iRAT is closed-book; the agent never drafts it.

## Check Answer

Then ask the Check Answer question alone and wait:

- Question: "After your drafts are written and verified, should the fill press Lt's Check
  Answer on multi-attempt items and change each answer until Lt marks it correct?"
- No (default): "The fill never presses Check Answer. You can press it yourself while you review."
- Yes: "Multiple-choice, labelling and categorisation items only. Each item is pressed until
  Lt marks it correct or locks it, or no untried answer is left; there is no press limit.
  Never on single-attempt items, graded items, or pages you mark as team or individual
  tests; candidate pages are listed before the pass, current marks are reused, and unknown
  or stale pages ask once per current classification. Your cited draft stays as written,
  every attempt goes into the fill report, and where Lt's answer differs the export shows
  both. Lt may log each attempt, so check your course's rules first."

Set `fill.check_answer.enabled = true` only after Yes.
With manual paste, say that each page's check call needs one paste.

## Browser

Show numbered options; the user may answer with the number.

- Browser path Q1 (`browser.adapter`):
  1. Automatic (`auto`, default): Claude in Chrome, lt-chrome, Playwright MCP, then manual paste.
  2. Claude in Chrome (`claude-in-chrome`).
  3. A Chromium browser through lt-chrome (`chrome-devtools-mcp`).
  4. Manual paste (`manual-paste`).

  Options 2 and 4 load no lt-chrome tools; skip Q2 to Q5 for them.
- After Chromium or Automatic, ask Q2: which browser holds the signed-in Lt session? `browser.chromium`:
  1. chrome (default), 2. chrome-beta, 3. chrome-dev, 4. chrome-canary, 5. chromium, 6. edge, 7. brave, 8. vivaldi, 9. other.
- After another browser, ask Q3 for the folder above the Profile Path at `chrome://version`
  (drop the final part, such as Default). Key `browser.chromium_user_data_dir`.
  Ask it for a listed browser only if doctor reports the folder missing.
- After Chromium or Automatic, ask Q4 for the attach method:
  1. Auto-connect (default): version 144+, remote debugging on at `chrome://inspect/#remote-debugging`,
     and the user's approval when prompted.
  2. The DevTools address of a browser started with `--remote-debugging-port` and its own
     `--user-data-dir`; recent browsers ignore the port on the default profile.
- Only after the address option, ask Q5 for `browser.devtools_url`, such as `http://127.0.0.1:9222`.
  HTTP on `127.0.0.1` or `[::1]` with a port only. Auto-connect keeps this key empty.

## Palettes

Run `python3 "$SKILL_DIR/scripts/preview.py" palettes --top 6`. Show the PNGs or their paths, with the contrast table.
Also offer Everforest Dark Medium, Catppuccin Frappé and Catppuccin Latte.
Ask for 1 to 3 export palettes (`style.palettes`), then 1 light print palette (`style.print_palette`).
On a derivation error, show the failing pair and offer another palette.

## Fonts

Run `python3 "$SKILL_DIR/scripts/preview.py" fonts --top 6`. Show licence, availability and sample PNGs.
Default pair: Noto Sans and Noto Sans Mono. Low vision: Atkinson Hyperlegible Next and Mono.
Also offer Adwaita Sans and Mono.

1. Ask which sans page PDFs and micrograph labels should use (`fonts.sans`).
2. Ask which mono page PDFs should use (`fonts.mono`). Keep `[fonts.pdf]` empty to inherit both.
3. Ask whether diagrams and labels should use the same fonts: same (recommended),
   separate diagram fonts, or separate diagram and label fonts.
   Separate diagram fonts: box sans (`fonts.diagram.sans`), then title and header mono (`fonts.diagram.mono`).
   Separate labels: `fonts.labels.sans`; empty inherits the PDF sans.

Tell the user: a missing family falls back to Noto. Without Noto, PDFs and labels use SF Pro (macOS),
Segoe UI (Windows) or DejaVu (Linux), and diagrams fail.
Downloadable font: run `python3 "$SKILL_DIR/scripts/setup.py" fetch-font <id>`, show its URLs, files and hashes, and ask.
Add `--yes` only after the user says yes. The user installs package-manager fonts.
