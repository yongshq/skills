// Where loupe keeps its pages and server state, and how a markdown path maps
// to a stable page slug.
import { createHash } from 'node:crypto';
import { realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, extname, join, resolve } from 'node:path';

export const DEFAULT_PORT = 47800;

// LOUPE_HOME exists so tests and trial runs never touch the real ~/.loupe.
export function loupeHome(env = process.env) {
  return env.LOUPE_HOME ? resolve(env.LOUPE_HOME) : join(homedir(), '.loupe');
}

export function pagesDir(home) {
  return join(home, 'pages');
}

export function pageDir(home, slug) {
  return join(pagesDir(home), slug);
}

export function serverFile(home) {
  return join(home, 'server.json');
}

export function configuredPort(env = process.env) {
  const n = Number.parseInt(env.LOUPE_PORT ?? '', 10);
  return Number.isInteger(n) && n > 0 && n < 65536 ? n : DEFAULT_PORT;
}

export function canonicalPath(file) {
  const abs = resolve(file);
  try {
    return realpathSync(abs);
  } catch {
    return abs;
  }
}

// Readable name plus a short hash of the absolute path: the same file always
// lands on the same page, and two notes.md files in different folders don't
// collide.
export function slugFor(file) {
  const abs = canonicalPath(file);
  const name = kebab(basename(abs, extname(abs))) || 'page';
  const hash = createHash('sha256').update(abs).digest('hex').slice(0, 8);
  return `${name}-${hash}`;
}

export function kebab(text) {
  return String(text)
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48)
    .replace(/-+$/, '');
}
