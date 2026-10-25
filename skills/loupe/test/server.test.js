import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { createServer, get } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { deliver, ensureServer, runningServer } from '../src/cli.js';
import { serverFile } from '../src/paths.js';
import { renderFile } from '../src/render.js';
import { byteRange, createLoupeServer, UNSATISFIABLE } from '../src/server.js';

const dir = mkdtempSync(join(tmpdir(), 'loupe-server-'));
const home = join(dir, 'home');
let instance;
let port;

before(async () => {
  instance = createLoupeServer({ home });
  port = await instance.listen(0);
  mkdirSync(home, { recursive: true });
  writeFileSync(serverFile(home), JSON.stringify({ pid: process.pid, port, home }));
});

after(() => instance.close());

function page(name, body = '# Shed\n\n## Walls\n\nFraming.\n') {
  const md = join(dir, `${name}.md`);
  writeFileSync(md, body);
  return { md, result: renderFile(md, { home }) };
}

// A fake tab: an open event stream that collects whatever the server sends.
function connect(slug) {
  return new Promise((resolve, reject) => {
    const req = get(`http://127.0.0.1:${port}/__loupe/events/${slug}`, (res) => {
      const tab = { data: '', close: () => req.destroy() };
      res.setEncoding('utf8');
      res.on('data', (chunk) => {
        tab.data += chunk;
      });
      res.once('data', () => resolve(tab));
    });
    req.on('error', (error) => (error.code === 'ECONNRESET' ? undefined : reject(error)));
  });
}

function spyOpener() {
  const calls = [];
  const opener = async (url) => {
    calls.push(url);
    return 'test browser';
  };
  return { calls, opener };
}

const quiet = () => {};

test('serves the rendered page and redirects the bare slug', async () => {
  const { result } = page('serve');
  const res = await fetch(`http://127.0.0.1:${port}/${result.slug}/`);
  assert.equal(res.status, 200);
  assert.match(await res.text(), /<title>Shed<\/title>/);
  const bare = await fetch(`http://127.0.0.1:${port}/${result.slug}`, { redirect: 'manual' });
  assert.equal(bare.status, 301);
  const escape = await fetch(`http://127.0.0.1:${port}/${result.slug}/..%2F..%2Fserver.json`);
  assert.equal(escape.status, 404);
});

test('writes need the loupe header', async () => {
  const res = await fetch(`http://127.0.0.1:${port}/__loupe/notify/anything`, { method: 'POST' });
  assert.equal(res.status, 404);
});

test('no open tab: render opens the page once', async () => {
  const { result } = page('fresh');
  const { calls, opener } = spyOpener();
  const outcome = await deliver(result, { home, opener, log: quiet });
  assert.equal(outcome.mode, 'opened');
  assert.deepEqual(calls, [`http://127.0.0.1:${port}/${result.slug}/`]);
});

test('second render with a connected tab sends reload and does not open anything', async () => {
  const { md, result } = page('live');
  const tab = await connect(result.slug);
  assert.equal(instance.count(result.slug), 1);

  writeFileSync(md, '# Shed\n\n## Walls\n\nFraming done.\n');
  const second = renderFile(md, { home });
  const { calls, opener } = spyOpener();
  const outcome = await deliver(second, { home, opener, log: quiet });

  assert.equal(outcome.mode, 'refreshed');
  assert.equal(outcome.clients, 1);
  assert.deepEqual(calls, []);
  await new Promise((done) => setTimeout(done, 50));
  assert.match(tab.data, /event: reload\n/);
  assert.match(readFileSync(second.indexFile, 'utf8'), /badge-updated/);
  tab.close();
});

test('a tab mid-reload is waited for instead of opening a second one', async () => {
  const { result } = page('reloading');
  const first = await connect(result.slug);
  first.close();
  await new Promise((done) => setTimeout(done, 50));
  assert.equal(instance.count(result.slug), 0);

  const { calls, opener } = spyOpener();
  const pending = deliver(result, { home, opener, log: quiet });
  setTimeout(() => connect(result.slug).then((tab) => setTimeout(tab.close, 100)), 200);
  const outcome = await pending;
  assert.equal(outcome.mode, 'refreshed');
  assert.deepEqual(calls, []);
});

test('--no-open with no tab opens nothing', async () => {
  const { result } = page('quiet');
  const { calls, opener } = spyOpener();
  const outcome = await deliver(result, { home, opener, noOpen: true, log: quiet });
  assert.equal(outcome.mode, 'skipped');
  assert.deepEqual(calls, []);
});

