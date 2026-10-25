import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';

// scroll.js is inlined into the page as a plain script, so run it the same way.
const source = readFileSync(new URL('../src/scroll.js', import.meta.url), 'utf8');
const { readerPosition, restoreTop } = runInNewContext(`${source}\n({ readerPosition, restoreTop })`);

test('the reader is in the last card whose top has scrolled past', () => {
  const cards = [
    { id: 'intro', top: -900 },
    { id: 'walls', top: -240 },
    { id: 'roof', top: 300 },
  ];
  assert.deepEqual({ ...readerPosition(cards) }, { id: 'walls', offset: 240 });
});

test('a card just at the top counts, above the first card there is none', () => {
  assert.equal(readerPosition([{ id: 'walls', top: 0.5 }]).id, 'walls');
  assert.deepEqual({ ...readerPosition([{ id: 'walls', top: 80 }]) }, { id: null, offset: 0 });
  assert.deepEqual({ ...readerPosition([]) }, { id: null, offset: 0 });
});

test('restore keeps the offset into the card when content above grows', () => {
  // Saved at scrollY 1000, 240px into Walls, so Walls sat at y 760.
  const pos = { ...readerPosition([{ id: 'walls', top: -240 }]), y: 1000 };
  // After the reload an image above loaded and pushed Walls down to y 1060;
  // at scrollY 0 its viewport top is 1060.
  const y = restoreTop(pos, 1060, 0);
  assert.equal(y, 1300);
  // Measured again from there, the reader is 240px into Walls.
  assert.deepEqual({ ...readerPosition([{ id: 'walls', top: 1060 - y }]) }, { id: 'walls', offset: 240 });
  // Measuring from a partly restored scroll gives the same answer.
  assert.equal(restoreTop(pos, 1060 - 500, 500), 1300);
});

test('restore falls back to the saved scrollY when the card is gone', () => {
  assert.equal(restoreTop({ id: 'paint', offset: 40, y: 820 }, null, 0), 820);
  assert.equal(restoreTop({ id: null, offset: 0 }, null, 0), 0);
});
