// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
/* fetch_media.js in a vm context with a stand-in DOM: rendered <img> nodes owned by panels
 * (found through ko.dataFor, as on the live page), a fake image host and a fake sink.
 * Checks the file names the exporter joins on, the token and type on every POST, the
 * explicit downloads, refusals, and the gap report (keys_not_fetched).
 */
'use strict';
const { describe, test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createHmac, createHash, webcrypto} = require('node:crypto');
const H = require('./vm_harness.js');
const { redactionHits } = require('../browser/redaction_triggers.js');
const { obs, coll, mdl } = H;

const PNG = Buffer.from('89504e470d0a1a0a0000000d49484452', 'hex');
const IMG_HOST = 'https://lt.example.invalid/media/';

/* page: { panels: [{ vm, imgs: [{ src, w, h }] }], current }; flow(clock, pageVm) gives another flow list */
async function runMedia({ panels = [], pathname, args = {}, reply, entry = false, imageReply, helloReply, extraImgs = [], height = 900, afterReturn = 0, flow } = {}) {
  const clock = new (require('../browser/harness.js').Clock)(0);
  const posts = [];
  const requests = [];
  const downloads = [];
  const waits = [];
  const nodes = [];
  const owners = new Map();
  for (const p of panels) {
    const panelNode = { parentElement: null };
    owners.set(panelNode, p.vm);
    for (const im of p.imgs || []) {
      nodes.push({ src: im.src, currentSrc: im.src, complete: true, naturalWidth: im.w || 400,
                   naturalHeight: im.h || 300, parentElement: panelNode });
    }
  }
  for (const im of extraImgs) {
    nodes.push({ src: im.src, currentSrc: im.src, complete: true, naturalWidth: 10, naturalHeight: 10, parentElement: null });
  }
  const pageVm = { current: obs(true), dataKey: obs(1), allPanels: obs(panels.map(p => p.vm)) };
  // flow(clock, pageVm) replaces the page list; its first call fixes the list for the run.
  const flowList = flow ? flow(clock, pageVm) : [pageVm];
  const root = { lessonFlowPages: () => flowList };
  const sandbox = {
    console, URL, Blob, btoa, AbortController, TextEncoder, crypto: webcrypto,
    performance: {now: () => clock.now()},
    document: {
      querySelector: sel => (sel === 'div.pageList' ? { __el: true } : null),
      querySelectorAll: sel => (sel === 'img' ? nodes : []),
      createElement: () => ({ click() { downloads.push(this.download); }, remove() {} }),
      body: { appendChild() {}, scrollHeight: height }
    },
    window: { scrollTo() {}, scrollY: 0 },
    ko: Object.assign({
      contextFor: () => ({ $root: root }),
      dataFor: n => owners.get(n) || null
    }, H.KO),
    location: { origin: H.ORIGIN, pathname: pathname || H.PAGE_PATH, href: H.ORIGIN + (pathname || H.PAGE_PATH) },
    fetch: async (url, o) => {
      const u = String(url);
      requests.push({url: u, headers: o?.headers || {}, body: o?.body, method: o?.method});
      if (u.includes('/hello?')) {
        if (helloReply) return helloReply(u, o);
        const n = new URL(u).searchParams.get('n');
        return H.response(200, {proof: createHmac('sha256', H.TOKEN)
          .update(`lt-suite-sink|${n}|${H.ORIGIN}`).digest('hex')});
      }
      if (u.startsWith(IMG_HOST)) {
        if (args.fetch_delay_ms) await new Promise((resolve,reject) => {
          const id=clock.after(args.fetch_delay_ms,resolve);
          o?.signal?.addEventListener('abort',()=>{clock.cancel(id);reject(new Error('aborted'));},{once:true});
        });
        if (imageReply) return imageReply(u,o);
        return { type: 'basic', ok: true, status: 200, blob: async () => new Blob([PNG], { type: 'image/png' }) };
      }
      posts.push({ url: u, headers: (o && o.headers) || {}, credentials: o && o.credentials, body: o?.body });
      return reply ? reply(u, o) : H.response(200, { ok: true });
    },
    setTimeout(fn, ms) { waits.push(ms); return clock.after(ms,fn); },
    clearTimeout(id) { clock.cancel(id); }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  const all = Object.assign({ transport: 'sink', sink: H.SINK, token: H.TOKEN }, args);
  const src = H.source('fetch_media');
  let receipt;
  const run = async () => {
  if (entry) {
    receipt = await vm.runInContext(`(async () => {\nconst __LT_ARGS__ = Object.freeze(${JSON.stringify(all)});\n${src}\n})()`, sandbox);
  } else {
    await vm.runInContext(`(async () => {\n${src}\n})()`, sandbox);
    receipt = await sandbox.fetchLtMedia(all);
  }
  };
  let done=false, error;
  const promise=run().then(()=>{done=true;},err=>{done=true;error=err;});
  for (let i=0;!done && i<100000;i++) await clock.advance(1);
  assert.equal(done,true,'media call completed');
  await promise;
  if (error) throw error;
  const elapsed=clock.now();
  if (afterReturn) await clock.advance(afterReturn);
  return { receipt: JSON.parse(JSON.stringify(receipt)), posts, downloads, requests, waits, elapsed };
}

const vmPanel = (key, content, input) => ({
  pluginKey: obs('image-annotation'), panelKey: () => key,
  panelState: obs(Object.assign({ content }, input === undefined ? {} : { input }))
});

describe('fetch-media', () => {
  const author = { vm: vmPanel('21', { predefinedImageKey: '30' }), imgs: [{ src: `${IMG_HOST}30?sig=abc` }] };
  const upload = { vm: vmPanel('22', { inputMode: 'allowImageAndAnnotation' }, { imageKey: '31' }),
                   imgs: [{ src: `${IMG_HOST}31?sig=def` }] };

  test('fetch-media: author and student images get the exporter join names', async () => {
    const r = await runMedia({ panels: [author, upload] });
    assert.equal(r.receipt.ok, true);
    assert.deepEqual(r.receipt.images.map(i => [i.file, i.role, i.paired, i.result]), [
      [`lt-${H.MODULE_ID}-30.png`, 'author-supplied', 'by-key-in-url', 'saved'],
      [`lt-${H.MODULE_ID}-u31.png`, 'student-upload', 'by-key-in-url', 'saved']]);
    assert.deepEqual(r.posts.map(p => p.url), [
      `${H.SINK}/media/lt-${H.MODULE_ID}-30.png`, `${H.SINK}/media/lt-${H.MODULE_ID}-u31.png`]);
    for (const p of r.posts) {
      assert.equal(p.headers['X-Lt-Suite-Token'], undefined);
      assert.match(p.headers['X-Lt-Suite-Auth'], /^[0-9a-f]{64}$/);
      assert.equal(p.headers['Content-Type'], 'image/png');
      assert.equal(p.credentials, 'omit');
    }
    assert.deepEqual(r.receipt.summary.keys_not_fetched, []);
    assert.deepEqual(redactionHits(r.receipt), []);
  });

  test('fetch-media: return hands the bytes to the caller and posts nothing', async () => {
    const r = await runMedia({ panels: [author, upload], args: { transport: 'return', token: '' } });
    assert.deepEqual(r.posts, []);
    assert.equal(r.requests.some(q => q.url.includes('/hello')), false);
    assert.equal(r.receipt.receipt.summary.saved, 2);
    assert.deepEqual(r.receipt.files, [
      { name: `lt-${H.MODULE_ID}-30.png`, type: 'image/png', b64: PNG.toString('base64') },
      { name: `lt-${H.MODULE_ID}-u31.png`, type: 'image/png', b64: PNG.toString('base64') }]);
  });

  test('fetch-media: return stops at 32 MB a call and lists the rest as pending', async () => {
    const big = size => ({ type: 'basic', ok: true, status: 200, blob: async () => new Blob([Buffer.alloc(size)], { type: 'image/png' }) });
    const r = await runMedia({ panels: [author, upload], args: { transport: 'return' }, imageReply: () => big(20 << 20) });
    assert.deepEqual(r.receipt.files.map(f => f.name), [`lt-${H.MODULE_ID}-30.png`]);
    assert.deepEqual(r.receipt.receipt.pending_keys, ['u31']);
    const one = await runMedia({ panels: [author], args: { transport: 'return' }, imageReply: () => big(33 << 20) });
    assert.deepEqual([one.receipt.files, one.receipt.receipt.pending_keys], [[], []]);
    assert.match(one.receipt.receipt.images[0].error, /32 MB/);
  });

  test('fetch-media: the receipt carries URL shapes, never the signed URL', async () => {
    const r = await runMedia({ panels: [author] });
    assert.equal(JSON.stringify(r.receipt).includes('sig=abc'), false);
    assert.deepEqual(r.receipt.url_shape[0].query_keys, ['sig']);
    assert.equal(r.receipt.url_shape[0].same_origin, true);
  });

  test('fetch-media: one key and one image pair by position when the src lacks the key', async () => {
    const p = { vm: vmPanel('23', { imageResourceKey: '40' }), imgs: [{ src: `${IMG_HOST}opaque-name` }] };
    const r = await runMedia({ panels: [p] });
    assert.deepEqual([r.receipt.images[0].paired, r.receipt.images[0].file],
      ['by-position', `lt-${H.MODULE_ID}-40.png`]);
  });

  test('fetch-media: a key goes to the one figure of its panel, never to an icon or to one of two figures', async () => {
    const shown = async (...imgs) => {
      const r = await runMedia({ panels: [{ vm: vmPanel('23', { imageResourceKey: '40' }), imgs }] });
      return [r.receipt.images.map(i => i.key ?? null), r.receipt.summary.keys_not_fetched];
    };
    const icon = { src: `${IMG_HOST}zoom`, w: 24, h: 24 }, figure = { src: `${IMG_HOST}figure`, w: 800, h: 600 };
    assert.deepEqual(await shown(icon, figure), [[null, '40'], []]);
    assert.deepEqual(await shown(figure, figure), [['40'], []], 'the same picture shown twice');
    assert.deepEqual(await shown({ src: `${IMG_HOST}prompt`, w: 300, h: 200 }, figure), [[null, null], ['40']]);
  });

  test('fetch-media: a key matches the src only as a whole token', async () => {
    const p = { vm: vmPanel('24', { predefinedImageKey: '12' }, { imageKey: '123' }),
                imgs: [{ src: `${IMG_HOST}123?x=1` }, { src: `${IMG_HOST}12?x=1` }] };
    const r = await runMedia({ panels: [p] });
    assert.deepEqual(r.receipt.images.map(i => [i.key, i.role]), [['123', 'student-upload'], ['12', 'author-supplied']]);
    assert.deepEqual(r.receipt.images.map(i => i.file), [`lt-${H.MODULE_ID}-u123.png`, `lt-${H.MODULE_ID}-12.png`]);
  });

  test('fetch-media: several unpaired images on one panel get distinct names', async () => {
    const p = { vm: vmPanel('28', { predefinedImageKey: '60' }, { imageKey: '61' }),
                imgs: [{ src: `${IMG_HOST}a` }, { src: `${IMG_HOST}b` }] };
    const r = await runMedia({ panels: [p] });
    assert.deepEqual(r.receipt.images.map(i => i.file), [`lt-${H.MODULE_ID}-panel-28.png`, `lt-${H.MODULE_ID}-panel-28-2.png`]);
    assert.deepEqual(r.receipt.summary.keys_not_fetched.sort(), ['60', 'u61']);
  });

  test('fetch-media: a failed upload is reported even when an author image shares its key', async () => {
    const p = { vm: vmPanel('29', { predefinedImageKey: '23' }, { imageKey: '23' }), imgs: [{ src: `${IMG_HOST}23` }] };
    const r = await runMedia({ panels: [p] });
    assert.deepEqual(r.receipt.summary.keys_not_fetched, ['u23']);
  });

  test('fetch-media: an image with no owner panel is saved under a panel name and counted', async () => {
    const r = await runMedia({ panels: [], extraImgs: [{ src: `${IMG_HOST}logo` }] });
    assert.equal(r.receipt.images[0].paired, 'unpaired-no-owner-panel');
    assert.equal(r.receipt.images[0].file, `lt-${H.MODULE_ID}-panel-null.png`);
    assert.equal(r.receipt.summary.imgs_without_a_captured_key, 1);
  });

  test('fetch-media: upload network failures stay failures with no download', async () => {
    let calls = 0;
    const r = await runMedia({ panels: [author, upload], reply: () => { calls++; throw new TypeError('Failed to fetch'); } });
    assert.equal(calls, 2, 'each authenticated upload reports its failure');
    assert.deepEqual(r.downloads, []);
    assert.deepEqual(r.receipt.images.map(i => i.result), ['failed', 'failed']);
  });

  test('fetch-media: an HTTP refusal is recorded and never retried by download', async () => {
    const r = await runMedia({ panels: [author], reply: () => H.response(415, 'refused: leading bytes do not match') });
    assert.equal(r.receipt.images[0].result, 'failed');
    assert.match(r.receipt.images[0].error, /leading bytes/);
    assert.deepEqual(r.downloads, []);
  });

  test('fetch-media: download transport never touches the sink', async () => {
    const r = await runMedia({ panels: [author], args: { transport: 'download', token: '' } });
    assert.deepEqual(r.posts, []);
    assert.deepEqual(r.downloads, [`lt-${H.MODULE_ID}-30.png`]);
  });

  test('fetch-media: an opaque cross-origin response is blocked and reported', async () => {
    const r = await runMedia({ panels: [author], imageReply: () => ({ type: 'opaque', ok: false, status: 0 }) });
    assert.match(r.receipt.images[0].error, /blocked-cross-origin/);
    assert.equal(r.receipt.summary.cross_origin_blocked, 1);
    assert.deepEqual(r.receipt.summary.keys_not_fetched, ['30']);
  });

  test('fetch-media: a non-raster type is refused rather than given a guessed extension', async () => {
    const r = await runMedia({ panels: [author], imageReply: () => ({ type: 'basic', ok: true, status: 200,
      blob: async () => new Blob(['%PDF-1.4'], { type: 'application/pdf' }) }) });
    assert.match(r.receipt.images[0].error, /unsupported content type application\/pdf/);
    assert.deepEqual(r.posts, []);
  });

  test('fetch-media: subpage children and hotspot base images are counted as page keys', async () => {
    const child = mdl({ pluginKey: 'image', panelKey: '26', panelState: { content: { imageResourceKey: '50' } } });
    const sub = { vm: { pluginKey: obs('subpage'), panelKey: () => '25', panelState: obs({ content: {
      subpages: coll(mdl({ rows: coll(mdl({ cells: coll(mdl({ panels: coll(child) })) })) })) } }) }, imgs: [] };
    const hot = { vm: vmPanel('27', { hotspots: [{ hotspotType: 'CUSTOM', imageResourceKey: '51' }] }), imgs: [] };
    const r = await runMedia({ panels: [sub, hot] });
    assert.equal(r.receipt.summary.keys_on_page, 2);
    assert.deepEqual(r.receipt.summary.keys_not_fetched.sort(), ['50', '51']);
  });

  test('fetch-media: the report page and /run/complete are refused', async () => {
    for (const pathname of ['/i/inst0001/student/courses/1/runs/101/run/complete',
                            '/i/inst0001/student/courses/1/runs/101/run/report']) {
      const r = await runMedia({ panels: [author], pathname });
      assert.equal(r.receipt.ok, false, pathname);
      assert.deepEqual(r.posts, []);
    }
  });

  test('fetch-media: /run/background is a content route', async () => {
    const r = await runMedia({ panels: [author], pathname: '/i/inst0001/student/courses/1/runs/101/run/background' });
    assert.equal(r.receipt.ok, true);
    assert.equal(r.receipt.page_index, 1);
  });

  test('fetch-media: a non-loopback sink or a missing token is refused before any fetch', async () => {
    const far = await runMedia({ panels: [author], args: { sink: 'https://collector.example.invalid' } });
    assert.equal(far.receipt.ok, false);
    const noTok = await runMedia({ panels: [author], args: { token: '' } });
    assert.equal(noTok.receipt.ok, false);
    assert.deepEqual([...far.posts, ...noTok.posts], []);
  });

  test('fetch-media: an unsafe module_id is refused', async () => {
    const r = await runMedia({ panels: [author], args: { module_id: '../x' } });
    assert.equal(r.receipt.ok, false);
  });

  test('fetch-media: the rendered entry line returns the receipt', async () => {
    const r = await runMedia({ panels: [author], entry: true });
    assert.equal(r.receipt.ok, true);
    assert.equal(r.receipt.images.length, 1);
  });

  /* Background shifts the URL: flow page 2 shows at /page/1, and its dataKey is not 1. Before
   * Lt paints, the fallbacks would pick the Background page and save the image unpaired. */
  const shifted = at => (clock, vm) => [
    { current: obs(false), dataKey: obs(814), allPanels: obs([]) },
    Object.assign(vm, { dataKey: obs(2), current: Object.assign(() => clock.now() >= at, { __obs: true }) })];

  test('fetch-media: waits for Lt to paint a page before it trusts current()', async () => {
    const r = await runMedia({ panels: [author], flow: shifted(600) });
    assert.equal(r.receipt.ok, true);
    assert.equal(r.receipt.page_index, 2);
    assert.deepEqual(r.receipt.images.map(i => [i.key, i.paired, i.result]), [['30', 'by-key-in-url', 'saved']]);
    assert.ok(r.elapsed >= 600, String(r.elapsed));
    assert.equal(r.waits[0], 250, 'the first timer is the paint poll');
  });

  test('fetch-media: a page Lt never paints is refused as lt-not-painted and nothing is fetched', async () => {
    const r = await runMedia({ panels: [author], flow: shifted(Infinity), args: { render_wait_ms: 1000 } });
    assert.equal(r.receipt.ok, false);
    assert.equal(r.receipt.fatal, 'lt-not-painted');
    assert.equal(r.receipt.url_page, 1);
    assert.deepEqual([r.posts, r.requests], [[], []]);
    assert.ok(r.elapsed >= 1000, String(r.elapsed));
  });

  test('fetch-media: pages without current flags take the dataKey fallback without a wait', async () => {
    const painted = await runMedia({ panels: [author] });
    const unflagged = await runMedia({ panels: [author], flow: (clock, vm) => {
      delete vm.current;
      return [{ dataKey: obs(814), allPanels: obs([]) }, vm];
    } });
    assert.equal(unflagged.receipt.ok, true);
    assert.equal(unflagged.receipt.page_index, 2);
    assert.equal(unflagged.receipt.images[0].paired, 'by-key-in-url');
    assert.deepEqual([painted.waits[0], unflagged.waits[0]], [20000, 20000], 'the first timer is the sink call budget, not a paint poll');
  });
});


const author = {vm: vmPanel('21', {predefinedImageKey: '30'}), imgs: [{src: `${IMG_HOST}30`}]};

for (const host of ['localhost', '[::1]']) {
  test(`media-auth: ${host} is refused before requests`, async () => {
    const r = await runMedia({panels: [author], args: {sink: `http://${host}:8731`}});
    assert.equal(r.receipt.ok, false);
    assert.deepEqual(r.requests, []);
  });
}

test('media-auth: unproven listener gets no images, content or token', async () => {
  const r = await runMedia({panels: [author], helloReply: () => H.response(200, {proof: 'impostor'})});
  assert.equal(r.receipt.fatal, 'sink-unauthenticated');
  assert.equal(r.requests.length, 1);
  assert.equal(r.requests[0].method, 'GET');
  assert.equal(JSON.stringify(r.requests).includes(H.TOKEN), false);
  assert.deepEqual(r.posts, []);
  assert.deepEqual(r.downloads, []);
});

test('media-auth: a well-formed proof for another origin or secret fails closed', async () => {
  // Each proof has the right shape, so only the HMAC check can reject it.
  for (const [secret, origin] of [[H.TOKEN, 'https://other.example.invalid'], [H.TOKEN, ''],
                                  ['another-secret', H.ORIGIN]]) {
    const r = await runMedia({panels: [author], helloReply: u => {
      const nonce = new URL(u).searchParams.get('n');
      return H.response(200, {proof: createHmac('sha256', secret)
        .update(`lt-suite-sink|${nonce}|${origin}`).digest('hex')});
    }});
    assert.equal(r.receipt.fatal, 'sink-unauthenticated');
    assert.deepEqual(r.posts, []);
    assert.deepEqual(r.downloads, []);
  }
});

test('media-auth: upload proof authenticates the exact image bytes and destination', async () => {
  const r = await runMedia({panels: [author]});
  const digest = createHash('sha256').update(PNG).digest('hex');
  const expected = createHmac('sha256', H.TOKEN)
    .update(`media/lt-${H.MODULE_ID}-30.png|${digest}`).digest('hex');
  assert.equal(r.posts[0].headers['X-Lt-Suite-Auth'], expected);
  assert.equal(JSON.stringify(r.requests).includes(H.TOKEN), false);
});

test('fetch-media: image HTTP errors never save error bodies as images', async () => {
  for (const status of [404, 500]) {
    const r = await runMedia({panels: [author], imageReply: () => ({
      type: 'basic', ok: false, status, blob: async () => new Blob([PNG], {type: 'image/png'})
    })});
    assert.equal(r.receipt.images[0].result, 'failed');
    assert.equal(r.receipt.images[0].error, `http ${status}`);
    assert.equal(r.receipt.summary.saved, 0);
    assert.deepEqual(r.posts, []);
    assert.deepEqual(r.downloads, []);
  }
});


for (const family of ['ipv4-racing-port', 'ipv6-other-family']) {
  test(`media-auth: real ${family} impostor receives no content or token`, async t => {
    const http = require('node:http');
    const {once} = require('node:events');
    const received = [];
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', data => {body += data;});
      req.on('end', () => {
        received.push({method: req.method, headers: req.headers, body});
        res.writeHead(200, {'Content-Type': 'application/json'});
        res.end('{"proof":"impostor"}');
      });
    });
    try {
      server.listen({host: family === 'ipv6-other-family' ? '::1' : '127.0.0.1', port: 0, ipv6Only: true});
      await once(server, 'listening');
    } catch (e) {
      if (family === 'ipv6-other-family' && ['EADDRNOTAVAIL', 'EAFNOSUPPORT'].includes(e.code)) {
        t.skip(`IPv6 unavailable: ${e.code}`); return;
      }
      throw e;
    }
    let ipv4;
    try {
      const port = server.address().port;
      if (family === 'ipv6-other-family') {
        ipv4 = http.createServer((req, res) => res.end('IPv4 listener'));
        ipv4.listen(port, '127.0.0.1');
        await once(ipv4, 'listening');
      }
      const sink = `http://${family === 'ipv6-other-family' ? '[::1]' : '127.0.0.1'}:${port}`;
      const proxy = (url, opts) => fetch(url, {method: opts.method, headers: opts.headers, body: opts.body});
      const r = await runMedia({panels: [author], args: {sink}, helloReply: proxy, reply: proxy});
      assert.equal(r.receipt.ok, false);
      if (family === 'ipv4-racing-port') assert.equal(r.receipt.fatal, 'sink-unauthenticated');
      assert.deepEqual(r.downloads, []);
      assert.equal(received.filter(req => req.method === 'POST').length, 0);
      assert.equal(JSON.stringify(received).includes(H.TOKEN), false);
    } finally {
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
      if (ipv4) await new Promise(resolve => ipv4.close(resolve));
    }
  });
}


