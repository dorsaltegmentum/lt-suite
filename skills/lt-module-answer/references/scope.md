<!--
SPDX-FileCopyrightText: 2026 dorsaltegmentum
SPDX-License-Identifier: AGPL-3.0-or-later
Choose the skip reason and RAT decision for items outside drafting.
-->

# Skips and RAT pages

List skipped ids under `skip` in draft.json, keyed by reason. `draft.py build` adds
`read-only-mirror` itself; name the writable source item in the packet.

| Case | Reason |
|---|---|
| Course feedback (asks for personal opinion) | `course-feedback` |
| User keeps an answered item | `already-answered` |
| Page decision `fill-from-sheet` | `rat-sheet` |
| Page decision `irat-policy` | `irat-policy` |
| `rat-user-leave` answering `rat-sheet-missing`, tRAT | `trat-answers-unavailable` |
| `rat-user-leave` answering `rat-sheet-missing`, iRAT | `rat-sheet` |
| Other `rat-user-leave` or policy skip | `user-excluded` |

Show every candidate page and its source, then record each reply in the user's words:

```bash
python3 "$S/page_kinds.py" mark --module M --mark N=trat|irat|not-rat --answer "<words>"
python3 "$S/page_kinds.py" choose --module M --page N --fill sheet|draft|leave --answer "<words>"
```

Team answers go into the user's `rat.answers_dir` folder (more: `rat.answers_dirs`). Only
`page_kinds.py` and the fill read it. Never open, list, quote, summarise or cite files there.
After building a drafted tRAT, classify again with `--answers A` before `validate_answers.py`.

Report pages mirror other pages: leave their items out of draft.json.
Unmapped panels still need researched answers; their write path gets a todo.
