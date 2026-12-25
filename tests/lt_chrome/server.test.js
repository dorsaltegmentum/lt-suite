// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
'use strict';
// The MCP server over stdio. The browser tests start a headless Chromium with a temporary profile.
const test = require('node:test');
const assert = require('node:assert/strict');
const cp = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const LAUNCHER = path.join(__dirname, '..', '..', 'shared', 'lt_chrome', 'lt-chrome.cjs');
const chrome = require(LAUNCHER);

function findChromium() {
  const roots = [process.env.PLAYWRIGHT_BROWSERS_PATH, '/opt/pw-browsers', path.join(os.homedir(), '.cache', 'ms-playwright')].filter(Boolean);
  const found = [process.env.LT_TEST_CHROMIUM].filter(Boolean);
  for (const root of roots) {
    let names = [];
    try { names = fs.readdirSync(root); } catch (_) { /* Not installed here. */ }
    names.filter((n) => /^chromium-/.test(n)).forEach((n) => ['chrome-linux64', 'chrome-linux'].forEach((d) => found.push(path.join(root, n, d, 'chrome'))));
  }
  return found.find((f) => fs.existsSync(f));
}
const CHROMIUM = findChromium();
const skip = CHROMIUM ? false : 'no Chromium found; set LT_TEST_CHROMIUM';