test('fetch-media: download handoffs use configured gaps and pause after eight', async () => {
  const panels = Array.from({length: 12}, (_, i) => ({
    vm: vmPanel(String(i + 1), {imageResourceKey: String(i + 100)}),
    imgs: [{src: `${IMG_HOST}${i + 100}`}]
  }));
  for (const [args, gap, pause] of [[{}, 250, 2000], [{download_gap_ms: 75, download_pause_ms: 900}, 75, 900]]) {
    const r = await runMedia({panels, args: {transport: 'download', ...args}});
    assert.equal(r.downloads.length, 12);
    assert.equal(r.waits.filter(ms => ms === gap).length, 10);
    assert.equal(r.waits.filter(ms => ms === pause).length, 1);
    assert.equal(r.receipt.downloads_confirmed, false);
    assert.match(r.receipt.download_note, /cannot confirm/);
  }
});

for (const count of [12,40]) for (const delay of [0,300,1100]) {
  test(`fetch-media: ${count} keys with ${delay} ms fetches respect the call budget and resume`, async () => {
    const panels=Array.from({length:count},(_,i)=>({vm:vmPanel(String(i+1),{imageResourceKey:String(i+100)}),imgs:[{src:IMG_HOST+(i+100)}]}));
    const saved=[];
    let keys;
    for (let call=0;call<count;call++) {
      const r=await runMedia({panels,args:{transport:'download',fetch_delay_ms:delay,...(keys ? {keys} : {})}});
      assert.ok(r.elapsed<=20000,JSON.stringify({count,delay,elapsed:r.elapsed}));
      assert.equal(r.receipt.downloads_confirmed,false);
      assert.ok(r.downloads.length>0);
      saved.push(...r.downloads);
      keys=r.receipt.pending_keys;
      assert.ok(Array.isArray(keys));
      if (!keys.length) break;
    }
    assert.deepEqual(keys,[]);
    assert.equal(saved.length,count);
    assert.equal(new Set(saved).size,count);
  });
}


