import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { get } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { deliver, runningServer } from '../src/cli.js';
import { serverFile } from '../src/paths.js';
import { renderFile } from '../src/render.js';
import { createLoupeServer } from '../src/server.js';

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
