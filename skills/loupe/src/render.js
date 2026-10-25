// One render: markdown file in, page directory out, with change tracking
// against the snapshot the previous render left behind.
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path';
import { appendHistory, badgesFrom, diffSections } from './diff.js';
import { createMarkdown, parseDocument } from './markdown.js';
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

// Local images are copied next to the page so it works over http and file://.
function assetResolver(sourceDir, assetsDir) {
  const copied = new Map();
  return (href) => {
    if (!href) return null;
    if (/^(?:[a-z][a-z0-9+.-]*:|#|\/\/)/i.test(href)) return href;
    const clean = decodeURI(href.replace(/[?#].*$/, ''));
    const file = isAbsolute(clean) ? clean : resolve(sourceDir, clean);
    if (copied.has(file)) return copied.get(file);
    let ok = false;
    try {
      ok = statSync(file).isFile();
    } catch {
      ok = false;
    }
    if (!ok) return null;
    const hash = createHash('sha256').update(file).digest('hex').slice(0, 8);
    const name = `${hash}-${basename(file).replace(/[^\w.-]+/g, '_')}`;
    mkdirSync(assetsDir, { recursive: true });
    copyFileSync(file, join(assetsDir, name));
    const url = `assets/${encodeURIComponent(name)}`;
    copied.set(file, url);
    return url;
  };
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
  rmSync(assetsDir, { recursive: true, force: true });

  const text = readFileSync(source, 'utf8');
  const fallbackTitle = basename(source, extname(source));
  const md = createMarkdown({ resolveAsset: assetResolver(dirname(source), assetsDir) });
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
