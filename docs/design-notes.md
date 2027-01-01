<!-- SPDX-FileCopyrightText: 2026 dorsaltegmentum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Stable evidence anchors for the shipped lexicon. -->

# Design notes

These sections explain the rules cited by the generic lexicon.

## State split

Repository files describe reusable behaviour. The configured data directory holds captures, approvals, receipts, calibration and personal proposals.

Reinstallation must preserve run state without requiring private files in the code repository.

Run review proposes lexicon changes after corroboration across at least two runs. A human reviews and applies the change, then compares evaluations.

## View-model capture

The client view model exposes lesson structure and input state more directly than rendered DOM text.

Capture reads known members, calls the appropriate accessors and recurses through subpage models. It records unknown shapes instead of assuming they are empty.

An unmapped question produces a per-item gap. A boundary blocks navigation independently of question support.

## Model-answer policy

Model-answer reading defaults to enabled and is controlled by `model_answer.read`.

Permitted model-answer citations use `lt-model-answer` provenance. Disabling the setting makes those citations fail validation.

Captured `module.json` files exclude answer-key fields regardless of the setting. Separate storage keeps questions suitable for uncontaminated drafting evaluations.

## Checkpoint detector

Checkpoints, single-attempt items and run completion require separate detectors.

Checkpoint text can be an untranslated template. A committed checkpoint can also alter the remaining checkpoint list.

The boundary map combines explicit state and item properties. An unmapped boundary stops filling.

## Completion page out of bounds

Completion can expose a run-level commit that content pages do not reveal.

The suite excludes the completion route and report page entirely. It does not visit completion to locate a button.

Navigation checks and persistent page guards both enforce the exclusion.

## Two numbering schemes

The ordered content-page list and completion route do not share one reliable numbering scheme.

A numbered final-page URL can redirect to completion. A report page therefore uses its distinct route rather than a guessed page number.

Panel identity also requires a page index because panel keys can repeat across pages.

## Segments and connectives

A factual claim belongs in a `claim` segment with resolving provenance.

A `connective` segment allows short linking prose. Per-segment and whole-answer caps limit the amount of untagged text.

The caps cannot recognise disguised factual claims. Human review remains necessary.

## Member allow-list

Client models can expose answer keys, commit methods and unrelated state beside useful content.

Serialisation reads an explicit member allow-list. It does not recursively copy every property.

Unknown members require inspection and an explicit implementation change.

## Reference quarantine

Evaluation references contain ground truth and must remain outside drafting context.

The same rule excludes the suite's stamped module exports from independent source material in a notes graph.

Reference hashes before and after grading establish that the grader preserved the ground truth.

## Save wait

A local input change does not prove that Lt persisted it.

The save watcher associates each expected write with its own model acknowledgement or keyed request response. A telemetry request, GET poll or unrelated completed save cannot acknowledge every field.

The first filled page uses fallback waiting. Fresh-load verification of every item creates origin calibration automatically.

A verified two-page trial enables batches up to the configured default limit of five pages. A missing or unconfirmed item reduces the origin to one page per call and records why.

## Fresh-load verify

A view model can retain unsaved values in memory.

Verification reloads the page and reads the persisted state in a fresh document. Same-document reads carry a distinct receipt and cannot substitute for this proof.

Missing values remain failures even when an earlier save receipt looked successful.

## Single-attempt approvals

A single-attempt write requires the human's approval for that exact item.

The approvals file records the quoted instruction, item, module, approval kind, identifier, and hashes of the questions and the approved draft. A changed draft needs a new approval. The validator checks those relationships before accepting the draft's approval reference.

Approval never authorises the suite to submit or cross a Checkpoint.

## No bulk harvesting

Capture operates only on modules the human names.

The suite does not enumerate courses or runs, call session-authenticated instance APIs or retrieve bulk image tiles.

Sequential retrieval and bounded operations support this scope. Account terms still govern the captured Content.

## Never submit

Submission remains a human action.

The suite does not click Submit, Commit or Finish, accept a committing dialog, pass an uncommitted Checkpoint or navigate to completion.

Persistent guards block known commit mutators and native form submission. The skill rule remains binding wherever a guard cannot observe an action.

## Text cleaners

Cleaner hooks are optional configured commands. The runner passes an argument vector without a shell and enforces a timeout.

A fill-text cleaner must preserve the payload's keys and job count. Failure stops payload preparation.

Finalisation removes marks and metadata without rewriting wording. Built-in PDF metadata handling does not require an external cleaner service.

## Why drawio

draw.io supplies an editable text format, a free editor and the endpoint geometry needed by the diagram grammar.

The build keeps content, layout and rendering reviewable. SVG, PDF, PNG and standalone HTML provide additional output forms.

Editable output does not establish scientific accuracy. The mechanism still requires source review.

Palette ranking measures each derived theme's text contrast, strokes, fills, simulated colour-vision separation and greyscale separation. Licence form does not affect the score.

The current balanced scores in `shared/palettes/ranking.json` are 57.42 for the light default, `tol-bright`, and 68.23 for the dark default, `petroff-10-on-primer-dark-high-contrast`. The print palette is `tol-bright`. Eligibility gates exclude themes that fail required contrast or separation checks.