test('server unavailable: falls back to file:// once, with a warning', async () => {
  const { result } = page('offline');
  const { calls, opener } = spyOpener();
  const lines = [];
  const options = { home, opener, log: (line) => lines.push(line), ensure: async () => null };
  const first = await deliver(result, options);
  const second = await deliver(result, options);
  assert.equal(first.mode, 'file');
  assert.equal(calls.length, 1);
  assert.match(calls[0], /^file:\/\/.*\/index\.html$/);
  assert.equal(second.opened, false);
  assert.ok(lines.some((line) => line.startsWith('warning:')));
});

test('a stale server.json is detected and removed', async () => {
  const staleHome = join(dir, 'stale-home');
  mkdirSync(staleHome, { recursive: true });
  writeFileSync(serverFile(staleHome), JSON.stringify({ pid: 999999, port: 1, home: staleHome }));
  assert.equal(await runningServer(staleHome), null);
  assert.equal(existsSync(serverFile(staleHome)), false);
  assert.equal((await runningServer(home)).port, port);
});

test('a port held by something that is not loupe falls back at once, with the reason', async () => {
  const squatter = createServer((req, res) => res.end('not loupe'));
  await new Promise((done) => squatter.listen(0, '127.0.0.1', done));
  const busy = squatter.address().port;
  const lines = [];
  const started = Date.now();
  const server = await ensureServer({ home: join(dir, 'squatted-home'), env: { LOUPE_PORT: String(busy) }, log: (line) => lines.push(line) });
  const took = Date.now() - started;
  await new Promise((done) => squatter.close(done));
  assert.equal(server, null);
  assert.ok(took < 1500, `took ${took}ms`);
  assert.ok(lines.some((line) => line.includes(`port ${busy} is in use by another program`)), lines.join('\n'));
});

test('--open reopens the file:// fallback and opens a tab beside a live one', async () => {
  const { result } = page('forced-offline');
  const { calls, opener } = spyOpener();
  const offline = { home, opener, log: quiet, ensure: async () => null };
  await deliver(result, offline);
  const again = await deliver(result, { ...offline, forceOpen: true });
  assert.equal(again.opened, true);
  assert.equal(calls.length, 2);

  const live = page('forced-live').result;
  const tab = await connect(live.slug);
  const spy = spyOpener();
  const outcome = await deliver(live, { home, opener: spy.opener, log: quiet, forceOpen: true });
  assert.equal(outcome.mode, 'opened');
  assert.deepEqual(spy.calls, [`http://127.0.0.1:${port}/${live.slug}/`]);
  await new Promise((done) => setTimeout(done, 50));
  assert.match(tab.data, /event: reload\n/);
  tab.close();
});

function assetPage(name) {
  const video = Buffer.from(Array.from({ length: 1000 }, (_, i) => i % 256));
  writeFileSync(join(dir, `${name}.mp4`), video);
  writeFileSync(join(dir, `${name}.svg`), '<svg xmlns="http://www.w3.org/2000/svg"><script>document.title="pwn"</script></svg>');
  writeFileSync(join(dir, `${name}.png`), Buffer.from('89504e470d0a1a0a', 'hex'));
  const { result } = page(name, `# Shed\n\n## Demo\n\n![Demo](${name}.mp4) ![Plan](${name}.svg) ![Shot](${name}.png)\n`);
  const html = readFileSync(result.indexFile, 'utf8');
  const src = (ext) => new RegExp(`src="(assets/[^"]+\\.${ext})"`).exec(html)[1];
  return { video, slug: result.slug, url: (ext) => `http://127.0.0.1:${port}/${result.slug}/${src(ext)}` };
}

const SANDBOXED = "script-src 'none'; sandbox";
const NO_SCRIPT = "script-src 'none'";

test('only SVG gets the sandbox, video and raster images just block script, pages get neither', async () => {
  const { url } = assetPage('locked');
  const svg = await fetch(url('svg'));
  assert.equal(svg.status, 200);
  assert.equal(svg.headers.get('content-type'), 'image/svg+xml');
  assert.equal(svg.headers.get('content-security-policy'), SANDBOXED);
  assert.equal(svg.headers.get('x-content-type-options'), 'nosniff');
  assert.match(await svg.text(), /<svg/);
  for (const [ext, type] of [['mp4', 'video/mp4'], ['png', 'image/png']]) {
    const res = await fetch(url(ext));
    assert.equal(res.headers.get('content-type'), type);
    assert.equal(res.headers.get('content-security-policy'), NO_SCRIPT, ext);
    assert.equal(res.headers.get('x-content-type-options'), 'nosniff', ext);
    await res.arrayBuffer();
  }
  for (const page of ['', 'index.html']) {
    const index = await fetch(url('mp4').replace(/assets\/.*$/, page));
    assert.equal(index.status, 200);
    assert.equal(index.headers.get('content-security-policy'), null, page);
    assert.equal(index.headers.get('x-content-type-options'), null, page);
    await index.text();
  }
});

