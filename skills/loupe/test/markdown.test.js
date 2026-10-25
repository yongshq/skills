import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createMarkdown, parseDocument, splitFrontmatter } from '../src/markdown.js';

const render = (body, options) => parseDocument(`# Doc\n\n## Section\n\n${body}\n`, createMarkdown(options));
const html = (body, options) => render(body, options).sections[0].html;

test('title and subtitle come from the H1 and the first paragraph', () => {
  const doc = parseDocument('# Garden shed\n\nA weekend rebuild.\n\nMore intro.\n\n## Plan\n\nText.\n');
  assert.equal(doc.title, 'Garden shed');
  assert.equal(doc.subtitleHtml, 'A weekend rebuild.');
  assert.match(doc.intro.html, /More intro/);
  assert.doesNotMatch(doc.intro.html, /weekend rebuild/);
});

test('frontmatter overrides title and subtitle and sets the date', () => {
  const doc = parseDocument('---\ntitle: "Shed log"\nsubtitle: Notes\ndate: 2026-10-25\n---\n# Ignored\n\nFirst para.\n');
  assert.equal(doc.title, 'Shed log');
  assert.equal(doc.subtitleHtml, 'Notes');
  assert.equal(doc.date, '2026-10-25');
  assert.match(doc.intro.html, /First para/);
});

test('frontmatter parser ignores junk lines', () => {
  const { meta, body } = splitFrontmatter('---\ntitle: A\nnot a pair\n---\nbody');
  assert.deepEqual(meta, { title: 'A' });
  assert.equal(body, 'body');
});

test('missing H1 falls back to the given title', () => {
  const doc = parseDocument('Just text.\n', createMarkdown(), { fallbackTitle: 'notes' });
  assert.equal(doc.title, 'notes');
});

test('one section card per H2 with unique ids', () => {
  const doc = parseDocument('# T\n\n## Plan\n\na\n\n## Plan\n\nb\n\n## Next steps!\n\nc\n');
  assert.deepEqual(doc.sections.map((s) => s.id), ['plan', 'plan-2', 'next-steps']);
  assert.deepEqual(doc.sections.map((s) => s.heading), ['Plan', 'Plan', 'Next steps!']);
});

