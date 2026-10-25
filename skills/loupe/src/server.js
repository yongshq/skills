// The local page server: serves ~/.loupe/pages on 127.0.0.1 and keeps one
// event stream per open tab, so a re-render can refresh the tab in place.
import { createReadStream, readdirSync, readFileSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join, normalize, sep } from 'node:path';
import { escapeHtml } from './markdown.js';
import { pagesDir } from './paths.js';

const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.md': 'text/plain; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.avif': 'image/avif',
  '.svg': 'image/svg+xml',
  '.mp4': 'video/mp4',
  '.webm': 'video/webm',
  '.mov': 'video/quicktime',
};
const SLUG = /^[a-z0-9][a-z0-9-]*$/;
const HEARTBEAT_MS = 20000;
// A tab that is mid-reload has no open stream for a moment. A notify landing
// in that gap waits briefly for it to reconnect instead of opening a new tab.
const RECONNECT_GRACE_MS = 4000;
const RECONNECT_WAIT_MS = 2500;
// Every file but the page itself comes from wherever the markdown pointed (or
// is a snapshot of it), so one opened as a document (an SVG in a new tab) must
// not run script on this origin, where it could read every other page. Videos
// and raster images run no script anyway and skip the sandbox, which would
// stop a video opened on its own from loading.
const NO_SCRIPT = { 'content-security-policy': "script-src 'none'", 'x-content-type-options': 'nosniff' };
const SANDBOXED = { 'content-security-policy': "script-src 'none'; sandbox", 'x-content-type-options': 'nosniff' };

export function fileHeaders(type) {
  const inert = type.startsWith('video/') || (type.startsWith('image/') && type !== TYPES['.svg']);
  return inert ? NO_SCRIPT : SANDBOXED;
}

export const UNSATISFIABLE = Symbol('unsatisfiable');

// `bytes=a-b`, `bytes=a-`, or `bytes=-n` as inclusive offsets, null when
// there is no usable Range (serve it whole), or UNSATISFIABLE for a valid
// range this file cannot meet. A malformed range and multiple ranges are
// ignored and served whole, as RFC 9110 allows.
export function byteRange(header, size) {
  if (!header) return null;
  const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim());
  if (!match) return null;
  const [, first, last] = match;
  let start;
  let end;
  if (first === '') {
    if (last === '') return null;
    if (Number(last) === 0) return UNSATISFIABLE;
    start = Math.max(0, size - Number(last));
    end = size - 1;
  } else {
    if (last !== '' && Number(last) < Number(first)) return null;
    start = Number(first);
    end = last === '' ? size - 1 : Math.min(Number(last), size - 1);
  }
  if (start >= size || start > end) return UNSATISFIABLE;
  return { start, end };
}

export function listPages(home) {
  let names = [];
  try {
    names = readdirSync(pagesDir(home));
  } catch {
    return [];
  }
  return names
    .map((slug) => {
      try {
        return JSON.parse(readFileSync(join(pagesDir(home), slug, 'meta.json'), 'utf8'));
      } catch {
        return null;
      }
    })
    .filter(Boolean)
    .sort((a, b) => (a.renderedAt < b.renderedAt ? 1 : -1));
}

function sendJson(res, status, body) {
  res.writeHead(status, { 'content-type': TYPES['.json'], 'cache-control': 'no-store' });
  res.end(JSON.stringify(body));
}