function start(dir, browser) {
  const env = {HOME: dir, USERPROFILE: dir, XDG_CONFIG_HOME: path.join(dir, 'config'), XDG_CACHE_HOME: path.join(dir, 'cache'), APPDATA: dir, LOCALAPPDATA: dir, PATH: ''};
  fs.writeFileSync(path.join(dir, 'lt-suite.toml'), '[browser]\n' + Object.keys(browser).map((k) => k + ' = ' + JSON.stringify(browser[k]) + '\n').join(''));
  const child = cp.spawn(process.execPath, [LAUNCHER], {cwd: dir, env, stdio: ['pipe', 'pipe', 'inherit']});
  const waiting = new Map();
  let id = 0;
  require('node:readline').createInterface({input: child.stdout}).on('line', (line) => { const m = JSON.parse(line); waiting.get(m.id)(m); });
  function rpc(method, params) {
    return new Promise((resolve) => { waiting.set(++id, resolve); child.stdin.write(JSON.stringify({jsonrpc: '2.0', id, method, params}) + '\n'); });
  }
  async function call(name, args) {
    const r = (await rpc('tools/call', {name, arguments: args || {}})).result;
    return {text: r.content[0].text, error: !!r.isError};
  }
  function stop() { return new Promise((resolve) => { child.on('exit', resolve); child.stdin.end(); }); }
  return {rpc, call, stop};
}
function temp(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lts-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true, maxRetries: 5}));
  return dir;
}
async function chromium(t) {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'lts-'));
  const child = cp.spawn(CHROMIUM, ['--headless', '--no-sandbox', '--no-first-run', '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank'], {stdio: 'ignore', env: {...process.env, HOME: profile}});
  // Hooks run in the order they are added, so one hook stops Chromium before it removes the profile.
  t.after(async () => {
    await new Promise((resolve) => { child.on('exit', resolve); child.kill('SIGKILL'); });
    fs.rmSync(profile, {recursive: true, force: true, maxRetries: 10});
  });
  const file = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300; i++) {
    try { const [port, wsPath] = fs.readFileSync(file, 'utf8').split('\n'); if (wsPath) return {profile, port: Number(port), wsPath}; } catch (_) { /* Still starting. */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error('Chromium wrote no DevToolsActivePort');
}
async function site(t) {
  const server = http.createServer((req, res) => {
    res.setHeader('Content-Type', 'text/html');
    res.end('<title>Synthetic ' + req.url + '</title><p>page</p>');
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => { server.closeAllConnections(); server.close(); });
  return 'http://127.0.0.1:' + server.address().port;
}

test('lt-chrome server: lists exactly 5 tools before any browser exists, then exits with the host', async (t) => {
  const s = start(temp(t), {chromium: 'other', chromium_user_data_dir: path.join(os.tmpdir(), 'lts-absent')});
  assert.equal((await s.rpc('initialize', {protocolVersion: '2025-03-26'})).result.protocolVersion, '2025-03-26');
  const tools = (await s.rpc('tools/list')).result.tools;
  assert.deepEqual(tools.map((x) => x.name), ['list_pages', 'select_page', 'navigate_page', 'evaluate_script', 'take_screenshot']);
  assert.ok(JSON.stringify(tools).length < 1100, 'tools/list costs tokens in every session');
  assert.deepEqual((await s.rpc('ping')).result, {});
  assert.equal((await s.rpc('tools/call', {name: 'click', arguments: {}})).error.code, -32602);
  const absent = await s.call('list_pages');
  assert.ok(absent.error); assert.match(absent.text, /cannot read .*DevToolsActivePort \(ENOENT\)/);
  assert.equal(await s.stop(), 0);
});
test('lt-chrome server: refuses inline text, other arguments and unsuitable paths without a browser', async () => {
  const tools = Object.fromEntries(chrome.TOOLS.map((x) => [x.name, x])), b = chrome.browserTools({browser: {devtools_url: ''}, profile_dir: '/absent'});
  const refuses = (name, args, message) => assert.rejects(b.call(tools[name], args), message);
  await refuses('evaluate_script', {function: '() => 1'}, /inline script text is refused/);
  await refuses('evaluate_script', {function: '() => 1', sourcePath: __filename}, /inline script text is refused/);
  await refuses('evaluate_script', {sourcePath: 'relative.js'}, /absolute path of a .js file/);
  await refuses('evaluate_script', {sourcePath: 'https://example.invalid/a.js'}, /absolute path of a .js file/);
  await refuses('evaluate_script', {sourcePath: path.resolve('/absent.js')}, /ENOENT/);
  await refuses('evaluate_script', {sourcePath: __filename, format: 'script'}, /unsupported argument: format/);
  await refuses('navigate_page', {url: 'http://127.0.0.1/', initScript: 'x'}, /unsupported argument: initScript/);
  await refuses('navigate_page', {url: 'http://127.0.0.1/', handleBeforeUnload: 'accept'}, /unsupported argument: handleBeforeUnload/);
  await refuses('navigate_page', {url: 'javascript:alert(1)'}, /http or https/);
  await refuses('navigate_page', {url: 'file:///etc/hosts'}, /http or https/);
  await refuses('select_page', {pageId: '1'}, /pageId must be a number/);
  await refuses('take_screenshot', {filePath: path.resolve('/tmp/shot.txt')}, /absolute .png/);
});
test('lt-chrome server: a script over 8 MB is refused', async (t) => {
  const file = path.join(temp(t), 'big.js');
  fs.writeFileSync(file, ''); fs.truncateSync(file, 8 * 1024 * 1024 + 1);
  await assert.rejects(chrome.browserTools({browser: {devtools_url: ''}, profile_dir: '/absent'}).call(chrome.TOOLS[3], {sourcePath: file}), /at most 8 MB/);
});
test('lt-chrome server: a DevTools address naming another host is never contacted', async (t) => {
  const seen = [];
  const fake = http.createServer((req, res) => {
    res.end(JSON.stringify({webSocketDebuggerUrl: 'ws://192.0.2.1:9/devtools/browser/x'}));
  });
  fake.on('upgrade', (req, socket) => { seen.push(req.url); socket.end('HTTP/1.1 403 Forbidden\r\n\r\n', () => socket.destroy()); });
  await new Promise((r) => fake.listen(0, '127.0.0.1', r));
  t.after(() => fake.close());
  const b = chrome.browserTools({browser: {devtools_url: 'http://127.0.0.1:' + fake.address().port}});
  await assert.rejects(b.call(chrome.TOOLS[0], {}), /refused the DevTools connection \(HTTP\/1.1 403/);
  assert.deepEqual(seen, ['/devtools/browser/x']);
});
test('lt-chrome server: drives Chromium through DevToolsActivePort', {skip}, async (t) => {
  const b = await chromium(t), base = await site(t), dir = temp(t);
  const s = start(dir, {chromium: 'other', chromium_user_data_dir: b.profile});
  assert.match((await s.call('list_pages')).text, /^## Pages\n1: about:blank \[selected\]$/);
  assert.match((await s.call('navigate_page', {url: base + '/one'})).text, /^Successfully navigated to http.*\n## Pages\n1: Synthetic \/one \(http.*\/one\) \[selected\]$/);
  const script = path.join(dir, 'x.js');
  fs.writeFileSync(script, '// rendered\nasync () => { await 0; return {ok: true, text: "caf\u00e9", big: "x".repeat(200000), url: location.pathname}; };\n');
  const ran = await s.call('evaluate_script', {sourcePath: script, format: 'function'});
  const body = JSON.parse(/^Script ran on page and returned:\n```json\n(.*)\n```$/.exec(ran.text)[1]);
  assert.deepEqual({...body, big: body.big.length}, {ok: true, text: 'caf\u00e9', big: 200000, url: '/one'});
  fs.writeFileSync(script, '() => { throw new Error("synthetic failure"); }');
  const threw = await s.call('evaluate_script', {sourcePath: script});
  assert.ok(threw.error); assert.match(threw.text, /synthetic failure/);
  const shot = path.join(dir, 'shot.png');
  assert.match((await s.call('take_screenshot', {filePath: shot})).text, /Saved screenshot to /);
  assert.equal(fs.readFileSync(shot).toString('latin1', 1, 4), 'PNG');

  // A second tab and unsaved work, prepared over a separate connection.
  const other = await chrome.cdpConnect('127.0.0.1', b.port, b.wsPath, () => {}, () => {});
  const first = (await other.send('Target.getTargets')).targetInfos.find((x) => x.type === 'page').targetId;
  const session = (await other.send('Target.attachToTarget', {targetId: first, flatten: true})).sessionId;
  await other.send('Runtime.evaluate', {expression: 'addEventListener("beforeunload", (e) => { e.preventDefault(); e.returnValue = "x"; })', userGesture: true}, session);
  const kept = await s.call('navigate_page', {url: base + '/two'});
  assert.ok(kept.error, kept.text); assert.match(kept.text, /unsaved work/);
  assert.match((await s.call('list_pages')).text, /\/one\) \[selected\]$/);
  const second = (await other.send('Target.createTarget', {url: base + '/three'})).targetId;
  assert.match((await s.call('select_page', {pageId: 2})).text, /\n2: .*\[selected\]$/);
  await other.send('Target.closeTarget', {targetId: second});
  const closed = await s.call('evaluate_script', {sourcePath: script});
  assert.ok(closed.error); assert.match(closed.text, /selected page has been closed/);
  other.close();
  assert.equal(await s.stop(), 0);
});
test('lt-chrome server: drives Chromium through a Unix socket bridge', {skip: skip || process.platform === 'win32'}, async (t) => {
  const b = await chromium(t), dir = temp(t), file = path.join(dir, 'd.sock');
  const proxy = net.createServer((conn) => { const up = net.connect(b.port, '127.0.0.1'); conn.on('error', () => up.destroy()); up.on('error', () => conn.destroy()); conn.pipe(up).pipe(conn); });
  await new Promise((r) => proxy.listen(file, r));
  t.after(() => proxy.close());
  const holder = net.createServer();
  await new Promise((r) => holder.listen(0, '127.0.0.1', r));
  const port = holder.address().port;
  await new Promise((r) => holder.close(r));
  const s = start(dir, {devtools_url: 'http://127.0.0.1:' + port, devtools_socket: file});
  assert.match((await s.call('list_pages')).text, /1: about:blank \[selected\]/);
  assert.equal(await s.stop(), 0);
});
