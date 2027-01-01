<!-- SPDX-FileCopyrightText: 2026 dorsaltegmentum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# The full route

Read this only for one of its four extras: a time course, an illustration, a draw.io file or an interactive page.
It also serves when no Chrome, Edge or Chromium is installed.

`E` is the skill's `engine/` folder, absolute. Add `--config <file>` to any script for a non-default config.
Needs rsvg-convert, pdfinfo, pdftoppm and xmllint; `--final` also needs exiftool and qpdf or pikepdf.

Read `engine/README.md` (case format) and the rubric (`diagram.rubric_path` in the config, else `references/rubric-template.md`) first.
Read `references/extras.md` only for an illustration, a variant, study cards, an audit, or an Lt panel.

1. **Content.** Use the user's case material, then the configured source tiers, then a guideline for treatments. Never read `reference*.json`. State the claim in one sentence. List the findings; each needs a chain ending in it. Drop a connector you cannot defend and say so.
2. **Scaffold.** `python3 E/new_case.py CASE [--n N]`, in the user's folder or the lt-suite data folder. If CASE is not empty, ask. Ask whom to credit if `group` or `members` is required. Fill `case.json` and `content.py`.
3. **Place.** `python3 E/autoplace.py CASE [--seed N]` writes `layout.draft.py` (minutes for a large case). Copy it to `layout.py`, then edit and rerun `python3 E/layout_engine.py CASE` until problems, crossings and unrouted are 0.
4. **Treatments.** Check each `tx` box against the guideline and record it in `guideline-ledger.json`. No access: ask the user to paste the section. Not covered: name another source in the notes.
5. **Build.** `python3 E/build.py CASE`. Fix every failed gate and read every warning.
6. **Look.** `python3 E/grade_prep.py CASE PREP`, then view the full page in each palette and all 12 tiles. If you cannot view images, read `diagram-dump.md` and ask the user to look.
7. **Grade.** Follow `references/grade-through.md`. Fix everything below the rubric's passing level, rebuild, look again.
8. **Finish.** `python3 E/build.py CASE --final`. Hand over `deliver/<slug>.pdf` (submission copy), the `.drawio` masters and the HTML page as files. The user submits. Publish nothing.

`--trust-case` runs a case's Python from outside the data folder. Read every `.py` file in the case first.

## Rules of this route

- Every box, flag and range has its reason in `content.py`.
- Fix the diagram, never `floor.json` or `access.py`. If a gate cannot pass, stop and ask.
- Ask before rebuilding over the user's own draw.io edits.
- Ask before changing palettes, fonts or page limits.