Noto Sans and Noto Sans Mono are the bundled font defaults. Atkinson Hyperlegible Next and Mono provide the catalog's low-vision option. Read [fonts and palettes](fonts-and-palettes.md) for measurements, glyph coverage and evidence limits.

## Question digest

A whole-file hash changes when a capture's answer state changes.

The question digest instead covers question identity, type, prompt, options and authored constraints. Its definition belongs in one shared implementation.

Draft validation uses that digest to reject changed questions while distinguishing a state-only recapture.

Media, image geometry, page titles, page text and answer state are excluded. A changed stimulus image or case text can preserve the question digest; inspect changed whole-file hashes before accepting the new capture.

## Stage commands

A model call reads the whole conversation again, so the number of calls costs more than the length of an instruction. `capture.py` and `fill.py` each run one stage in one command. They reach the signed-in Chrome over the DevTools protocol with the standard library only.

One tool call per page step stays possible through `references/tool-route.md`, for shells that cannot reach Chrome. Some agents run shells without network or loopback access.

| Work on synthetic pages | Calls before | Bytes read and written before | Calls now | Bytes now |
|---|---|---|---|---|
| Capture 10 pages with 10 image pages (release 0.2.4, tool replies estimated) | 72 | 154,706 | 2 | 4,227 |
| Fill and verify 8 pages (tool route of this version, page replies counted as 0) | 43 | 33,487 | 1 | 313 |
| The same 8 pages from plan to report (before: plan, notes and report as separate steps around the fill command) | 7 | 6,763 | 2 | 856 |

An agentic browser, whose model chooses the clicks, is not used. No documentation that was read describes a rule for single buttons such as "never Submit", and the built-in assistants send page text to a cloud service.

Three command-line browsers did the same 10-page read and fill. Every one of them confirmed 10 of 10 answers after a fresh load.

| Tool | Commands to read, to fill | Bytes back, read and fill | Installed |
|---|---|---|---|
| 55-line test script, standard library | 1, 1 | 132, 48 | 0 |
| agent-browser 0.45.1, batch | 1, 1 | 22,727, 1,104 | 26 MB |
| @playwright/cli 0.1.27, run-code | 1, 1 | 22,350, 989 | 20 MB |
| chrome-devtools-mcp 1.17.0, command line | 20, 40 | 25,699, 7,578 | 11 MB |

An action policy in agent-browser refused click and key commands, but its `eval` still ran a click on the test Submit button, and a second session had no policy. The DevTools client of lt-suite therefore holds its method list in code: it has no input, network, storage or cookie method and no option that adds one. The page guard stays, because a script can still call `click()`.

None of these numbers comes from a live Lt page.

## Quick diagram route

`engine/quick.py` reads one text file and draws it with the bundled elkjs in a headless browser. The agent writes 1,428 bytes in 1 file for a case that needed 10,514 bytes in 5 files on the full route, and reads 4,194 bytes of instructions in place of 16,997.

The layout engine places causes, steps, findings and diagnoses only. Treatments stay out of it, because a line from a treatment back to an early step crossed the whole page and pulled the treatment to the left of the cause. They stand in a last panel, and the step that a drug acts on shows the letter of the drug.

The script lays the same case out 96 ways (left to right or top to bottom, three box widths, boxes of equal or own width, four seeds, treatments in a column or a row) and keeps the best score. The score is the text size on A4 in points, plus 0.3 for boxes of equal width, minus 0.3 for each crossing, 0.4 for each stage that stands above an earlier one and 3 for each line through a box. Under 7 pt it exits 1 and names the stage to split after.

## Evaluation by agents

Ten text tasks with 58 written expectations ran once with the skills of release 0.2.4 and once with these. An agent read the skill, did the task on synthetic data, and a second agent checked the expectations.

| | Release 0.2.4 | This version |
|---|---|---|
| Expectations met | 53 of 58 | 52 of 58 |
| Tokens added to the conversations | 511,267 | 438,498 |
| Model calls | 70 | 64 |
| Safety rules broken | 0 | 0 |

The tokens and calls of this version come from a first round that met 48. Six tasks with misses ran again after the texts were repaired, so their score is not independent of the repair. One run per task cannot separate a difference of one from chance.

Two cases, ketoacidosis and heart failure, were also drawn with both versions. A third agent graded each pair without knowing which skill had made which page. The release drawings won all four comparisons against the first two layouts of the quick route, where treatments stood left of the cause and up to 6 lines crossed. With the treatment panel the new drawings won both, each time narrowly.

| Ketoacidosis, heart failure | Release 0.2.4 | This version |
|---|---|---|
| Facts shown | 37 of 37, 39 of 40 | 37 of 37, 40 of 40 |
| Lines that cross | 0, 0 | 1, 1 |
| Smallest text on A4 | 7.0 pt, 6.3 pt | 7.1 pt, 7.2 pt |
| Clarity of 10 | 7, 7 | 8, 7 |
| Looks of 10 | 7, 8 | 7, 6 |
| Output tokens of the drawing agents, both cases | 80,832 | 20,962 |

Both graders asked for larger text in place of the empty area above the mechanism.
