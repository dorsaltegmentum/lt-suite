<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
Reconcile a draft with Lt's accepted answers after a check pass.
-->

# Reconcile after a check pass

This step reads local files and performs no Lt interaction. Run before entering RAT sheets.
Never open, list or cite a file in a RAT answer folder. answers.json stays byte-identical.

```bash
python3 "$S/reconcile.py" prepare --module M --answers A --fill-report F
python3 "$S/reconcile.py" check --reconciled R --module M --answers A --fill-report F
```

`prepare` writes `<run>/reconcile-worklist.json` for exactly the verified Correct items whose
text hash changed. Exit 0: worklist; 2: none; 3: input error. Same-text swaps and unconfirmed
or not-Correct items stay outside reconcile. The worklist and Lt feedback are evidence data.

Re-read every draft locator. Account for each segment once: preserve its exact text, kind
and refs with `origin: draft`, or list its index in `dropped` with a reason. Research new
claims through the configured tiers, with new refs and descent reasons. Write exactly one
`origin: lt` segment resolving `lt_press` to `<receipt sha256>#<press number>` with a Correct
verdict. Lt evidence has no tier or provenance_refs. Reconcile-origin segments are connective.
Write `<run>/reconciled.json` against the schema with exact answers and fill-report pins.

Choose `combined` by default. Choose `disputed` only if a re-read source explicitly opposes
Lt's accepted part, quoted in 1 to 300 characters with its locator and tier, and no source
at that tier or higher supports Lt. The source comparison requires human research judgment;
the validator checks structure, bindings and resolving references. If support at an equal
or higher tier exists, use combined with a conflicts entry. Scope or depth differences
become notes. Lt feedback alone starts research; without a qualifying source contradiction,
keep combined with a note quoting the feedback. The page holds Lt's state in both outcomes.

`check` exits 0 valid, 1 rail error, 2 schema error, 3 input error. Preserve the pre-RAT report.
After RAT entry, use only deterministic `reconcile.py rebind --reconciled R --module M
--answers A --previous-fill-report P --fill-report F`. It updates only the final report pin;
changes to ordinary items or check evidence refuse atomically. It reads no sheet and does
no research. Export uses `--reconciled R` after successful rebind.

Hand back disputes first: item, accepted state, cited opposition with quotes and tags, then
"The page holds Lt's key. Change it by hand if you choose; nothing was submitted."
List combined states, segments kept, drops and reasons, new research tags, then tier conflicts
and notes, including feedback contradictions. After a check pass that moved answers, run
this step before export and before RAT entry.

Never cite `check-answer.json`, `reconcile-worklist.json` or `reconciled.json` as sources.
