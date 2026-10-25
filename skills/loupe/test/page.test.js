import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { renderFile } from '../src/render.js';

const DASHES = /[\u2013\u2014]/;

test('page is self-contained, escaped, and free of em and en dashes', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const md = join(dir, 'page.md');
  writeFileSync(md, '# Shed <plan>\n\nIntro.\n\n## Walls\n\nText.\n\n## Timeline\n\n- 2026-10-25 | Walls framed\n');
  const { indexFile, slug } = renderFile(md, { home: join(dir, 'home') });
  const page = readFileSync(indexFile, 'utf8');
  assert.match(page, /<title>Shed &lt;plan&gt;<\/title>/);
  assert.match(page, new RegExp(`data-slug="${slug}"`));
  assert.doesNotMatch(page, /<link |<script src=|https?:\/\/(?!127\.0\.0\.1)[^"]*\.(css|js)/);
  assert.doesNotMatch(page, DASHES);
  assert.match(page, /<li class="entry entry-log" data-target="walls"><time>2026-10-25<\/time>/);
  assert.equal(page.match(/id="walls"/g).length, 1);
  assert.doesNotMatch(page, /<section class="card" id="timeline"/);
});

test('local images are copied beside the page', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  writeFileSync(join(dir, 'roof.png'), 'not really a png');
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## Roof\n\n![Roof](roof.png)\n\n```compare\nroof.png | Before\nmissing.png | After\n```\n');
  const result = renderFile(md, { home: join(dir, 'home') });
  const page = readFileSync(result.indexFile, 'utf8');
  const src = /<img src="(assets\/[^"]+)"/.exec(page)[1];
  assert.equal(readFileSync(join(result.dir, decodeURIComponent(src)), 'utf8'), 'not really a png');
  assert.match(page, /Image not found: missing.png/);
});

test('the template sources contain no em or en dashes', () => {
  for (const file of ['loupe.css', 'client.js', 'page.js', 'markdown.js', 'timeline.js', 'cli.js']) {
    assert.doesNotMatch(readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8'), DASHES, file);
  }
});
