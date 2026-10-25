import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buildRail, findTarget, orderTimeline, parseTimelineItem } from '../src/timeline.js';

process.env.TZ = 'UTC';

test('parses date, optional time, and text', () => {
  assert.deepEqual(parseTimelineItem('2026-10-25 14:10 | Framed walls'), { date: '2026-10-25', time: '14:10', text: 'Framed walls' });
  assert.deepEqual(parseTimelineItem('2026-10-25 | Framed walls'), { date: '2026-10-25', time: null, text: 'Framed walls' });
  assert.deepEqual(parseTimelineItem('2026-10-25T9:05 | Early'), { date: '2026-10-25', time: '09:05', text: 'Early' });
  assert.deepEqual(parseTimelineItem('No date here'), { date: null, time: null, text: 'No date here' });
});

const texts = (items) => orderTimeline(items).map((i) => i.text);

test('newest-first lists are rendered oldest first', () => {
  assert.deepEqual(texts(['2026-10-25 14:10 | c', '2026-10-25 09:00 | b', '2026-10-24 | a']), ['a', 'b', 'c']);
});

test('oldest-first lists keep their order', () => {
  assert.deepEqual(texts(['2026-10-24 | a', '2026-10-25 09:00 | b', '2026-10-25 14:10 | c']), ['a', 'b', 'c']);
});

test('same-day entries keep source order once the direction is known', () => {
  assert.deepEqual(texts(['2026-10-26 | d', '2026-10-25 | c2', '2026-10-25 | c1', '2026-10-24 | a']), ['a', 'c1', 'c2', 'd']);
});

test('undated entries stay beside the dated one they followed', () => {
  assert.deepEqual(texts(['2026-10-24 | a', 'note on a', '2026-10-25 | b']), ['a', 'note on a', 'b']);
});

test('entries map to sections by anchor link or heading name', () => {
  const sections = [{ id: 'walls', heading: 'Walls' }, { id: 'roof-framing', heading: 'Roof framing' }];
  assert.equal(findTarget('see [here](#roof-framing)', sections), 'roof-framing');
  assert.equal(findTarget('Finished the walls today', sections), 'walls');
  assert.equal(findTarget('Started roof framing', sections), 'roof-framing');
  assert.equal(findTarget('Bought paint', sections), null);
  assert.equal(findTarget('Stonewalls are a different word', sections), null);
  const withStatus = [{ id: 'status', heading: 'Status' }, { id: 'tasks', heading: 'Tasks' }];
  assert.equal(findTarget('Framed, see Tasks [status: done]', withStatus), 'tasks');
});

test('rail merges log and change entries chronologically', () => {
  const sections = [{ id: 'walls', heading: 'Walls' }];
  const history = [
    { at: '2026-10-25T10:00:00.000Z', first: true, changed: [], added: [], removed: [] },
    { at: '2026-10-25T15:00:00.000Z', first: false, changed: [{ key: 'walls', id: 'walls', title: 'Walls' }], added: [], removed: ['Old'] },
  ];
  const rail = buildRail({
    items: ['2026-10-25 14:10 | Walls up', '2026-10-24 | Footing'],
    history,
    sections,
    inline: (t) => t,
  });
  assert.deepEqual(rail.map((e) => [e.kind, e.when]), [
    ['log', '2026-10-24'],
    ['change', '2026-10-25 10:00'],
    ['log', '2026-10-25 14:10'],
    ['change', '2026-10-25 15:00'],
  ]);
  assert.equal(rail[2].target, 'walls');
  assert.deepEqual(rail[1].parts, [{ label: 'First render', sections: [] }]);
  assert.deepEqual(rail[3].parts, [
    { label: 'Updated', sections: [{ title: 'Walls', id: 'walls' }] },
    { label: 'Removed', sections: [{ title: 'Old', id: null }] },
  ]);
  assert.equal(rail[3].target, 'walls');
});
