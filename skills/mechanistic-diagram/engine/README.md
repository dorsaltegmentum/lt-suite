<!-- SPDX-FileCopyrightText: 2026 dorsaltegmentum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Authoring a case

Copy the shapes in `../examples/toy-case/`: every role, connector kind, flag, lab range and stage option appears once.
`E` is this folder. What each mark claims: `../references/grammar.md`. Each script documents itself (`--help` and its module docstring).

## `content.py`: what the diagram says

```python
from casekit import NBSP, UNIT_RULE, PLUS_RULE, Content, keep_together
CLUSTERS = {"mech": "MECHANISM", "find": "FINDINGS"}      # stage id -> title, in story order
C = Content(bind_rules=[UNIT_RULE, PLUS_RULE, *keep_together("enzyme X")])
NODES, EDGES, n, e = C.nodes, C.edges, C.n, C.e
n("m_low", "mech", "Low enzyme X activity", "mech", bold=True)      # id, role, text, stage
n("i_s", "inv", "Substrate S 48 µmol/L (normal 2–10)", "find",
  lab=[dict(value=48, lo=2, hi=10, at="48")], flags=("pitfall",))
e("m_low", "i_s")                                          # kind defaults to "stim"; label= names what moves
PAIRS = [("e_diet", "inv", "Ordinary intake", "x_diet", "Dietary excess")]   # evidence against a diagnosis
C.pairs(PAIRS, "find")
ITALIC = ()                                                # or textrules.auto_italic(NODES)
FLAG_REASONS = {"i_s": "pitfall: why"}
RANGE_SOURCES = {"i_s": "where the range comes from"}
```

- Roles: `risk mech anat sign inv dx tx`. Kinds: `stim inh excl req`. Flags: `urgent pitfall high_yield`.
- Declaration order is drawing order.
- A lab with no stated range takes `flag="high"` or `"low"` instead of `lo` and `hi`. The engine draws the arrow and bar.
- Bind rules keep a value with its unit and a name on one line.

## `layout.py`: where it sits

`new_case.py` writes the file with a comment on every field. The grid counts from 0.

- `POS[id] = (col, row)`, or `((c0, c1), row)` for a bar. Every box needs one.
- `SPAN[stage]`, `KEY_SPAN`, `INSET_SPAN` = `(first col, last col, first row, last row)`.
- `HINT[(a, b)] = dict(shape="ZH", sx=0.5, tx=0.3, ch="trunk")` steers one connector.
- Optional: `GROUPS`, `GROUPS_ABOVE_ROW`, `W_MAX`, `MIN_H`, `NUDGE_X`.

If the build reports a problem: move the box first, add a `HINT` second, widen with `W_MAX` third.
Keep connectors short and running right or down.

## `case.json`

Required: `slug`, plus `diagram.header.required_fields` (default `title`).
Optional: `subtitle`, `group`, `members`, `aria_label`, `diagram_name`, `verify_probe` (a box id), `sources` (`[{"label", "path"}]`, checked against the boxes), `stages` (`[{"id", "n", "icon", "when"}]`), `timeline`, `key`, `role_icons`, `glyphs`, `inset`.
Icon names are the keys of `ICONS` in `icons.py`.

## Other files

- `artifact_content.py`: the words of the HTML page. The build skips the page while a field says `TODO`. `LEDE` and `FIGCAPTION` are HTML.
- `guideline-ledger.json`: one entry per `tx` box; `guideline.py` gives the format and the current text hash rule.
- `variants.py`, `layout_<variant>.py`: see `../references/extras.md`.

## What the build does

Stops on: missing or `TODO` fields, layout problems, crossings, unrouted connectors, PDFs over 1 page, contrast below WCAG AA, any `floor.json` minimum.
Warns on: widows, unchecked treatments (`guideline.py`), facts not found in `sources` (`consistency-report.md`), over 80 boxes, changes since `accepted/`.

| Output | Contents |
|---|---|
| `final-<palette>.{svg,pdf,png}` | one page per palette |
| `<slug>.drawio`, `<slug>-<palette>.drawio` | editable masters |
| `deliver/` | files to hand over; `<slug>.pdf` and `<slug>.png` use the print palette |
| `<OUT_NAME>` | standalone page: Read, Present, Trace, Quiz |
| `checks/` | colour-vision renders, `diff-overlay.png`, `final-report.json` |

A build without `--final` replaces `deliver/` with drafts that still hold metadata.
Optional draw.io check: run `verify.js` (`python3 E/mkverify.py CASE` prints its path) in an app.diagrams.net tab, and save the result as `verify-result.json` with `drawio_sha256` set to the master's SHA-256.
