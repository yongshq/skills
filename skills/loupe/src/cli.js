// loupe render | serve | list | stop
import { spawn } from 'node:child_process';
import { readFileSync, rmSync, writeFileSync, mkdirSync } from 'node:fs';
import { connect } from 'node:net';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolveBrowser, systemOpener } from './open.js';
import { configuredPort, loupeHome, pageDir, serverFile } from './paths.js';
import { renderFile } from './render.js';
import { createLoupeServer, listPages } from './server.js';
import { displayTime, localKey } from './timeline.js';

const BIN = fileURLToPath(new URL('../bin/loupe', import.meta.url));
const START_TIMEOUT_MS = 4000;

const USAGE = `usage:
  loupe render <file.md> [--no-open | --open]
                                       render, then refresh the open tab or open one;
                                       --no-open never opens a tab, --open always does
  loupe serve [--port <n>]             run the page server in the foreground
  loupe list                           rendered pages, their open tabs, and the browser
  loupe stop                           stop the page server

env: LOUPE_PORT (default 47800), LOUPE_BROWSER, LOUPE_HOME (default ~/.loupe)
config: LOUPE_HOME/config.json, {"browser": "<app or command>"}`;

function readJson(file) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch {
    return null;
  }
}

async function call(port, path, { method = 'GET', timeout = 1500 } = {}) {
  const res = await fetch(`http://127.0.0.1:${port}${path}`, {
    method,
    headers: method === 'POST' ? { 'x-loupe': '1' } : {},
    signal: AbortSignal.timeout(timeout),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function probe(port) {
  try {
    const status = await call(port, '/__loupe/status');
    return status.app === 'loupe' ? status : null;
  } catch {
    return null;
  }
}

// The live server for this home, or null. A server.json whose server no
// longer answers is stale and removed.
export async function runningServer(home) {
  const info = readJson(serverFile(home));
  if (!info) return null;
  const status = await probe(info.port);
  if (status && status.pid === info.pid && status.home === home) return status;
  rmSync(serverFile(home), { force: true });
  return null;
}

// Whether anything at all accepts a connection on the port.
function portAnswers(port, timeout = 500) {
  return new Promise((done) => {
    const socket = connect({ host: '127.0.0.1', port });
    const finish = (answered) => {
      socket.destroy();
      done(answered);
    };
    socket.setTimeout(timeout, () => finish(false));
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
  });
}

export async function ensureServer({ home, env = process.env, log = console.log }) {
  const running = await runningServer(home);
  if (running) return running;
  const port = configuredPort(env);
  const squatter = await probe(port);
  if (squatter) {
    if (squatter.home === home) return squatter;
    log(`loupe: port ${port} is used by a loupe server for ${squatter.home}; set LOUPE_PORT to a free port`);
    return null;
  }
  // Something that is not loupe holds the port: a server started now could
  // never bind it, so fall back at once instead of waiting it out.
  if (await portAnswers(port)) {
    log(`loupe: port ${port} is in use by another program, not a loupe server; set LOUPE_PORT to a free port`);
    return null;
  }
  const child = spawn(process.execPath, [BIN, 'serve', '--port', String(port)], {
    detached: true,
    stdio: 'ignore',
    env: { ...env, LOUPE_HOME: home },
  });
  child.unref();
  const deadline = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    await new Promise((done) => setTimeout(done, 100));
    const status = await runningServer(home);
    if (status) return status;
  }
  return null;
}

// After a render: refresh the tab that already shows the page, or open one.
// `forceOpen` opens a tab even when one is showing the page or the file://
// fallback was opened before.
export async function deliver(
  result,
  { home, env = process.env, opener, noOpen = false, forceOpen = false, log = console.log, ensure = ensureServer },
) {
  const server = await ensure({ home, env, log });
  if (!server) {
    const metaFile = join(result.dir, 'meta.json');
    const meta = readJson(metaFile) ?? {};
    const fileUrl = pathToFileURL(result.indexFile).href;
    log(`warning: the loupe server could not start, so this page will not refresh itself`);
    if (!forceOpen && (noOpen || meta.fileOpened)) {
      log(`page: ${fileUrl}`);
      return { mode: 'file', url: fileUrl, opened: false };
    }
    await opener(fileUrl);
    writeFileSync(metaFile, `${JSON.stringify({ ...meta, fileOpened: true }, null, 2)}\n`);
    log(`opened ${fileUrl}`);
    return { mode: 'file', url: fileUrl, opened: true };
  }
  const url = `http://127.0.0.1:${server.port}/${result.slug}/`;
  let clients = 0;
  try {
    clients = (await call(server.port, `/__loupe/notify/${result.slug}`, { method: 'POST', timeout: 5000 })).clients;
  } catch {
    clients = 0;
  }
  if (clients > 0) {
    log(`refreshed ${clients} open tab${clients === 1 ? '' : 's'}: ${url}`);
    if (!forceOpen) return { mode: 'refreshed', url, clients };
  }
  if (noOpen && !forceOpen) {
    log(`no open tab (--no-open): ${url}`);
    return { mode: 'skipped', url, clients };
  }
  const where = await opener(url);
  log(`opened in ${where}: ${url}`);
  return { mode: 'opened', url, clients };
}

function describe(diff) {
  if (diff.first) return 'first render';
  const parts = [];
  if (diff.changed.length) parts.push(`updated: ${diff.changed.map((s) => s.title).join(', ')}`);
  if (diff.added.length) parts.push(`added: ${diff.added.map((s) => s.title).join(', ')}`);
  if (diff.removed.length) parts.push(`removed: ${diff.removed.join(', ')}`);
  return parts.length ? parts.join('; ') : 'no section changes';
}

async function serve(home, port) {
  if (await runningServer(home)) {
    console.log('loupe server already running');
    return 0;
  }
  let instance;
  const stop = async () => {
    const info = readJson(serverFile(home));
    if (info?.pid === process.pid) rmSync(serverFile(home), { force: true });
    await instance.close();
    process.exit(0);
  };
  instance = createLoupeServer({ home, onStop: stop });
  let bound;
  try {
    bound = await instance.listen(port);
  } catch (error) {
    console.error(`loupe: cannot listen on 127.0.0.1:${port}: ${error.code ?? error.message}`);
    return 1;
  }
  mkdirSync(home, { recursive: true });
  writeFileSync(
    serverFile(home),
    `${JSON.stringify({ pid: process.pid, port: bound, home, startedAt: new Date().toISOString() }, null, 2)}\n`,
  );
  process.on('SIGTERM', stop);
  process.on('SIGINT', stop);
  console.log(`loupe serving ${home} on http://127.0.0.1:${bound}/`);
  return new Promise(() => {});
}

// One line naming the browser pages open in, and where that choice came from.
export function describeBrowser({ browser, source, reason }) {
  return `browser: ${browser ?? 'system default'} (${source}: ${reason})`;
}

async function list(home, env) {
  const pages = listPages(home);
  const status = await runningServer(home);
  console.log(status ? `server: http://127.0.0.1:${status.port}/ (pid ${status.pid})` : 'server: not running');
  console.log(describeBrowser(resolveBrowser({ env })));
  if (pages.length === 0) {
    console.log('no pages rendered yet');
    return 0;
  }
  for (const page of pages) {
    const tabs = status ? String(status.clients[page.slug] ?? 0) : '-';
    console.log(`${page.slug}  tabs ${tabs}  last render ${displayTime(localKey(new Date(page.renderedAt)))}\n  ${page.source}`);
  }
  return 0;
}

async function stop(home) {
  const info = readJson(serverFile(home));
  const status = await runningServer(home);
  if (!status) {
    console.log('loupe server not running');
    return 0;
  }
  try {
    await call(status.port, '/__loupe/stop', { method: 'POST' });
  } catch {
    try {
      process.kill(info.pid, 'SIGTERM');
    } catch {
      // already gone
    }
  }
  const deadline = Date.now() + 3000;
  while (Date.now() < deadline && (await probe(status.port))) {
    await new Promise((done) => setTimeout(done, 100));
  }
  rmSync(serverFile(home), { force: true });
  console.log(`stopped loupe server (pid ${status.pid})`);
  return 0;
}

export async function main(argv, { env = process.env, opener = systemOpener({ env }) } = {}) {
  const [command, ...rest] = argv;
  const home = loupeHome(env);
  const flags = new Set(rest.filter((a) => a.startsWith('--')));
  const args = rest.filter((a, i) => !a.startsWith('--') && rest[i - 1] !== '--port');

  if (command === 'render' && args.length === 1) {
    let result;
    try {
      result = renderFile(args[0], { home });
    } catch (error) {
      console.error(`loupe: ${error.message}`);
      return 1;
    }
    console.log(`rendered ${result.source}\n  ${describe(result.diff)}\n  file ${join(pageDir(home, result.slug), 'index.html')}`);
    await deliver(result, { home, env, opener, noOpen: flags.has('--no-open'), forceOpen: flags.has('--open') });
    return 0;
  }
  if (command === 'serve') {
    const i = rest.indexOf('--port');
    const port = i >= 0 ? Number.parseInt(rest[i + 1], 10) : configuredPort(env);
    return serve(home, port);
  }
  if (command === 'list') return list(home, env);
  if (command === 'stop') return stop(home);
  console.error(USAGE);
  return command === 'help' || command === '--help' ? 0 : 1;
}