function indexPage(home) {
  const css = readFileSync(new URL('./loupe.css', import.meta.url), 'utf8');
  const rows = listPages(home)
    .map(
      (p) =>
        `<li><a href="/${escapeHtml(p.slug)}/">${escapeHtml(p.title)}</a><br><code>${escapeHtml(p.source)}</code></li>`,
    )
    .join('\n');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Loupe pages</title><style>${css}</style></head>
<body><div class="shell"><header class="page-head"><h1>Loupe pages</h1></header><section class="card"><div class="prose">${rows ? `<ul>${rows}</ul>` : '<p>No pages rendered yet.</p>'}</div></section></div></body></html>`;
}

export function createLoupeServer({ home, onStop = () => {} }) {
  const streams = new Map();
  const lastLeft = new Map();
  const waiters = new Map();
  let port = 0;

  const count = (slug) => streams.get(slug)?.size ?? 0;

  const allowedHost = (host = '') => {
    const name = host.replace(/:\d+$/, '');
    return name === '127.0.0.1' || name === 'localhost';
  };

  function openStream(slug, req, res) {
    res.writeHead(200, {
      'content-type': 'text/event-stream; charset=utf-8',
      'cache-control': 'no-store',
      connection: 'keep-alive',
    });
    res.write('retry: 1000\n\n');
    if (!streams.has(slug)) streams.set(slug, new Set());
    streams.get(slug).add(res);
    for (const wake of waiters.get(slug) ?? []) wake();
    waiters.delete(slug);
    req.on('close', () => {
      streams.get(slug)?.delete(res);
      lastLeft.set(slug, Date.now());
    });
  }

  async function settled(slug) {
    if (count(slug) > 0) return count(slug);
    const left = lastLeft.get(slug);
    if (!left || Date.now() - left > RECONNECT_GRACE_MS) return 0;
    await new Promise((done) => {
      const timer = setTimeout(done, RECONNECT_WAIT_MS);
      const wake = () => {
        clearTimeout(timer);
        done();
      };
      waiters.set(slug, [...(waiters.get(slug) ?? []), wake]);
    });
    return count(slug);
  }

  async function notify(slug) {
    const clients = await settled(slug);
    for (const res of streams.get(slug) ?? []) res.write('event: reload\ndata: {}\n\n');
    return clients;
  }

  // Files stream, so a long video costs no memory, and honour a single byte
  // range, so a video player can seek.
  function serveFile(req, res, slug, rest) {
    const base = join(pagesDir(home), slug);
    const file = normalize(join(base, rest || 'index.html'));
    if (file !== base && !file.startsWith(base + sep)) return sendJson(res, 404, { error: 'not found' });
    let size;
    try {
      const stat = statSync(file);
      if (!stat.isFile()) throw new Error('not a file');
      size = stat.size;
    } catch {
      return sendJson(res, 404, { error: 'not found' });
    }
    const type = TYPES[extname(file).toLowerCase()] ?? 'application/octet-stream';
    // Decided by the exact path, not by a folder name, so `ASSETS/` on a
    // case-insensitive disk still gets the asset headers.
    const headers = {
      'content-type': type,
      'cache-control': 'no-store',
      'accept-ranges': 'bytes',
      ...(file === join(base, 'index.html') ? null : fileHeaders(type)),
    };
    const range = byteRange(req.headers.range, size);
    if (range === UNSATISFIABLE) {
      res.writeHead(416, { ...headers, 'content-range': `bytes */${size}`, 'content-length': 0 });
      return res.end();
    }
    const { start, end } = range ?? { start: 0, end: size - 1 };
    if (range) headers['content-range'] = `bytes ${start}-${end}/${size}`;
    res.writeHead(range ? 206 : 200, { ...headers, 'content-length': end - start + 1 });
    if (req.method === 'HEAD' || size === 0) return res.end();
    const stream = createReadStream(file, { start, end });
    stream.on('error', () => res.destroy());
    res.on('close', () => stream.destroy());
    stream.pipe(res);
  }

  const server = createServer(async (req, res) => {
    if (!allowedHost(req.headers.host)) return sendJson(res, 403, { error: 'forbidden host' });
    const url = new URL(req.url, 'http://127.0.0.1');
    let parts;
    try {
      parts = url.pathname.split('/').filter(Boolean).map(decodeURIComponent);
    } catch {
      return sendJson(res, 400, { error: 'bad path' });
    }

    if (parts[0] === '__loupe') {
      const [, action, slug] = parts;
      if (req.method === 'GET' && action === 'status') {
        const clients = Object.fromEntries([...streams].map(([s, set]) => [s, set.size]).filter(([, n]) => n > 0));
        return sendJson(res, 200, { app: 'loupe', pid: process.pid, port, home, clients });
      }
      if (req.method === 'GET' && action === 'events' && SLUG.test(slug ?? '')) return openStream(slug, req, res);
      // Writes need a custom header, which a cross-site page cannot send
      // without a preflight this server never answers.
      if (req.method === 'POST' && req.headers['x-loupe'] === '1') {
        if (action === 'notify' && SLUG.test(slug ?? '')) return sendJson(res, 200, { clients: await notify(slug) });
        if (action === 'stop') {
          sendJson(res, 200, { ok: true });
          return setImmediate(onStop);
        }
      }
      return sendJson(res, 404, { error: 'not found' });
    }

    if (req.method !== 'GET' && req.method !== 'HEAD') return sendJson(res, 405, { error: 'method not allowed' });
    if (parts.length === 0) {
      res.writeHead(200, { 'content-type': TYPES['.html'], 'cache-control': 'no-store' });
      return res.end(indexPage(home));
    }
    if (!SLUG.test(parts[0])) return sendJson(res, 404, { error: 'not found' });
    if (parts.length === 1 && !url.pathname.endsWith('/')) {
      res.writeHead(301, { location: `/${parts[0]}/` });
      return res.end();
    }
    return serveFile(req, res, parts[0], parts.slice(1).join('/'));
  });

  const heartbeat = setInterval(() => {
    for (const set of streams.values()) for (const res of set) res.write(': ping\n\n');
  }, HEARTBEAT_MS);
  heartbeat.unref();

  return {
    server,
    count,
    listen(wanted) {
      return new Promise((done, fail) => {
        server.once('error', fail);
        server.listen(wanted, '127.0.0.1', () => {
          server.off('error', fail);
          port = server.address().port;
          done(port);
        });
      });
    },
    close() {
      clearInterval(heartbeat);
      for (const set of streams.values()) for (const res of set) res.end();
      streams.clear();
      return new Promise((done) => {
        server.close(() => done());
        server.closeAllConnections?.();
      });
    },
  };
}
