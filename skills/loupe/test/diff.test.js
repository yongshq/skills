import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { appendHistory, badgesFrom, diffSections, HISTORY_CAP } from '../src/diff.js';
import { parseDocument } from '../src/markdown.js';
import { renderFile } from '../src/render.js';

process.env.TZ = 'UTC';

const v1 = '# Shed\n\nIntro.\n\n## Walls\n\nFraming.\n\n## Roof\n\nNot started.\n\n## Paint\n\nLater.\n';
const v2 = '# Shed\n\nIntro.\n\n## Walls\n\nFraming done.\n\n## Roof\n\nNot started.\n\n## Doors\n\nOrdered.\n';

test('first render is marked first with no badges', () => {
  const diff = diffSections(null, parseDocument(v1));
  assert.equal(diff.first, true);
  const history = appendHistory([], diff, '2026-10-25T10:00:00.000Z');
  assert.equal(history.length, 1);
  assert.equal(badgesFrom(history).size, 0);
});

test('changed, added, and removed sections are detected', () => {
  const diff = diffSections(parseDocument(v1), parseDocument(v2));
  assert.deepEqual(diff.changed.map((s) => s.title), ['Walls']);
  assert.deepEqual(diff.added.map((s) => s.title), ['Doors']);
  assert.deepEqual(diff.removed, ['Paint']);
});

test('whitespace-only edits are not changes, and unchanged renders add no history', () => {
  const diff = diffSections(parseDocument(v1), parseDocument(v1.replace('Framing.', 'Framing.   ')));
  assert.equal(diff.changed.length, 0);
  const history = [{ at: 'x', first: true, changed: [], added: [], removed: [] }];
  assert.equal(appendHistory(history, diff, 'y'), history);
});

test('history is capped', () => {
  let history = [];
  const diff = { first: false, changed: [{ key: 'a', id: 'a', title: 'A' }], added: [], removed: [] };
  for (let i = 0; i < HISTORY_CAP + 7; i += 1) history = appendHistory(history, diff, `t${i}`);
  assert.equal(history.length, HISTORY_CAP);
  assert.equal(history[0].at, 't7');
});

test('badges follow the latest change entry', () => {
  const history = [
    { at: '2026-10-25T10:00:00.000Z', first: false, changed: [{ key: 'walls' }], added: [], removed: [] },
    { at: '2026-10-25T11:00:00.000Z', first: false, changed: [{ key: 'roof' }], added: [{ key: 'doors' }], removed: [] },
  ];
  const badges = badgesFrom(history);
  assert.deepEqual([...badges.keys()], ['roof', 'doors']);
  assert.equal(badges.get('roof').kind, 'updated');
  assert.equal(badges.get('doors').kind, 'new');
});

test('re-rendering an edited file badges the section and adds a rail entry', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-diff-'));
  const home = join(dir, 'home');
  const md = join(dir, 'shed.md');
  writeFileSync(md, v1);
  renderFile(md, { home, now: new Date('2026-10-25T10:00:00Z') });
  writeFileSync(md, v2);
  const result = renderFile(md, { home, now: new Date('2026-10-25T11:30:00Z') });

  const page = readFileSync(result.indexFile, 'utf8');
  assert.match(page, /<section class="card" id="walls"><div class="card-head"><h2><a href="#walls">Walls<\/a><\/h2><span class="badge badge-updated" title="Updated 2026-10-25 11:30">Updated<\/span>/);
  assert.match(page, /id="doors"><div class="card-head"><h2><a href="#doors">Doors<\/a><\/h2><span class="badge badge-new"/);
  assert.doesNotMatch(page, /id="roof"><div class="card-head"><h2><a href="#roof">Roof<\/a><\/h2><span class="badge/);
  assert.match(page, /<li class="entry entry-change" data-target="doors"><time>2026-10-25 11:30<\/time><div class="entry-text">Updated: <a href="#walls">Walls<\/a>\. Added: <a href="#doors">Doors<\/a>\. Removed: Paint<\/div><\/li>/);
  assert.match(page, /<time>2026-10-25 10:00<\/time><div class="entry-text">First render/);

  const history = JSON.parse(readFileSync(join(result.dir, 'history.json'), 'utf8'));
  assert.equal(history.length, 2);
  assert.equal(readFileSync(join(result.dir, 'source.md'), 'utf8'), v2);
});

test('duplicate headings are tracked apart by id', () => {
  const before = parseDocument('# T\n\n## Notes\n\none\n\n## Notes\n\ntwo\n');
  const first = diffSections(before, parseDocument('# T\n\n## Notes\n\none edited\n\n## Notes\n\ntwo\n'));
  assert.deepEqual(first.changed.map((s) => s.id), ['notes']);
  const second = diffSections(before, parseDocument('# T\n\n## Notes\n\none\n\n## Notes\n\ntwo edited\n'));
  assert.deepEqual(second.changed.map((s) => s.id), ['notes-2']);
  const badges = badgesFrom(appendHistory([{ at: 'x', first: true, changed: [], added: [], removed: [] }], second, '2026-10-25T12:00:00.000Z'));
  assert.deepEqual([...badges.keys()], ['notes-2']);
});

test('editing one of two identical duplicates reads as that one changed', () => {
  const before = parseDocument('# T\n\n## Notes\n\nTBD\n\n## Notes\n\nTBD\n');
  const first = diffSections(before, parseDocument('# T\n\n## Notes\n\nReal notes\n\n## Notes\n\nTBD\n'));
  assert.deepEqual(first.changed.map((s) => s.id), ['notes']);
  assert.deepEqual(first.added, []);
  assert.deepEqual(first.removed, []);
  const second = diffSections(before, parseDocument('# T\n\n## Notes\n\nTBD\n\n## Notes\n\nReal notes\n'));
  assert.deepEqual(second.changed.map((s) => s.id), ['notes-2']);
  assert.deepEqual(second.added, []);
  assert.deepEqual(second.removed, []);
  const same = diffSections(before, parseDocument('# T\n\n## Notes\n\nTBD\n\n## Notes\n\nTBD\n'));
  assert.deepEqual([same.changed, same.added, same.removed], [[], [], []]);
});

test('a duplicate heading inserted above an untouched one reads as added', () => {
  const before = parseDocument('# T\n\n## Intro2\n\nhello\n\n## Notes\n\nold notes\n');
  const after = parseDocument('# T\n\n## Notes\n\nbrand new notes\n\n## Intro2\n\nhello\n\n## Notes\n\nold notes\n');
  const diff = diffSections(before, after);
  assert.deepEqual(diff.changed, []);
  assert.deepEqual(diff.added.map((s) => s.id), ['notes']);
  assert.deepEqual(diff.removed, []);
  const badges = badgesFrom(appendHistory([{ at: 'x', first: true, changed: [], added: [], removed: [] }], diff, '2026-10-25T12:00:00.000Z'));
  assert.deepEqual([...badges], [['notes', { kind: 'new', at: '2026-10-25T12:00:00.000Z' }]]);
});
