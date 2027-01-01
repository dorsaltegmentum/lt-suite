# Micrographs for upload panels

Use an `upload-and-annotate` panel for an annotated copy of the student's own micrograph.

The student captures one field from the slide viewer named by their course.
Capture by hand or use the viewer's own export.

Do not bulk-download tiles.

## Annotate offline

Use `python3 "$SKILL_DIR/scripts/annotate_micrograph.py"` to draw leader lines and a caption.
Save the annotated copy as JPEG or PNG.

Use `--probe` to check that a point lands on tissue.
Use `python3 "$SKILL_DIR/scripts/gridref.py"` to read coordinates from a grid.

Label style rules come from `annotate.naming_rules` in the configuration.
Print them before labelling:

```bash
python3 "$SKILL_DIR/scripts/annotate_micrograph.py" --help-rules
```

An empty naming-rule list adds no label style rules.

Keep the marks inside the uploaded image.
Lt's separate annotation overlay has no tested write path.

An `image-annotation` panel with `allowAnnotation` accepts no upload.
Record a TODO for that panel.

## Upload to the exact panel

Probe the page and identify the target by `(page_index, panel_key)`.

Lt renders file inputs lazily. Scroll to the bottom before checking their presence.
DOM order does not follow numeric panel-key order.

An occupied target requires approval before replacement.
Keep that approval separate from the later mechanical confirmation.

Render the upload script:

```bash
python3 "$SKILL_DIR/scripts/_shared/ltcore/ltjs.py" render upload --arg panel=<key> --file <png> --module <module.json> --answers <answers.json>
```

A single-attempt item also needs its recorded approval (`emit_fill.py approve`), and `--file` must carry a
file name from the approved draft's `asset_refs`. Approvals bind that name, not the image's bytes.
The script refuses a read-only or locked panel, and a single-attempt one without that approval.

Run the generated file through your browser tool's evaluate-file action.

`$SKILL_DIR/scripts/browser/upload.js` sets the panel's own file input from embedded bytes.
It clears `input.value` first and dispatches `change`. It never clicks.
With no dialog the upload may still be running: keep that tab on the page and verify in a new tab.

## Accept one replacement dialog per upload

Uploading over an existing image opens Lt's "Replace existing picture?" dialog.
`upload.js` reports `dialog_open: true` and records one pending upload for that panel.

After an approved replacement, write the dialog arguments and render the confirmation script:

```bash
python3 "$SKILL_DIR/scripts/emit_fill.py" dialog-args --module <module.json> --panel <key>
python3 "$SKILL_DIR/scripts/_shared/ltcore/ltjs.py" render confirm_dialog --args-file <printed path>
```

Run the generated file through your browser tool's evaluate-file action.

The script accepts one dialog bound to that upload and refuses any other. Never loop it.
Save its receipt and record it: `emit_fill.py record --module <module.json> --dialog <receipt>`.

| Trap | Required action |
|---|---|
| A second dialog is open after the first is accepted. | Stop and report it. A dialog with no pending upload is refused, so it waits for the user. |
| Equal-size replacements preserve `presentedRatio`. | Verify replacement with `imageKey`. The ratio cannot distinguish images with equal dimensions. |
| A dialog is unrecognised or commit-shaped. | Stop confirmation and report it. Never broaden matching from button labels alone. |

Read the upload result back and verify persistence from a fresh load.
Do not infer success from a closed dialog or unchanged image dimensions.

## File the annotated copy

File a copy into the notes graph only when `notes.graph_path` is set.
Use `notes.assets_dir` for the asset destination.

Choose a descriptive filename for the annotated image.
Leave notes filing disabled when `notes.graph_path` is empty.

Labels follow `--font`, `annotate.font_path`, `fonts.labels.sans`, `fonts.pdf.sans`,
then base sans. Missing families fall through Noto to the OS font. Missing files
print a reason before Pillow's default. The Lt upload stays yellow on black.

Palette copies follow the selected PDF palettes, including print. Each uses the
palette mantle, caption text and distinct mark shapes with a colour key. Copies
alone gain key rows and a 1920 pixel cap. `--palette lt` disables copies for one
render; `annotate.palette_copies = false` sets that choice in config.

After verified upload and capture, run `annotate_micrograph.py rendered.jpg
media/lt-demo-u5.jpg --file-copies`. This files copies and `<stem>.copies.json`
without touching the captured upload. Export checks sha256 binding for the linked
upload and each copy. Existing unowned or edited copies require `--overwrite`.
