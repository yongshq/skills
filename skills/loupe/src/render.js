// One render: markdown file in, page directory out, with change tracking
// against the snapshot the previous render left behind.
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path';
import { appendHistory, badgesFrom, diffSections } from './diff.js';
import { imageSize } from './imagesize.js';
import { createMarkdown, mediaKind, parseDocument } from './markdown.js';
import { buildPage } from './page.js';
import { canonicalPath, pageDir, slugFor } from './paths.js';
import { buildRail } from './timeline.js';

function readJson(file, fallback) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch {
    return fallback;
  }
}

function decodePath(path) {
  try {
    return decodeURI(path);
  } catch {
    return path;
  }
}

// Same size and modification time as the source: already copied.
function upToDate(source, copy) {
  try {
    const dest = statSync(copy);
    return dest.size === source.size && Math.abs(dest.mtimeMs - source.mtimeMs) < 1;
  } catch {
    return false;
  }
}

// Local images and videos are copied next to the page so it works over http
// and file://. Any other local file is never copied, wherever it lives. A copy
// is redone only when its source changed, so a long screen recording is not
// copied again on every render; `used` collects the names this render needs.
export function assetResolver(sourceDir, assetsDir, used = new Set()) {
  const copied = new Map();
  return (href) => {
    if (!href) return null;
    if (/^(?:[a-z][a-z0-9+.-]*:|#|\/\/)/i.test(href)) return href;
    const clean = decodePath(href.replace(/[?#].*$/, ''));
    const kind = mediaKind(clean);
    if (!kind) return { note: 'Not an image or video, so not copied' };
    const file = isAbsolute(clean) ? clean : resolve(sourceDir, clean);
    if (copied.has(file)) return copied.get(file);
    let stat = null;
    try {
      stat = statSync(file);
    } catch {
      stat = null;
    }
    if (!stat?.isFile()) return null;
    const hash = createHash('sha256').update(file).digest('hex').slice(0, 8);
    const name = `${hash}-${basename(file).replace(/[^\w.-]+/g, '_')}`;
    const copy = join(assetsDir, name);
    if (!upToDate(stat, copy)) {
      mkdirSync(assetsDir, { recursive: true });
      copyFileSync(file, copy);
      utimesSync(copy, stat.atime, stat.mtime);
    }
    used.add(name);
    const asset = { src: `assets/${encodeURIComponent(name)}`, ...(kind === 'image' ? imageSize(file) : null) };
    copied.set(file, asset);
    return asset;
  };
}

// Copies the markdown no longer points at go, so assets/ does not grow.
function pruneAssets(assetsDir, used) {
  let names = [];
  try {
    names = readdirSync(assetsDir);
  } catch {
    return;
  }
  for (const name of names) if (!used.has(name)) rmSync(join(assetsDir, name), { recursive: true, force: true });
}

function tildePath(file) {
  const home = homedir();
  return file.startsWith(`${home}/`) ? `~${file.slice(home.length)}` : file;
}

export function renderFile(mdPath, { home, now = new Date() }) {
  const source = canonicalPath(mdPath);
  if (!existsSync(source)) throw new Error(`no such file: ${mdPath}`);
  const slug = slugFor(source);
  const dir = pageDir(home, slug);
  const assetsDir = join(dir, 'assets');
  const snapshotFile = join(dir, 'source.md');
  const historyFile = join(dir, 'history.json');
  mkdirSync(dir, { recursive: true });

  const text = readFileSync(source, 'utf8');
  const fallbackTitle = basename(source, extname(source));
  const usedAssets = new Set();
  const md = createMarkdown({ resolveAsset: assetResolver(dirname(source), assetsDir, usedAssets) });
  const doc = parseDocument(text, md, { fallbackTitle });

  const previous = existsSync(snapshotFile)
    ? parseDocument(readFileSync(snapshotFile, 'utf8'), createMarkdown({ resolveAsset: () => null }), { fallbackTitle })
    : null;
  const diff = diffSections(previous, doc);
  const history = appendHistory(readJson(historyFile, []), diff, now.toISOString());

  const rail = buildRail({ items: doc.timelineItems, history, sections: doc.sections, inline: md.inline });
  const html = buildPage({
    doc,
    slug,
    rail,
    badges: badgesFrom(history),
    sourceLabel: tildePath(source),
    renderedAt: now,
  });

  pruneAssets(assetsDir, usedAssets);

  const indexFile = join(dir, 'index.html');
  writeFileSync(indexFile, html);
  writeFileSync(snapshotFile, text);
  writeFileSync(historyFile, `${JSON.stringify(history, null, 2)}\n`);
  writeFileSync(
    join(dir, 'meta.json'),
    `${JSON.stringify({ slug, source, title: doc.title, renderedAt: now.toISOString() }, null, 2)}\n`,
  );
  return { slug, dir, indexFile, source, title: doc.title, diff };
}
