<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# What the captured fields mean

Each rule blocks a read that once gave a believable wrong value without an error.

## Pages and boundaries

- Page kind comes from structure, never from the title. A report page has `reportInfoPanels`. A Checkpoint page has `committed` and lacks `allPanels`. Every other page is content.
- `page_index` counts from 1 through `lessonFlowPages()`. `page_no` is the number in `/run/page/<n>`; report, checkpoint and Background pages have `page_no: null`.
- A Background page is always first, at `/run/background` with `route: "background"`. Flow page N after it is `/run/page/N-1`.
- Routes are measured from each page's `dataKey` and checked against the tab URL and the painted page. A page that fails the check gets no `url`, and `check-url` refuses it. `route_source: "datakey+location"` marks a measured capture; older captures still work for drafting and export.
- `checkpoint_pages` lists doors still closed. `checkpoints` lists every checkpoint, committed ones included, because Lt removes a committed one from the flow; `source` names the reader that saw it. With `checkpoints_container_present: false`, an empty list proves nothing.
- `has_completion_page` is read from the view model; the page is never opened. When true, `run_level_commit` records the whole-run Commit.

## Panels

- A panel is answerable when its `panelState` has an `input` key.
- `page.allPanels` gives view-model objects, whose `pluginKey` and `panelKey` are functions. Subpage panels are Backbone models with the same names as attributes. Each subpage child is counted once and keeps `parent_item_id`.
- Readers exist for `select`, `text-question`, `categories`, `table-question`, `kcImageLabelling`, `drag-and-drop` and `image-annotation`. Any other answerable panel is `unmapped` with `degrade.reason: unmapped-type`.
- `notebook` is the student's private notebook: always `unmapped`, `notebook-never-written`, input unread. It stays a manual task.
- `kcTextArea` text is in `content.theText`; its `text` field is empty. A content plugin without a reader keeps only the names of its keys.
- Lt's answer key (`panelState.modelAnswer`) is never read by capture. The fill skill reads it when `model_answer.read` allows.

## Answered tests

`answered` asks whether any cell the student could fill is non-empty. An unmeasured shape counts as answered, so a fill cannot overwrite work.

- `select`: positions in `input.selectedAnswers`, starting at 0.
- `image-annotation`: annotations. With `allowImageAndAnnotation`, an upload alone also counts.
- Labelling: a link in `input.linkedLabels` with both indices set; 0 is valid.
- `categories`: placements in `labelAnswerItems`, or the collection's length when that key is missing.

## Tables

- Rows have either `cells`, or `headerRow` and `columns`. Headers go to `constraints.column_headers` and `row_headers` and never count as answers.
- Body cells that match the author's grid exactly are `a` in `answered_evidence.filled_map`, uncounted, and copied to `constraints.authored_cells`. Every other non-empty cell is `#`.
- `author_grid.status` other than `read` (`absent`, `same-object`, `shape-mismatch`) means no comparison ran, so every non-empty body cell counts. `answered_suspect` then flags likely author text; `answered` does not change.
- `table_given_grids` in the receipt counts tables by that status. Receipts from 0.2.3 and earlier call it `table_author_grids`.

## Images

- `content.*` is the author's image; `input.*` is the student's upload. Upload panels take `presented_ratio` and `image_key` from `input`, annotate-only panels from `content`. `media[].role` names the image. The drafting brief leaves the student's upload out, because it is an answer.
- `[picture]` in a prompt, option or text stands for a picture inside that text. The report lists each item or panel that marks more pictures than it has saved images; look at those in Lt.
- `presented_ratio` is `naturalHeight / naturalWidth` of the stored image; screen size plays no part. An empty slot gives `null` and `degrade-todo` with `geometry-unknown-until-presented`: the capture worked, so keep the null. Its `key: null` media entry has nothing to download. Lt shrinks uploads to 1920 px on the longest side, so fill reads the ratio back after saving.
- Label pools are sorted, because the source order might reveal Lt's answer key.

## Flags, never decisions

- `rat_candidate`: every item on that page is multiple-choice. Decide from the page's own text and record it in `page-kinds.json`. Unflagged pages can still be tests.
- `mirror_of`: a later copy of an earlier panel, with the evidence in `basis`. Copies are not writable.
- `read_only`: `true` and `false` were measured. `null` is unknown, and nothing writes there.
