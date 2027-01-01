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

const SUBMIT = [
  ['div with a listener', 'div', { text: 'Submit' }],
  ['div.btn Finish', 'div', { text: 'Finish', attrs: { class: 'btn btn-primary' } }],
  ['div.btn Complete', 'div', { text: 'Complete', attrs: { class: 'btn' } }],
  ['span with tabindex', 'span', { text: 'Submit', attrs: { tabindex: '0' } }],
  ['label', 'label', { text: 'Submit' }],
  ['a without href', 'a', { text: 'Submit' }],
  ['a with href', 'a', { text: 'Submit your coursework', attrs: { href: '#' } }],
  ['custom element', 'lt-button', { text: 'Submit' }],
  ['role=option', 'div', { text: 'Submit', attrs: { role: 'option' } }],
  ['role=radio', 'div', { text: 'Submit answer', attrs: { role: 'radio' } }],
  ['role=checkbox', 'div', { text: 'Mark as complete', attrs: { role: 'checkbox' } }],
  ['quoted data-bind key', 'div', { text: 'Submit for marking', attrs: { 'data-bind': "'click': y" } }],
  ['handler name in data-bind', 'div', { text: 'Go', attrs: { 'data-bind': 'css: x, click: $root.submitAnswer' } }],
  ['handler call in data-bind', 'button', { text: 'Go', attrs: { 'data-bind': 'click: function () { $root.finishAttempt(); }' } }],
  ['quoted key, unusual object', 'div', { text: 'Submit report', attrs: { 'data-bind': "'click': y" } }],
  ['bound handler in data-bind', 'div', { text: 'Go', attrs: { 'data-bind': 'click: $root.submitAnswer.bind($data, 1)' } }],
  ['icon named by one of its classes', 'button', { attrs: { class: 'btn btn-primary submit-btn' } }],
  ['handler name in onclick', 'span', { text: 'Go', attrs: { onclick: 'return submitForm(this)' } }],
  ['input submit without value', 'input', { attrs: { type: 'submit' } }],
  ['input image without alt', 'input', { attrs: { type: 'image' } }],
  ['aria-labelledby', 'button', { attrs: { 'aria-labelledby': 'x1 x2' } }],
  ['icon named by id', 'button', { attrs: { id: 'submitAnswer' } }],
  ['icon named by class', 'button', { attrs: { class: 'icon submit-btn' } }],
  ['icon named by name', 'a', { attrs: { name: 'finish_attempt' } }],
  ['whole command', 'div', { text: 'Yes, submit all my answers now' }],
  ['indented template text', 'div', { text: '\n' + ' '.repeat(400) + 'Submit\n' + ' '.repeat(400) }]
];
for (const [name, tag, o] of SUBMIT) {
  test('rx-guard: commit element blocked: ' + name, () => {
    const { env, G, reaches } = setup();
    env.ctx.document.getElementById = id => ({ x1: { textContent: 'Submit' }, x2: { textContent: 'attempt 1' } })[id] || null;
    assert.equal(reaches(tag, o), false);
    assert.equal(G.trips(), 1);
  });
}

test('rx-guard: commit wordings blocked on a button', () => {
  const { reaches } = setup();
  const texts = ['Submission', 'Final submission', 'Resubmission', 'Final answers', 'Lock in', 'Lock answer', 'Lock my answers',
    'End attempt', 'End module', 'End the quiz', 'Close attempt', 'Submit1', 'btnSubmit', 'Completing', 'Attempt complete',
    'Finish later', 'Complete my coursework', 'Submitted', 'Completed', 'Finished', 'Hand-in', 'Turn in', 'Send answers', 'Send my answer'];
  assert.deepEqual(texts.filter(text => reaches('button', { text })), []);
});

test('rx-guard: the icon inside a commit button and a control in a shadow root are blocked', () => {
  const { env, G } = setup();
  let fired = 0;
  const on = { click: () => { fired++; } };
  const icon = env.el('button', { on });
  icon.querySelectorAll = () => [env.el('img', { attrs: { alt: 'Submit' }, parent: icon })];
  env.dispatch(icon, 'click', { isTrusted: true });
  const host = env.el('lt-panel', { on });
  const inner = env.el('button', { text: 'Submit' });
  inner.parentNode = { nodeType: 11, host, parentNode: null };
  let stopped = false;
  env.window._l.find(l => l.type === 'click').fn({ type: 'click', target: host, composedPath: () => [inner, host], isTrusted: true,
    preventDefault() { stopped = true; }, stopImmediatePropagation() {} });
  assert.equal(stopped, true);
  assert.equal(fired, 0);
  assert.equal(G.trips(), 2);
});