test('every file but the page itself gets the asset headers, whatever the path case', async () => {
  const { slug, url } = assetPage('cased');
  const svg = url('svg');
  const name = svg.split('/assets/')[1];
  const paths = [`ASSETS/${name}`, `Assets/${name}`, `assets/../ASSETS/${name}`, `assets%2f..%2fASSETS/${name}`, `assets/${name.toUpperCase()}`];
  let served = 0;
  for (const path of paths) {
    const res = await fetch(`http://127.0.0.1:${port}/${slug}/${path}`);
    await res.arrayBuffer();
    // A case-sensitive disk has no such file; a case-insensitive one serves
    // it, and then it must be locked down like the lowercase path.
    if (res.status === 404) continue;
    served += 1;
    assert.equal(res.status, 200, path);
    assert.equal(res.headers.get('content-security-policy'), SANDBOXED, path);
    assert.equal(res.headers.get('x-content-type-options'), 'nosniff', path);
  }
  for (const file of ['source.md', 'history.json', 'meta.json']) {
    const res = await fetch(`http://127.0.0.1:${port}/${slug}/${file}`);
    assert.equal(res.status, 200, file);
    assert.equal(res.headers.get('content-security-policy'), SANDBOXED, file);
    assert.equal(res.headers.get('x-content-type-options'), 'nosniff', file);
    await res.arrayBuffer();
  }
  if (process.platform === 'darwin' || process.platform === 'win32') assert.ok(served > 0);
});

test('files honour a byte range, so a video can seek', async () => {
  const { video, url } = assetPage('seek');
  const whole = await fetch(url('mp4'));
  assert.equal(whole.status, 200);
  assert.equal(whole.headers.get('accept-ranges'), 'bytes');
  assert.equal(whole.headers.get('content-length'), '1000');
  assert.deepEqual(Buffer.from(await whole.arrayBuffer()), video);

  const cases = [
    ['bytes=0-99', 0, 99],
    ['bytes=900-', 900, 999],
    ['bytes=-10', 990, 999],
    ['bytes=990-5000', 990, 999],
  ];
  for (const [range, start, end] of cases) {
    const res = await fetch(url('mp4'), { headers: { range } });
    assert.equal(res.status, 206, range);
    assert.equal(res.headers.get('content-range'), `bytes ${start}-${end}/1000`, range);
    assert.equal(res.headers.get('content-length'), String(end - start + 1), range);
    assert.equal(res.headers.get('content-type'), 'video/mp4');
    assert.deepEqual(Buffer.from(await res.arrayBuffer()), video.subarray(start, end + 1), range);
  }

  for (const range of ['bytes=1000-', 'bytes=5000-6000', 'bytes=-0']) {
    const res = await fetch(url('mp4'), { headers: { range } });
    assert.equal(res.status, 416, range);
    assert.equal(res.headers.get('content-range'), 'bytes */1000', range);
    assert.equal(res.headers.get('content-length'), '0', range);
    assert.equal((await res.arrayBuffer()).byteLength, 0, range);
  }

  for (const range of ['bytes=50-10', 'bytes=x-y', 'bytes=abc', 'bytes= 0-5', 'bytes=-', 'bytes=']) {
    const res = await fetch(url('mp4'), { headers: { range } });
    assert.equal(res.status, 200, range);
    assert.equal(res.headers.get('content-range'), null, range);
    assert.equal(res.headers.get('content-length'), '1000', range);
    assert.deepEqual(Buffer.from(await res.arrayBuffer()), video, range);
  }
});

test('byteRange ignores what it cannot use', () => {
  assert.equal(byteRange(undefined, 10), null);
  assert.equal(byteRange('bytes=0-1,4-5', 10), null);
  assert.equal(byteRange('items=0-1', 10), null);
  assert.equal(byteRange('bytes=5-3', 10), null);
  assert.equal(byteRange('bytes=abc', 10), null);
  assert.equal(byteRange('bytes=0-', 0), UNSATISFIABLE);
  assert.equal(byteRange('bytes=10-', 10), UNSATISFIABLE);
  assert.deepEqual(byteRange('bytes=-20', 10), { start: 0, end: 9 });
});