test('fetch-media: configured budget interrupts scrolling and returns selected pending keys',async()=>{
  const panels=[{vm:vmPanel('1',{imageResourceKey:'100'}),imgs:[{src:IMG_HOST+'100'}]}];
  const r=await runMedia({panels,height:100000,args:{transport:'download',budget_ms:500,keys:'100'}});
  assert.equal(r.elapsed,500);
  assert.deepEqual(r.receipt.pending_keys,['100']);
  assert.equal(r.receipt.budget_exhausted,true);
  assert.deepEqual(r.downloads,[]);
});

test('fetch-media: stalled image fetch returns pending keys without late download handoffs',async()=>{
  const panels=[{vm:vmPanel('1',{imageResourceKey:'100'}),imgs:[{src:IMG_HOST+'100'}]}];
  const r=await runMedia({panels,args:{transport:'download',budget_ms:5000},
    imageReply:()=>new Promise(()=>{}),afterReturn:50000});
  assert.equal(r.elapsed,5000);
  assert.deepEqual(r.receipt.pending_keys,['100']);
  assert.deepEqual(r.downloads,[]);
});

test('fetch-media: key selection separates author images and student uploads',async()=>{
  const panels=[{vm:vmPanel('1',{imageResourceKey:'100'},{imageKey:'100'}),imgs:[{src:IMG_HOST+'100'}]},
    {vm:vmPanel('2',{},{imageKey:'101'}),imgs:[{src:IMG_HOST+'101'}]}];
  const r=await runMedia({panels,args:{transport:'download',keys:'u101'}});
  assert.deepEqual(r.downloads,['lt-c1-r101-u101.png']);
  assert.equal(r.requests.filter(r=>r.url.startsWith(IMG_HOST)).length,1);
  assert.deepEqual(r.receipt.pending_keys,[]);
});