test('H2 inside a code fence does not start a section', () => {
  const doc = parseDocument('# T\n\n## A\n\n```md\n## Not a section\n```\n');
  assert.equal(doc.sections.length, 1);
  assert.match(doc.sections[0].html, /## Not a section/);
});

test('stats block renders stat tiles', () => {
  const out = html('```stats\n12 | boards cut | of 20\n3 days | elapsed\n```');
  assert.match(out, /<div class="stats">/);
  assert.equal(out.match(/class="stat"/g).length, 2);
  assert.match(out, /<div class="stat-value">12<\/div><div class="stat-label">boards cut<\/div><div class="stat-note">of 20<\/div>/);
});

test('callouts: note, warn, done, with optional title', () => {
  const out = html('> [!NOTE] Heads up\n> Rain **Sunday**.\n\n> [!WARN]\n> Check level.\n\n> [!DONE]\n> Roof on.');
  assert.match(out, /<aside class="callout callout-note"><p class="callout-title">Heads up<\/p><p>Rain <strong>Sunday<\/strong>.<\/p>/);
  assert.match(out, /callout-warn"><p class="callout-title">Warning<\/p>/);
  assert.match(out, /callout-done"><p class="callout-title">Done<\/p>/);
});

test('a plain blockquote stays a blockquote', () => {
  assert.match(html('> just a quote'), /<blockquote>\n<p>just a quote<\/p>/);
});

test('tables are wrapped for horizontal scroll', () => {
  const out = html('| a | b |\n|---|---|\n| 1 | 2 |');
  assert.match(out, /^<div class="table-wrap"><table>/);
  assert.match(out, /<td>2<\/td>/);
});

test('task lists render as a checklist with done and pending items', () => {
  const out = html('- [x] Footing\n- [ ] Walls\n- [ ] Roof');
  assert.match(out, /<p class="checklist-count">1 of 3 done<\/p>/);
  assert.match(out, /<li class="task task-done"><span class="check" role="img" aria-label="done"><\/span>Footing/);
  assert.equal(out.match(/task-pending/g).length, 2);
  assert.doesNotMatch(out, /<input/);
});

test('plain lists are untouched', () => {
  assert.match(html('- one\n- two'), /<ul>\n<li>one<\/li>/);
});

test('status pills render inline, unknown statuses stay text', () => {
  const out = html('Walls [status: active], roof [status: TODO], paint [status: maybe].');
  assert.match(out, /<span class="pill pill-active">active<\/span>/);
  assert.match(out, /<span class="pill pill-todo">todo<\/span>/);
  assert.match(out, /\[status: maybe\]/);
  const doc = parseDocument('# T\n\n## Walls [status: done]\n\nx\n');
  assert.equal(doc.sections[0].heading, 'Walls');
  assert.match(doc.sections[0].headingHtml, /pill-done/);
});

test('code blocks are escaped and labelled', () => {
  const out = html('```js\nconst a = "<b>";\n```');
  assert.match(out, /<span class="code-lang">js<\/span><pre><code>const a = &quot;&lt;b&gt;&quot;;<\/code><\/pre>/);
});

test('images go through the asset resolver; missing ones show a placeholder', () => {
  const resolveAsset = (href) => (href === 'ok.png' ? 'assets/1-ok.png' : null);
  const out = html('![Front](ok.png) ![Gone](nope.png)', { resolveAsset });
  assert.match(out, /<img src="assets\/1-ok.png" alt="Front" loading="lazy">/);
  assert.match(out, /<span class="image-missing">Image not found: nope.png<\/span>/);
});

test('compare block renders two captioned panes', () => {
  const out = html('```compare\nold.png | Old roof\nnew.png\n```');
  assert.match(out, /<div class="compare">/);
  assert.match(out, /<img src="old.png" alt="Old roof"[^>]*><figcaption>Old roof<\/figcaption>/);
  assert.match(out, /<img src="new.png" alt="After"[^>]*><figcaption>After<\/figcaption>/);
});

test('external links open in a new tab, anchors do not', () => {
  const out = html('[site](https://example.com) and [here](#section)');
  assert.match(out, /<a target="_blank" rel="noopener noreferrer" href="https:\/\/example.com">site<\/a>/);
  assert.match(out, /<a href="#section">here<\/a>/);
});

test('unknown markdown renders as prose and raw HTML is escaped', () => {
  const out = html('<div onclick="x">raw</div>\n\nText with <b>tag</b>.\n\n---\n\n1. a\n   - nested\n\n#### Deep\n\n~~old~~');
  assert.match(out, /<p class="raw">&lt;div onclick=&quot;x&quot;&gt;raw&lt;\/div&gt;<\/p>/);
  assert.match(out, /&lt;b&gt;tag&lt;\/b&gt;/);
  assert.match(out, /<hr>/);
  assert.match(out, /<h4>Deep<\/h4>/);
  assert.match(out, /<del>old<\/del>/);
  assert.doesNotMatch(out, /<div onclick/);
});

test('garbage input never throws', () => {
  for (const junk of ['', '\n\n', '```', '> [!NOTE]', '```stats\n```', '| a |\n', '- [ ]', '---\n---', '#']) {
    assert.doesNotThrow(() => parseDocument(junk));
  }
});

test('the timeline section is pulled out of the body', () => {
  const doc = parseDocument('# T\n\n## Work\n\nx\n\n## Timeline\n\n- 2026-10-25 | Did a thing\n- 2026-10-24 | Started\n');
  assert.deepEqual(doc.sections.map((s) => s.id), ['work']);
  assert.deepEqual(doc.timelineItems, ['2026-10-25 | Did a thing', '2026-10-24 | Started']);
  const log = parseDocument('# T\n\n## Log\n\n- 2026-10-24 | Started\n');
  assert.equal(log.sections.length, 0);
  assert.equal(log.timelineItems.length, 1);
});
