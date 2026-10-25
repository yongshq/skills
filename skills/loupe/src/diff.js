// Section-level change tracking between this render and the last snapshot.

export const HISTORY_CAP = 50;

function bodySections(doc) {
  return doc.intro ? [doc.intro, ...doc.sections] : doc.sections;
}

const ref = (s) => ({ key: s.id, id: s.id, title: s.heading });

// A section matches an old one with the same heading, content and id first,
// so identical duplicates (two placeholder `Notes`) stay paired in place. Then
// the same heading and content at another id, so a duplicate heading inserted
// above an untouched section reads as added, not as the old one updated. What
// is left matches by unique id (`notes`, `notes-2`), which comes from the
// heading text, so a rename reads as removed plus added and duplicate
// headings stay apart.
export function diffSections(prev, next) {
  if (!prev) return { first: true, changed: [], added: [], removed: [] };
  const before = bodySections(prev);
  const after = bodySections(next);
  const match = new Map();
  const taken = new Set();
  const pair = (same) => {
    for (const section of after) {
      if (match.has(section)) continue;
      const old = before.find((s) => !taken.has(s) && same(s, section));
      if (!old) continue;
      match.set(section, old);
      taken.add(old);
    }
  };
  pair((a, b) => a.heading === b.heading && a.hash === b.hash && a.id === b.id);
  pair((a, b) => a.heading === b.heading && a.hash === b.hash);
  pair((a, b) => a.id === b.id);
  const changed = [];
  const added = [];
  for (const section of after) {
    const old = match.get(section);
    if (!old) added.push(ref(section));
    else if (old.hash !== section.hash) changed.push(ref(section));
  }
  const removed = before.filter((s) => !taken.has(s)).map((s) => s.heading);
  return { first: false, changed, added, removed };
}

export function hasChanges(diff) {
  return diff.first || diff.changed.length > 0 || diff.added.length > 0 || diff.removed.length > 0;
}

// Only renders that changed something are recorded, so re-running loupe on
// an unchanged file doesn't push real entries out of the capped log.
export function appendHistory(history, diff, at, cap = HISTORY_CAP) {
  if (!hasChanges(diff)) return history;
  return [...history, { at, ...diff }].slice(-cap);
}

// Badges follow the most recent render that changed anything.
export function badgesFrom(history) {
  const badges = new Map();
  const latest = history.at(-1);
  if (!latest || latest.first) return badges;
  for (const s of latest.changed) badges.set(s.key, { kind: 'updated', at: latest.at });
  for (const s of latest.added) badges.set(s.key, { kind: 'new', at: latest.at });
  return badges;
}
