// Generated from shared/browser/guard.js by tools/sync_shared.py. Edit the source.
// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
/* guard.js: the never-submit guard alone. Run it right after every navigation:
 *
 *     python3 "$SKILL_DIR/scripts/_shared/ltcore/ltjs.py" render guard --form <form> [--plan plan.json]
 *
 * ltjs.py prepends lt_guard.js, so this body only reports the guard. A healthy guard returns ok, version,
 * navigate and policy; run() adds guard_trips and names any degraded part in guard_degraded.
 * An unhealthy guard returns the full status. The body runs
 * once all four lock: after Lt paints a page, or when render_wait_ms runs out. Pass the fill
 * plan with --plan so the navigate listener knows the stop and the checkpoint pages; without
 * it every page change is cancelled. A forbidden route returns
 * {ok:false, fatal:'forbidden-route'} before this body runs.
 */
const s = LtGuard.status();
return s.ok ? { ok: true, version: s.version, navigate: s.navigate, policy: s.policy } : s;
