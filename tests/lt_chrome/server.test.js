// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
'use strict';
// The MCP server over stdio. The browser tests start a headless Chromium with a temporary profile.
const test = require('node:test');
const assert = require('node:assert/strict');
const cp = require('node:child_process');
const crypto = require('node:crypto');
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
    // Helper processes may write one more file after the kill; maxRetries does not list the folder again.
    for (let i = 0; ; i++) {
      try { fs.rmSync(profile, {recursive: true, force: true}); break; } catch (e) { if (i === 50) throw e; }
      await new Promise((r) => setTimeout(r, 100));
    }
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

// A browser that speaks raw WebSocket frames. answer(method, params, n) returns the result of the nth connection's call,
// {raw: [buffers]} to write its own bytes, or undefined to stay silent.
function wsFrame(opcode, payload, fin = true) {
  const body = Buffer.from(payload), n = body.length, head = Buffer.alloc(n < 126 ? 2 : n < 65536 ? 4 : 10);
  head[0] = (fin ? 0x80 : 0) | opcode; head[1] = n < 126 ? n : n < 65536 ? 126 : 127;
  if (n >= 65536) head.writeBigUInt64BE(BigInt(n), 2); else if (n >= 126) head.writeUInt16BE(n, 2);
  return Buffer.concat([head, body]);
}
async function fakeBrowser(t, answer, greeting = () => []) {
  const pongs = [], sockets = new Set();
  let connections = 0;
  const server = http.createServer((req, res) => res.end(JSON.stringify({webSocketDebuggerUrl: 'ws://127.0.0.1:1/devtools/browser/x'})));
  server.on('upgrade', (req, sock) => {
    const n = ++connections;
    sockets.add(sock); sock.on('error', () => {});
    const accept = crypto.createHash('sha1').update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
    sock.write(Buffer.concat([Buffer.from('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + '\r\n\r\n'), ...greeting(n)]));
    let buf = Buffer.alloc(0);
    sock.on('data', (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      while (buf.length >= 2) {
        let len = buf[1] & 127, at = 2;
        if (len === 126) { if (buf.length < 4) return; len = buf.readUInt16BE(2); at = 4; }
        if (buf.length < at + 4 + len) return;
        const mask = buf.subarray(at, at + 4), body = Buffer.from(buf.subarray(at + 4, at + 4 + len)).map((b, i) => b ^ mask[i & 3]), op = buf[0] & 15;
        buf = buf.subarray(at + 4 + len);
        if (op === 10) { pongs.push(body.toString()); continue; }
        const m = JSON.parse(body), r = answer(m.method, m.params, n, m);
        if (r && r.raw) sock.write(Buffer.concat(r.raw)); else if (r) sock.write(wsFrame(1, JSON.stringify({id: m.id, result: r})));
      }
    });
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => { sockets.forEach((s) => s.destroy()); server.close(); });
  const b = chrome.browserTools({browser: {devtools_url: 'http://127.0.0.1:' + server.address().port}});
  t.after(() => b.close());
  return {pongs, connections: () => connections, call: (name, args) => b.call(chrome.TOOLS.find((x) => x.name === name), args || {})};
}
const PAGE = {targetId: 'A', type: 'page', title: 'caf\u00e9', url: 'https://example.com/'};
const attached = (method) => method === 'Target.getTargets' ? {targetInfos: [PAGE]} : method === 'Target.attachToTarget' ? {sessionId: 'S'} : {};
const soon = (promise) => Promise.race([promise, new Promise((ok, bad) => setTimeout(() => bad(new Error('still waiting after 5 s')), 5000).unref())]);

test('lt-chrome server: reads fragmented, large and interleaved frames and answers a ping', async (t) => {
  const b = await fakeBrowser(t, (method, params, n, m) => {
    const text = Buffer.from(JSON.stringify({id: m.id, result: {targetInfos: [{...PAGE, pad: 'x'.repeat(70000)}]}})), cut = text.indexOf(0xc3) + 1;
    return {raw: [wsFrame(1, text.subarray(0, cut), false), wsFrame(9, 'hi'), wsFrame(0, text.subarray(cut, cut + 1), false), wsFrame(0, text.subarray(cut + 1))]};
  });
  assert.equal(await soon(b.call('list_pages')), '## Pages\n1: caf\u00e9 (https://example.com/) [selected]');
  await b.call('list_pages');
  assert.deepEqual(b.pongs, ['hi', 'hi'].slice(0, b.pongs.length)); assert.ok(b.pongs.length);
});
test('lt-chrome server: a masked frame or broken JSON ends the connection with a reason, and the next call reconnects', async (t) => {
  for (const [bad, message] of [[Buffer.from([0x81, 0x80, 0, 0, 0, 0]), /masked WebSocket frame/], [wsFrame(1, '{'), /unreadable DevTools message/], [wsFrame(8, ''), /closed the DevTools connection/]]) {
    const b = await fakeBrowser(t, (method, params, n) => n === 1 ? {raw: [bad]} : attached(method));
    await assert.rejects(soon(b.call('list_pages')), message);
    assert.match(await soon(b.call('list_pages')), /^## Pages\n1: /);
    assert.equal(b.connections(), 2);
  }
});
test('lt-chrome server: a browser that closes right after the handshake is connected again', async (t) => {
  const b = await fakeBrowser(t, attached, (n) => n === 1 ? [wsFrame(8, '')] : []);
  await assert.rejects(soon(b.call('list_pages')), /closed the DevTools connection/);
  assert.match(await soon(b.call('list_pages')), /^## Pages\n1: /);
});
test('lt-chrome server: a browser that answers and closes at once gives a clear error', async (t) => {
  const b = await fakeBrowser(t, (method, params, n, m) => ({raw: [wsFrame(1, JSON.stringify({id: m.id, result: attached(method)})), wsFrame(8, '')]}));
  const script = path.join(temp(t), 'x.js');
  fs.writeFileSync(script, '() => 1');
  await assert.rejects(soon(b.call('evaluate_script', {sourcePath: script})), /closed the DevTools connection/);
});
test('lt-chrome server: a browser or tab that closes while a page loads ends the wait', async (t) => {
  const detached = wsFrame(1, JSON.stringify({method: 'Target.detachedFromTarget', params: {sessionId: 'S', targetId: 'A'}}));
  for (const [last, message] of [[wsFrame(8, ''), /closed the DevTools connection/], [detached, /tab was closed/]]) {
    const b = await fakeBrowser(t, (method, params, n, m) => method === 'Page.navigate'
      ? {raw: [wsFrame(1, JSON.stringify({id: m.id, result: {frameId: 'A', loaderId: 'L'}})), last]} : attached(method));
    await assert.rejects(soon(b.call('navigate_page', {url: 'https://example.com/'})), message);
  }
});
test('lt-chrome server: a tab that closes during a script ends the call', async (t) => {
  const b = await fakeBrowser(t, (method) => method === 'Runtime.evaluate'
    ? {raw: [wsFrame(1, JSON.stringify({method: 'Target.detachedFromTarget', params: {sessionId: 'S', targetId: 'A'}}))]} : attached(method));
  const script = path.join(temp(t), 'x.js');
  fs.writeFileSync(script, '() => 1');
  await assert.rejects(soon(b.call('evaluate_script', {sourcePath: script})), /tab was closed/);
});
test('lt-chrome server: a navigation that gets no answer is stopped, so it cannot move the tab later', async (t) => {
  const methods = [], b = await fakeBrowser(t, (method) => { methods.push(method); return method === 'Page.navigate' ? undefined : attached(method); });
  await b.call('list_pages');
  t.mock.timers.enable({apis: ['setTimeout']});
  const call = b.call('navigate_page', {url: 'https://example.com/'});
  while (!methods.includes('Page.navigate')) await new Promise((r) => setImmediate(r));
  t.mock.timers.tick(30000);
  await assert.rejects(call, /Page.navigate gave no answer in 30 s/);
  while (!methods.includes('Page.stopLoading')) await new Promise((r) => setImmediate(r));
});
test('lt-chrome server: a port that another account answers gets no command', {skip: process.platform !== 'linux' && 'reads /proc/net/tcp'}, async (t) => {
  const methods = [], b = await fakeBrowser(t, (method) => { methods.push(method); return attached(method); });
  const uid = process.getuid();
  if (uid) t.mock.method(process, 'getuid', () => uid + 1);
  else { process.seteuid(65534); t.after(() => process.seteuid(0)); }   // the sockets accepted from here on belong to another account
  await assert.rejects(soon(b.call('list_pages')), /another account answers/);
  assert.deepEqual(methods, []);
});
test('lt-chrome server: a page that Chrome prerenders is not a tab', async (t) => {
  const b = await fakeBrowser(t, () => ({targetInfos: [{targetId: 'P', type: 'page', subtype: 'prerender', title: 'hidden', url: 'https://example.com/next'}, PAGE]}));
  assert.equal(await soon(b.call('list_pages')), '## Pages\n1: caf\u00e9 (https://example.com/) [selected]');
});
test('lt-chrome server: waits for the remote debugging prompt, then says what to do', async (t) => {
  const held = [], server = net.createServer((sock) => { sock.on('error', () => {}); held.push(sock); });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => { held.forEach((s) => s.destroy()); server.close(); });
  const profile = temp(t);
  fs.writeFileSync(path.join(profile, 'DevToolsActivePort'), server.address().port + '\n/devtools/browser/x');
  const b = chrome.browserTools({browser: {devtools_url: ''}, profile_dir: profile});
  t.mock.timers.enable({apis: ['setTimeout']});
  const call = b.call(chrome.TOOLS[0], {});
  while (!held.length) await new Promise((r) => setImmediate(r));
  t.mock.timers.tick(50000);
  await assert.rejects(call, /answer its remote debugging prompt, then retry/);
});
test('lt-chrome server: reads several requests in one chunk, a split character and U+2028 inside a string', async (t) => {
  const dir = temp(t), child = cp.spawn(process.execPath, [LAUNCHER], {cwd: dir, env: {HOME: dir, USERPROFILE: dir, APPDATA: dir, LOCALAPPDATA: dir, PATH: ''}, stdio: ['pipe', 'pipe', 'inherit']});
  let out = '';
  child.stdout.setEncoding('utf8').on('data', (d) => { out += d; });
  const done = new Promise((r) => child.on('close', r));
  const select = (id, name) => JSON.stringify({jsonrpc: '2.0', id, method: 'tools/call', params: {name: 'select_page', arguments: {[name]: 1}}}) + '\n';
  const bytes = Buffer.from('{"jsonrpc":"2.0","id":1,"method":"ping"}\n{"jsonrpc":"2.0","id":2,"method":"ping"}\r\n' + select(3, 'caf\u00e9') + select(4, 'a\u2028b'));
  const cut = bytes.indexOf(0xc3) + 1;
  child.stdin.write(bytes.subarray(0, cut));
  await new Promise((r) => setTimeout(r, 100));
  child.stdin.end(bytes.subarray(cut));
  await done;
  const replies = out.trim().split('\n').map((l) => JSON.parse(l));
  assert.deepEqual(replies.map((r) => r.id), [1, 2, 3, 4]);
  assert.equal(replies[2].result.content[0].text, 'unsupported argument: caf\u00e9');
  assert.equal(replies[3].result.content[0].text, 'unsupported argument: a\u2028b');
});
test('lt-chrome server: unusual script results reach the host as JSON or as an error', {skip}, async (t) => {
  const b = await chromium(t), dir = temp(t), script = path.join(dir, 'x.js');
  const s = start(dir, {chromium: 'other', chromium_user_data_dir: b.profile});
  const run = async (source) => { fs.writeFileSync(script, source); const r = await s.call('evaluate_script', {sourcePath: script}); return r.error ? {error: r.text} : JSON.parse(r.text.split('\n')[2]); };
  assert.equal(await run('() => undefined'), null);
  assert.equal((await run('() => ({text: "\u00e9".repeat(5000000)})')).text.length, 5000000);
  assert.match((await run('() => { const a = {}; a.a = a; return a; }')).error, /reference chain is too long/);
  assert.match((await run('() => Promise.reject(new Error("late failure"))')).error, /late failure/);
  assert.ok((await run('() => Promise.reject({code: 7})')).error);
  assert.deepEqual(await run('() => [1]'), [1]);
  assert.equal(await s.stop(), 0);
});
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

  // A second tab, prepared over a separate connection.
  const other = await chrome.cdpConnect('127.0.0.1', b.port, b.wsPath, () => {}, () => {});
  // Only evaluate_script runs on this tab, so its own gesture must be enough for Chrome to ask.
  fs.writeFileSync(script, '() => { addEventListener("beforeunload", (e) => { e.preventDefault(); e.returnValue = "x"; }); }');
  const pending = await s.call('evaluate_script', {sourcePath: script});
  assert.ok(!pending.error, pending.text);
  const kept = await s.call('navigate_page', {url: base + '/two'});
  assert.ok(kept.error, kept.text); assert.match(kept.text, /unsaved work/);
  assert.match((await s.call('list_pages')).text, /\/one\) \[selected\]$/);
  const second = (await other.send('Target.createTarget', {url: base + '/three'})).targetId;
  assert.match((await s.call('select_page', {pageId: 2})).text, /\n2: .*\[selected\]$/);
  await other.send('Target.closeTarget', {targetId: second});
  // closeTarget answers before the tab is gone.
  while ((await other.send('Target.getTargets')).targetInfos.some((x) => x.targetId === second)) await new Promise((r) => setTimeout(r, 20));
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
