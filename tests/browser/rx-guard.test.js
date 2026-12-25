// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
/* lt_guard.js: commit labels, commit elements and policies that must not slip past the guard. */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const H = require('./harness.js');
const RUN = '/i/inst0001/student/courses/1/runs/101/run';

function setup() {
  const env = H.makeEnv();
  env.loadShared('lt_guard');
  /* true when a trusted click on the built element reaches its own handler */
  const reaches = (tag, o) => {
    let fired = 0;
    const el = env.el(tag, Object.assign({}, o, { on: { click: () => { fired++; } } }));
    env.dispatch(el, 'click', { isTrusted: true });
    return fired > 0;
  };
  return { env, G: env.ctx.LtGuard, reaches };
}

test('rx-guard: a stricter policy survives any number of later policies', async () => {
  const { G } = setup();
  const plan = o => Object.assign({ mode: 'plan', origin: H.DEFAULT_ORIGIN, instance: 'inst0001', course_id: 1,
    run_id: 101, mapped: true, page_map: { 1: 1, 2: 2, 3: 3 }, url_map: {}, checkpoint_indexes: [],
    report_indexes: [], never_indexes: [], never_routes: [], stop_before_page: null }, o);
  const add = p => G.run(p, async () => ({ ok: true }), { render_wait_ms: 0 });
  const url = H.DEFAULT_ORIGIN + RUN + '/page/2';
  await add(plan({ tag: 'first' }));
  await add(plan({ stop_before_page: 2 }));
  for (let i = 0; i < 25; i++) await add(plan({ tag: 't' + i }));
  assert.equal(G.allowed(url).reason, 'at-or-past-stop');
  const before = G.policies().length;
  for (let i = 0; i < 25; i++) await add(plan({ tag: 'first', check_answer_keys: [[1, 'k' + i]] }));
  assert.equal(G.policies().length, before, 'check keys must not grow the policy list');
});
