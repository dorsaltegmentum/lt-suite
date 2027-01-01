<!-- SPDX-FileCopyrightText: 2026 dorsaltegmentum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# The diagram grammar

Every mark is a claim. The engine draws the glyphs, colours and heads; you choose the role and kind.
Connector meanings follow SBGN Activity Flow.

| Role | Meaning | Mark |
|---|---|---|
| `risk` | risk factor or predisposition | dice |
| `mech` | mechanism step | cog |
| `anat` | normal anatomy or physiology the mechanism needs | human, dashed border |
| `sign` | sign or symptom | stethoscope |
| `inv` | investigation result | test tube |
| `dx` | diagnosis, confirmed or ruled out | clipboard |
| `tx` | treatment | medical bag |

| Kind | Claim | Line |
|---|---|---|
| `stim` | X causes, increases or leads to Y | solid, arrowhead |
| `inh` | X (a treatment) blocks or reduces Y | solid, T-bar |
| `excl` | evidence X argues against Y | dotted, T-bar |
| `req` | Y depends on the normal anatomy or physiology X | dashed, arrowhead |

- "X increases Y" (`stim`) and "Y cannot happen without X" (`req`) are different claims.
- Never write the relation in words beside a connector. A label names what moves along it.
- Colour never carries a meaning alone; in an audit, check that heads, dashes and glyphs do too.
- Up and down arrows sit inside a box beside a named quantity. `lab=` draws them.
- Bold marks the key steps of the chain.
- Flags need a reason in `FLAG_REASONS`: `urgent` (time-critical), `pitfall` (common trap), `high_yield` (key concept).
- Stages read in story order. Every finding needs a chain of connectors that ends in it.