test('rx-guard: a neutral part of a commit control does not hide the control', () => {
  for (const [tag, o, part, po] of [['a', { text: 'check Submit' }, 'i', { text: 'check', attrs: { class: 'btn-icon', tabindex: '-1' } }],
    ['div', { text: 'Submit now' }, 'b', { text: 'now' }], ['div', { text: 'Save and submit', attrs: { class: 'btn' } }, 'span', { text: 'Save' }],
    ['div', { text: 'Submit attempt', attrs: { 'data-bind': 'click: y' } }, 'svg', {}]]) {
    const { env, G } = setup();
    let fired = 0;
    const outer = env.el(tag, Object.assign({ on: { click: () => { fired++; } } }, o));
    env.dispatch(env.el(part, Object.assign({ parent: outer }, po)), 'click', { isTrusted: true });
    assert.equal(fired, 0, o.text);
    assert.equal(G.trips(), 1);
  }
});

test('rx-guard: a script press on a div that reads Check Answer needs a token', () => {
  const { env, G } = setup();
  let fired = 0;
  env.el('div', { text: 'Check Answer', on: { click: () => { fired++; } } }).click();
  assert.equal(fired, 0);
  assert.equal(G.trips(), 1);
});

/* The guard must not stand in the way of ordinary work: each control gets every event of a
 * press, and none is cancelled. */
const PRESS = ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click', 'dblclick', 'touchstart', 'touchend'];
function pressAll(env, el) {
  const evs = PRESS.map(t => env.dispatch(el, t, { isTrusted: true }));
  for (const k of ['Enter', ' ']) for (const t of ['keydown', 'keypress', 'keyup']) evs.push(env.key(el, k, t));
  return evs.every(ev => !ev.defaultPrevented);
}
const WORK = {
  'answer options': [
    ['label', 'Submit a stool sample'], ['label', 'Complete'], ['label', 'Complete heart block'],
    ['div', 'Complete', { role: 'radio', tabindex: '0' }], ['button', 'Submit a stool sample', { role: 'radio' }],
    ['div', 'Turn in bed every two hours', { role: 'option' }], ['div', 'Complete blood count', { role: 'checkbox' }], ['div', '', { role: 'radio', class: 'complete' }],
    ['div', 'The registrar must submit the form', { 'data-bind': 'click: $parent.select' }],
    ['div', 'Complete blood count', { 'data-bind': 'click: select' }], ['li', 'Finishing the antibiotic course'],
    ['input', '', { type: 'radio', value: 'submit' }], ['input', '', { type: 'checkbox', value: 'complete' }]
  ],
  'text areas and editors': [
    ['textarea', 'Submit', { 'aria-label': 'Submit your final answer' }], ['div', 'Submit', { contenteditable: 'true' }],
    ['input', '', { type: 'text', value: 'Submit', title: 'Final answer' }], ['select', 'Complete'], ['input', '', { type: 'file', class: 'imageUploadInput' }]
  ],
  'table cells': [['td', 'Complete'], ['td', 'Final answer'], ['th', 'Completed by'], ['td', 'Submitted specimens']],
  'drag targets': [
    ['div', 'Complete', { draggable: 'true', tabindex: '0' }], ['div', 'Submit a sample', { class: 'ui-draggable btn' }],
    ['div', 'Finish', { class: 'ui-draggable', 'data-bind': 'event: {dragstart: x}' }], ['div', 'Drop a label here', { 'data-bind': 'event: {drop: x}' }]
  ],
  'panel buttons': [
    ['button', 'Save'], ['button', 'Save answer'], ['button', 'Next'], ['button', 'Previous'], ['button', 'Continue'], ['button', 'Save and continue'],
    ['button', 'Check Answer'], ['div', 'Check Answer', { 'data-bind': 'click: submitAnswer' }], ['button', 'OK'], ['button', 'Cancel'],
    ['button', 'Finishing touches'], ['button', 'Completed by'], ['button', 'Submitted by'], ['button', 'Submission guidelines'], ['button', '', { class: 'icon-next', id: 'nextPage' }],
    ['button', 'Incomplete dominance'], ['button', 'Committee'], ['button', 'Show completed steps'], ['button', '', { title: 'Insert table' }], ['button', 'Go', { 'data-bind': 'click: submitComment, enable: complete' }]
  ],
  menus: [
    ['a', 'Before you submit', { href: '/x' }], ['a', 'Page 3 Complete', { href: '/x' }], ['a', 'Finishing touches', { href: '/x' }],
    ['a', 'Complete heart block', { href: '/x' }], ['div', 'Completed (3)', { role: 'tab' }], ['div', 'How to submit', { role: 'menuitem' }],
    ['a', 'Question 2: completed', { href: '/x' }], ['summary', 'Which form should you submit?']
  ],
  'media players': [
    ['button', '', { 'aria-label': 'Play' }], ['button', '', { class: 'vjs-play-control', title: 'Pause' }], ['button', 'Turn on captions'], ['button', 'Zoom in'], ['video', ''], ['audio', ''],
    ['input', '', { type: 'range', 'aria-label': 'Seek' }], ['div', '', { role: 'slider', tabindex: '0', 'aria-label': 'Volume' }]
  ],
  'page text': [
    ['p', 'When should you submit this specimen?'], ['h2', 'Final answer'], ['h2', 'Checkpoint'], ['span', 'Submitted'], ['span', 'Complete'],
    ['p', 'Submit your reflection to the group discussion below.'], ['p', 'Complete the table.']
  ]
};
for (const [group, list] of Object.entries(WORK)) {
  test('rx-guard: ordinary work passes: ' + group, () => {
    const { env, G } = setup();
    const stuck = list.filter(([tag, text, attrs]) => !pressAll(env, env.el(tag, { text, attrs })));
    assert.deepEqual(stuck, []);
    assert.equal(G.trips(), 0);
  });
}