test('fetch-media: a keyed call reports only the keys it was asked for',async()=>{
  const panels=['100','101'].map(k=>({vm:vmPanel(k,{imageResourceKey:k}),imgs:[{src:IMG_HOST+k}]}));
  const r=await runMedia({panels,args:{keys:'101'}});
  assert.deepEqual(r.receipt.summary.keys_not_fetched,[]);
});

test('fetch-media: a requested key the page does not hold is named',async()=>{
  const panels=[{vm:vmPanel('1',{},{imageKey:'31'}),imgs:[{src:IMG_HOST+'31'}]}];
  const r=await runMedia({panels,args:{keys:'31'}});
  assert.deepEqual(r.receipt.summary.unknown_keys,['31'],'the upload is u31');
  assert.equal('unknown_keys' in (await runMedia({panels,args:{keys:'u31'}})).receipt.summary,false);
});

test('fetch-media: images without a key that the budget left out are counted',async()=>{
  const panels=[{vm:vmPanel('1',{}),imgs:Array.from({length:10},(_,i)=>({src:IMG_HOST+'prose'+i}))}];
  const r=await runMedia({panels,args:{budget_ms:6000,fetch_delay_ms:900}});
  const {saved,imgs_without_a_captured_key:seen,imgs_without_a_key_not_fetched:left}=r.receipt.summary;
  assert.equal(r.receipt.budget_exhausted,true);
  assert.deepEqual(r.receipt.pending_keys,[]);
  assert.ok(saved>0&&seen===saved,JSON.stringify(r.receipt.summary));
  assert.equal(left,10-saved);
  assert.equal('imgs_without_a_key_not_fetched' in (await runMedia({panels})).receipt.summary,false);
});

test('fetch-media: a saved image costs the agent under 130 bytes',async()=>{
  const panels=Array.from({length:12},(_,i)=>({vm:vmPanel(String(i+1),{imageResourceKey:String(i+100)}),imgs:[{src:IMG_HOST+(i+100)}]}));
  const r=await runMedia({panels});
  assert.ok(JSON.stringify(r.receipt.images).length/12<130,String(JSON.stringify(r.receipt.images).length/12));
});
