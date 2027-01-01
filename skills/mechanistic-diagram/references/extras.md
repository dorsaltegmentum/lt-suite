<!-- SPDX-FileCopyrightText: 2026 dorsaltegmentum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Extras

`E` is the skill's `engine/` folder.

## Illustration (`case.json` `"inset"`)

Set `INSET_SPAN` in `layout.py` and copy the shape of `"inset"` from `examples/toy-case/case.json`. `image`, `title` and `labels` are required; each label has `text` and `at: [x, y]` as fractions of the image.

- `"mode": "themed"`: an SVG with `viewBox="0 0 W H"` whose colours are tokens: `{canvas}`, `{ink}`, `{muted}`, `{label}`, `{cl_fill}`, `{cl_stroke}`, `{key_fill}`, `{key_stroke}`, `{anat.fill}`, `{anat.stroke}`, `{anat.text}` (any role). No extra packages.
- `"mode": "vector"` (needs potrace) or `"raster"`: a file in `assets/`. Needs opencv-python-headless and scikit-learn. `"anchors": ["#rrggbb"]` keeps a small focal colour. `python3 E/recolour.py SRC --palette ID --report` tests one file.

Give a third-party image generator a generic anatomy prompt only. Label with the case's own terms. Put the source in `"credit"`.

## Variant

`variants.py` holds `CORE` (ids to keep) or `CORE_DROP`, `BRIDGES = {"core": [(a, b, kind)]}` to reconnect chains, and `META = {"core": {...}}`.
`python3 E/variant_build.py CASE --variant core --autoplace` drafts a missing `layout_core.py` and builds. `--final` does not cover variants; clean their files with `python3 E/finalize.py FILE...`.

## Study cards (only on request)

`python3 E/anki_cards.py CASE` writes `deliver/<slug>-cards.tsv`. The user imports it.

## Audit or a changed version

- Audit an existing case: build it, then steps 6 and 7 of `full-route.md`. For a picture with no case folder, grade it against `grammar.md` and the rubric.
- `python3 E/diffviz.py CASE --accept` saves `accepted/`; later builds report changes. `python3 E/regress.py OLD NEW` proves two builds match.
- `python3 E/make_artifact.py`, `floor.py`, `access.py`, `textrules.py`, `consistency.py` and `guideline.py` run one check each; see `--help`.

## Lt panel: the placement TODO

This skill writes a TODO; `lt-module-fill` uploads. Copy `input_mode`, `accepts_upload` and `degrade` from the item's `target_geometry` in `module.json`.

- `accepts_upload: true` with a null `presented_ratio`: give the PNG's height / width. Lt downsamples to 1920 px on the longest side.
- `accepts_upload: false`: the panel never takes an upload. Say so, and say what the files are for instead.
- Always include: read the live `input.attributes` (`imageKey`, `annotations`) first. If anything is there, stop and ask the user before replacing it.

A diagram is submitted where the course takes it (`diagram.delivery.*`), never through Lt.