test('rx-guard: a commit word in the surrounding panel, link or dialog does not block the control inside', () => {
  const { env, G } = setup();
  const inside = (outer, o, tag, text, attrs) => pressAll(env, env.el(tag, { text, attrs, parent: env.el(outer, o) }));
  const long = { text: 'Complete the table, then submit it to your tutor. '.repeat(60), attrs: { 'data-bind': 'event: {focusin: x}', id: 'submit-panel' } };
  assert.ok(inside('div', long, 'button', 'Save'));
  assert.ok(inside('div', long, 'textarea', ''));
  assert.ok(inside('div', long, 'p', 'the table'));
  assert.ok(inside('div', { text: 'Submit your reflection to the group discussion below. '.repeat(3), attrs: { tabindex: '-1' } }, 'p', 'below'));
  assert.ok(inside('div', { text: 'Submit your reflection', attrs: { tabindex: '-1' } }, 'textarea', ''));
  assert.ok(inside('div', { text: 'Submit your answers? OK Cancel', attrs: { tabindex: '-1', role: 'dialog' } }, 'button', 'Cancel'));
  assert.ok(inside('a', { text: '3. Anatomy Complete', attrs: { href: '/x' } }, 'span', 'Complete'));
  assert.ok(inside('div', { text: 'Next Submit', attrs: { class: 'btn-group' } }, 'button', 'Next'));
  assert.ok(inside('div', { text: 'Next Submit' }, 'div', 'Next'));
  assert.ok(inside('div', { text: 'Check Answer Save', attrs: { 'data-bind': 'click: submitAnswer' } }, 'button', 'Check Answer'));
  assert.ok(inside('div', { text: 'Submit your labels: Liver Kidney', attrs: { 'data-bind': 'event: {drop: x}' } }, 'div', 'Liver', { tabindex: '0', draggable: 'true' }));
  assert.ok(inside('div', { text: 'Submit Glossary', attrs: { 'data-bind': 'event: {focusin: x}' } }, 'a', 'Glossary'));
  assert.ok(inside('label', { text: 'Finish' }, 'span', 'Finish'));
  assert.ok(inside('div', { text: 'Submit', attrs: { contenteditable: 'true' } }, 'p', 'Submit'));
  assert.equal(G.trips(), 0);
});

