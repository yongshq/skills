// The one page template. Stylesheet and script are inlined so a page works
// from the loupe server and as a plain file alike.
import { readFileSync } from 'node:fs';
import { escapeHtml } from './markdown.js';
import { displayTime, localKey } from './timeline.js';

const CSS = readFileSync(new URL('./loupe.css', import.meta.url), 'utf8');
// scroll.js and client.js share one block, so the helpers stay out of globals.
const SCROLL = readFileSync(new URL('./scroll.js', import.meta.url), 'utf8');
const CLIENT = readFileSync(new URL('./client.js', import.meta.url), 'utf8');

// Runs in <head> so the rail is in its final state before first paint.
const RAIL_BOOT =
  "try{var w=matchMedia('(min-width: 1100px)').matches,s=null;try{s=localStorage.getItem('loupe:rail')}catch(e){}" +
  "document.documentElement.dataset.rail=w?(s||'open'):'closed'}catch(e){}";

function badgeHtml(badge) {
  if (!badge) return '';
  const label = badge.kind === 'new' ? 'New' : 'Updated';
  const when = displayTime(localKey(new Date(badge.at)));
  return `<span class="badge badge-${badge.kind}" title="${label} ${escapeHtml(when)}">${label}</span>`;
}

// The heading links to its own card, unless it holds a link already: anchors
// cannot nest, so that heading gets a separate small # link instead.
function headingBlock(section) {
  if (!/<a\s/.test(section.headingHtml)) return `<h2><a href="#${section.id}">${section.headingHtml}</a></h2>`;
  const label = `Link to ${escapeHtml(section.heading)}`;
  return `<h2 class="has-link">${section.headingHtml}</h2><a class="self-link" href="#${section.id}" aria-label="${label}">#</a>`;
}

function cardHtml(section, badge) {
  const head = section.id === 'intro'
    ? (badge ? `<div class="card-head">${badgeHtml(badge)}</div>` : '')
    : `<div class="card-head">${headingBlock(section)}${badgeHtml(badge)}</div>`;
  const label = section.id === 'intro' ? ' aria-label="Introduction"' : '';
  return `<section class="card" id="${section.id}"${label}>${head}<div class="prose">${section.html}</div></section>`;
}

function sectionLinks(sections) {
  return sections
    .map((s) => (s.id ? `<a href="#${s.id}">${escapeHtml(s.title)}</a>` : escapeHtml(s.title)))
    .join(', ');
}

function entryHtml(entry, titles) {
  const target = entry.target ? ` data-target="${entry.target}"` : '';
  const time = entry.when ? `<time>${escapeHtml(entry.when)}</time>` : '';
  if (entry.kind === 'change') {
    const text = entry.parts
      .map((part) => (part.sections.length ? `${part.label}: ${sectionLinks(part.sections)}` : part.label))
      .join('. ');
    return `<li class="entry entry-change"${target}>${time}<div class="entry-text">${text}</div></li>`;
  }
  // No second link when the entry text already links its section.
  const jump = entry.target && !entry.html.includes(`href="#${entry.target}"`)
    ? ` <a class="entry-jump" href="#${entry.target}">${escapeHtml(titles.get(entry.target))}</a>`
    : '';
  return `<li class="entry entry-log"${target}>${time}<div class="entry-text">${entry.html}${jump}</div></li>`;
}

export function buildPage({ doc, slug, rail, badges, sourceLabel, renderedAt }) {
  const body = doc.intro ? [doc.intro, ...doc.sections] : doc.sections;
  const titles = new Map(doc.sections.map((s) => [s.id, s.heading]));
  const cards = body.map((s) => cardHtml(s, badges.get(s.key))).join('\n');
  const entries = rail.map((entry) => entryHtml(entry, titles)).join('\n');
  const railContent = rail.length
    ? `<ol class="rail-list">\n${entries}\n</ol>`
    : '<p class="rail-empty">No entries yet. Add a <code>## Timeline</code> section with lines like <code>- 2026-10-25 14:10 | What happened</code>.</p>';
  const rendered = displayTime(localKey(renderedAt));
  const meta = [
    doc.date ? `<li>${escapeHtml(doc.date)}</li>` : '',
    `<li>Rendered ${escapeHtml(rendered)}</li>`,
    '<li class="live" title="This tab refreshes when the markdown is rendered again">Live</li>',
  ].join('');

  return `<!doctype html>
<html lang="en" data-slug="${escapeHtml(slug)}" data-rail="closed">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="generator" content="loupe">
<title>${escapeHtml(doc.title)}</title>
<script>${RAIL_BOOT}</script>
<style>
${CSS}</style>
</head>
<body>
<div class="shell">
<header class="page-head">
<h1>${escapeHtml(doc.title)}</h1>
${doc.subtitleHtml ? `<p class="subtitle">${doc.subtitleHtml}</p>` : ''}
<ul class="meta">${meta}</ul>
</header>
<main id="main">
${cards}
</main>
<footer class="page-foot">Rendered by loupe from <code>${escapeHtml(sourceLabel)}</code></footer>
</div>
<button class="rail-toggle" type="button" aria-controls="rail" aria-expanded="false">Timeline <span class="count">${rail.length}</span></button>
<div class="scrim"></div>
<aside class="rail" id="rail" aria-label="Timeline" data-filter="all">
<div class="rail-head">
<h2>Timeline</h2>
<div class="rail-filter" role="group" aria-label="Show">
<button type="button" data-filter="all" aria-pressed="true">All</button>
<button type="button" data-filter="log" aria-pressed="false">Log</button>
<button type="button" data-filter="changes" aria-pressed="false">Changes</button>
</div>
<button class="icon-btn rail-close" type="button" aria-label="Hide timeline">&times;</button>
</div>
<div class="rail-body">
${railContent}
</div>
</aside>
<script>{
${SCROLL}
${CLIENT}}</script>
</body>
</html>
`;
}
