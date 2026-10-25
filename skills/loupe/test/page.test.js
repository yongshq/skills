import assert from 'node:assert/strict';
import { mkdtempSync, readdirSync, readFileSync, statSync, utimesSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join } from 'node:path';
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

test('missing media is labelled by kind', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## Demo\n\n![Demo](clip.MP4) ![Shot](shot.png)\n');
  const page = readFileSync(renderFile(md, { home: join(dir, 'home') }).indexFile, 'utf8');
  assert.match(page, /Video not found: clip.MP4/);
  assert.match(page, /Image not found: shot.png/);
  assert.doesNotMatch(page, /Image not found: clip/);
});

test('assets are copied again only when the source changed, and unused ones go', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const home = join(dir, 'home');
  writeFileSync(join(dir, 'clip.mp4'), 'first take');
  writeFileSync(join(dir, 'roof.png'), 'roof');
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## Demo\n\n![Demo](clip.mp4) ![Roof](roof.png)\n');
  const first = renderFile(md, { home });
  const assets = join(first.dir, 'assets');
  const clip = join(assets, readdirSync(assets).find((name) => name.endsWith('clip.mp4')));
  const source = statSync(join(dir, 'clip.mp4'));
  assert.ok(Math.abs(statSync(clip).mtimeMs - source.mtimeMs) < 1);

  // A same-size marker with the source's mtime survives a re-render: no copy.
  writeFileSync(clip, 'marker!!!!');
  utimesSync(clip, source.atime, source.mtime);
  renderFile(md, { home });
  assert.equal(readFileSync(clip, 'utf8'), 'marker!!!!');

  // A changed source is copied again.
  writeFileSync(join(dir, 'clip.mp4'), 'second, longer take');
  renderFile(md, { home });
  assert.equal(readFileSync(clip, 'utf8'), 'second, longer take');

  // An asset the markdown stopped using is removed.
  writeFileSync(md, '# T\n\n## Demo\n\n![Demo](clip.mp4)\n');
  renderFile(md, { home });
  assert.deepEqual(readdirSync(assets), [basename(clip)]);
});

test('the template sources contain no em or en dashes', () => {
  for (const file of ['loupe.css', 'scroll.js', 'client.js', 'server.js', 'diff.js', 'page.js', 'markdown.js', 'timeline.js', 'cli.js', 'render.js', 'imagesize.js']) {
    assert.doesNotMatch(readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8'), DASHES, file);
  }
});

// A PNG signature and IHDR chunk: all the size reader looks at.
function pngHeader(width, height) {
  const b = Buffer.alloc(33);
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(b, 0);
  b.writeUInt32BE(13, 8);
  b.write('IHDR', 12, 'latin1');
  b.writeUInt32BE(width, 16);
  b.writeUInt32BE(height, 20);
  return b;
}

test('a lone % in an image path does not break the render', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  writeFileSync(join(dir, '100%.png'), pngHeader(3, 2));
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## Shots\n\n![full](100%.png) ![gone](50%off.png)\n\n```compare\n100%.png | Before\n100%.png | After\n```\n');
  const result = renderFile(md, { home: join(dir, 'home') });
  const page = readFileSync(result.indexFile, 'utf8');
  assert.equal(page.match(/<img src="assets\/[^"]+-100_\.png" alt="full" width="3" height="2" loading="lazy">/g).length, 1);
  assert.match(page, /Image not found: 50%off.png/);
});

test('only image and video files are copied, wherever they live', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const elsewhere = mkdtempSync(join(tmpdir(), 'loupe-elsewhere-'));
  writeFileSync(join(elsewhere, 'far.png'), pngHeader(10, 20));
  writeFileSync(join(elsewhere, 'clip.mp4'), 'not really a video');
  writeFileSync(join(elsewhere, 'secret.txt'), 'do not copy');
  writeFileSync(join(dir, 'id_rsa'), 'do not copy');
  const md = join(dir, 'page.md');
  writeFileSync(md, `# T\n\n## Media\n\n![far](${elsewhere}/far.png) ![clip](${elsewhere}/clip.mp4)\n\n![s](${elsewhere}/secret.txt) ![k](id_rsa)\n\n\`\`\`compare\n../../../..${elsewhere}/secret.txt | Before\nid_rsa | After\n\`\`\`\n`);
  const result = renderFile(md, { home: join(dir, 'home') });
  const page = readFileSync(result.indexFile, 'utf8');
  const copied = readdirSync(join(result.dir, 'assets')).sort();
  assert.equal(copied.length, 2);
  assert.ok(copied.some((name) => name.endsWith('-far.png')));
  assert.ok(copied.some((name) => name.endsWith('-clip.mp4')));
  assert.match(page, /<img src="assets\/[^"]+-far\.png" alt="far" width="10" height="20"/);
  assert.match(page, /<video src="assets\/[^"]+-clip\.mp4" aria-label="clip" controls/);
  assert.equal(page.match(/Not an image or video, so not copied: /g).length, 4);
  assert.doesNotMatch(page, /do not copy/);
});

test('a heading holding a link gets a separate # link, never nested anchors', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## See [docs](https://example.com)\n\nx\n\n## Plain\n\ny\n');
  const page = readFileSync(renderFile(md, { home: join(dir, 'home') }).indexFile, 'utf8');
  assert.match(page, /<h2 class="has-link">See <a target="_blank" rel="noopener noreferrer" href="https:\/\/example.com">docs<\/a><\/h2><a class="self-link" href="#see-docs" aria-label="Link to See docs">#<\/a>/);
  assert.match(page, /<h2><a href="#plain">Plain<\/a><\/h2>/);
  for (const h2 of page.match(/<h2[^>]*>.*?<\/h2>/g)) assert.ok((h2.match(/<a /g) ?? []).length <= 1, h2);
});

test('a timeline entry that links its section gets no second jump link', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-page-'));
  const md = join(dir, 'page.md');
  writeFileSync(md, '# T\n\n## Materials\n\nx\n\n## Timeline\n\n- 2026-10-25 | see [Materials](#materials)\n- 2026-10-24 | Ordered materials\n');
  const page = readFileSync(renderFile(md, { home: join(dir, 'home') }).indexFile, 'utf8');
  assert.match(page, /<div class="entry-text">see <a href="#materials">Materials<\/a><\/div>/);
  assert.match(page, /Ordered materials <a class="entry-jump" href="#materials">Materials<\/a>/);
  assert.equal(page.match(/class="entry-jump"/g).length, 1);
});