test('rx-guard: Knockout answer data marks an option whatever its markup', () => {
  const { env, G } = setup();
  const original = env.ctx.ko.contextFor, data = { attributes: { answer: 'x' } };
  const options = ['Complete', 'Submit a stool sample'].map(text => env.el('div', { text, attrs: { 'data-bind': 'click: select' } }));
  env.ctx.ko.contextFor = el => options.includes(el) ? { $data: data } : original(el);
  assert.ok(options.every(el => pressAll(env, el)));
  assert.equal(G.trips(), 0);
});

test('rx-guard: commit wordings blocked on a link, a menu entry and a click-bound element', () => {
  const { env } = setup();
  const passed = [];
  const texts = ['Are you ready to submit?', "I'm finished", 'Finish up', 'Complete coursework', 'Step 2 Submit your report',
    '3. Submit report', 'Save and submit report', 'Section 1: mark as complete', 'Submit (3 of 3)', 'Submitting to tutor',
    'Submit report. ' + 'This sends the work of the whole group to the tutor. '.repeat(3)];
  for (const text of texts) {
    for (const [tag, attrs] of [['a', { href: '#' }], ['li', { role: 'menuitem' }], ['div', { 'data-bind': 'click: go' }]]) {
      if (text.length > 80 && tag === 'div') continue;
      if (pressAll(env, env.el(tag, { text, attrs }))) passed.push(tag + ' ' + text);
    }
  }
  assert.deepEqual(passed, []);
});

test('rx-guard: commit wordings blocked on a button: contractions and verb forms in a tooltip', () => {
  const { reaches } = setup();
  assert.equal(reaches('button', { text: "I'm finished" }), false);
  assert.equal(reaches('button', { text: '\u2713', attrs: { title: 'Submitting your report cannot be undone' } }), false);
  assert.equal(reaches('button', { text: '\u2713', attrs: { title: 'Submits your report to the tutor' } }), false);
  assert.equal(reaches('label', { text: 'Finish', attrs: { role: 'button' } }), false);
});

test('rx-guard: an icon button whose only text is a glyph is named by its id', () => {
  const { reaches } = setup();
  for (const text of ['\ue013', '\u2713', '\u2192']) assert.equal(reaches('button', { text, attrs: { id: 'submitAnswer' } }), false);
});

test('rx-guard: a long icon or a neutral part never hides the name of the control around it', () => {
  for (const [tag, o, part, po] of [
    ['a', { attrs: { href: '#', 'aria-label': 'Submit' } }, 'svg', { text: '.st0{fill:red}'.repeat(200) }],
    ['div', { attrs: { 'data-bind': 'click: go', title: 'Submit' } }, 'svg', { text: '.st0{fill:red}'.repeat(200) }],
    ['div', { text: 'Save and submit', attrs: { 'data-bind': 'click: go' } }, 'span', { text: 'Save and' }],
    ['lt-button', { text: 'check Submit' }, 'lt-icon', { text: 'check' }]]) {
    const { env, G } = setup();
    const outer = env.el(tag, o);
    assert.equal(pressAll(env, env.el(part, Object.assign({ parent: outer }, po))), false, tag);
    assert.ok(G.trips() > 0);
  }
});

test('rx-guard: clinical names that start with checkpoint or final answer pass on a link', () => {
  const { env, G } = setup();
  for (const text of ['Checkpoint inhibitors', 'Final answer: B']) assert.ok(pressAll(env, env.el('a', { text, attrs: { href: '#' } })), text);
  assert.equal(G.trips(), 0);
});

test('rx-guard: a click the guard fails to judge is blocked', () => {
  const { env, G } = setup();
  let fired = 0, reads = 0;
  const b = env.el('button', { on: { click: () => { fired++; } } });
  Object.defineProperty(b, 'textContent', { get() { if (reads++) throw new Error('gone'); return 'Check Answer'; } });
  b.click();
  const c = env.el('button', { text: 'Save', on: { click: () => { fired++; } } });
  c.getAttribute = () => { throw new Error('gone'); };
  env.dispatch(c, 'click', { isTrusted: true });
  assert.equal(fired, 0);
  assert.equal(G.trips(), 2);
});

test('rx-guard: a handler that holds one long word is read in linear time', () => {
  const { env } = setup();
  const word = 'x'.repeat(20000);
  const t0 = performance.now();
  for (const attrs of [{ onclick: 'a="' + word + '"' }, { 'data-bind': 'click: ' + word + ' y' }]) assert.ok(pressAll(env, env.el('div', { text: 'Go', attrs })));
  assert.ok(performance.now() - t0 < 3000);
});
