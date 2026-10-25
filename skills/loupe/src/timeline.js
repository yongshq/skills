// The rail: timeline entries written in the markdown, merged with the change
// entries loupe records on each render, in chronological order.

const ENTRY = /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2}))?\s*(?:[|:]|-(?=\s))?\s*([\s\S]*)$/;

function pad(n) {
  return String(n).padStart(2, '0');
}

// Sortable local time key, `YYYY-MM-DDTHH:MM`.
export function localKey(date) {
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}

export function displayTime(key) {
  return key.replace('T', ' ');
}

export function parseTimelineItem(text) {
  const m = ENTRY.exec(text.trim());
  if (!m) return { date: null, time: null, text: text.trim() };
  const time = m[2] ? `${pad(m[2])}:${m[3]}` : null;
  return { date: m[1], time, text: m[4].trim() };
}

// Accepts newest-first or oldest-first lists and always returns oldest first.
// Undated lines stay next to the dated line they followed.
export function orderTimeline(items) {
  let parsed = items.map((raw, index) => ({ ...parseTimelineItem(raw), index }));
  const dated = parsed.filter((item) => item.date);
  if (dated.length >= 2 && sortKey(dated[0]) > sortKey(dated[dated.length - 1])) {
    parsed = parsed.reverse();
  }
  let last = '';
  const keyed = parsed.map((item, order) => {
    if (item.date) last = sortKey(item);
    return { ...item, key: item.date ? sortKey(item) : last, order };
  });
  return keyed.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : a.order - b.order));
}

function sortKey(item) {
  return `${item.date}T${item.time ?? '00:00'}`;
}

// An entry points at a section when it links to `#id` or names its heading.
export function findTarget(text, sections) {
  const link = /\]\(#([^)\s]+)\)/.exec(text);
  if (link && sections.some((s) => s.id === link[1])) return link[1];
  // Status tokens and link targets are markup, not words in the entry.
  const words = text.replace(/\[status:[^\]]*\]/gi, ' ').replace(/\]\([^)]*\)/g, ']').toLowerCase();
  let best = null;
  for (const section of sections) {
    const name = section.heading.toLowerCase();
    const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    if (name.length < 3 || !new RegExp(`(^|\\W)${escaped}(\\W|$)`).test(words)) continue;
    if (!best || name.length > best.heading.length) best = section;
  }
  return best ? best.id : null;
}

// Rail entries: `log` ones come from the markdown, `change` ones from history.
export function buildRail({ items, history, sections, inline }) {
  const fromMd = orderTimeline(items).map((item) => ({
    kind: 'log',
    key: item.key,
    when: item.date ? displayTime(item.time ? item.key : item.date) : '',
    html: inline(item.text),
    target: findTarget(item.text, sections),
  }));
  const live = new Set(sections.map((s) => s.id));
  const fromHistory = history.map((entry) => {
    const key = localKey(new Date(entry.at));
    return {
      kind: 'change',
      key,
      when: displayTime(key),
      parts: changeParts(entry, live),
      target: [...entry.added, ...entry.changed].map((s) => s.id).find((id) => live.has(id)) ?? null,
    };
  });
  return [...fromMd, ...fromHistory].sort((a, b) =>
    a.key < b.key ? -1 : a.key > b.key ? 1 : a.kind === b.kind ? 0 : a.kind === 'log' ? -1 : 1,
  );
}

function changeParts(entry, live) {
  if (entry.first) return [{ label: 'First render', sections: [] }];
  const parts = [];
  const ref = (s) => ({ title: s.title, id: live.has(s.id) ? s.id : null });
  if (entry.changed.length) parts.push({ label: 'Updated', sections: entry.changed.map(ref) });
  if (entry.added.length) parts.push({ label: 'Added', sections: entry.added.map(ref) });
  if (entry.removed.length) {
    parts.push({ label: 'Removed', sections: entry.removed.map((title) => ({ title, id: null })) });
  }
  return parts;
}
