// Section-level change tracking between this render and the last snapshot.

export const HISTORY_CAP = 50;

function bodySections(doc) {
  return doc.intro ? [doc.intro, ...doc.sections] : doc.sections;
}

const ref = (s) => ({ key: s.id, id: s.id, title: s.heading });

// Sections match by their unique id (`notes`, `notes-2`), which comes from the
// heading text, so a rename reads as removed plus added and duplicate
// headings stay apart.
export function diffSections(prev, next) {
  if (!prev) return { first: true, changed: [], added: [], removed: [] };
  const before = new Map(bodySections(prev).map((s) => [s.id, s]));
  const after = new Map(bodySections(next).map((s) => [s.id, s]));
  const changed = [];
  const added = [];
  for (const section of after.values()) {
    const old = before.get(section.id);
    if (!old) added.push(ref(section));
    else if (old.hash !== section.hash) changed.push(ref(section));
  }
  const removed = [...before.values()].filter((s) => !after.has(s.id)).map((s) => s.heading);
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
