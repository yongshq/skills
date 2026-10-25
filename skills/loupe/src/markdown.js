// Markdown in, loupe components out. Everything visual is decided here and in
// page.js, never by whoever wrote the markdown, so every page looks the same.
import { createHash } from 'node:crypto';
import { Marked, Renderer } from 'marked';
import { kebab } from './paths.js';

const STATUSES = ['done', 'active', 'blocked', 'todo'];
const CALLOUTS = { NOTE: 'note', WARN: 'warn', WARNING: 'warn', DONE: 'done' };
const CALLOUT_LABELS = { note: 'Note', warn: 'Warning', done: 'Done' };
const TIMELINE_HEADINGS = /^(timeline|log)$/i;

export function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// YAML-ish: flat `key: value` lines between --- fences at the very top.
export function splitFrontmatter(source) {
  const text = source.replace(/^﻿/, '').replace(/\r\n?/g, '\n');
  const match = /^---\n([\s\S]*?)\n---[ \t]*(?:\n|$)/.exec(text);
  if (!match) return { meta: {}, body: text };
  const meta = {};
  for (const line of match[1].split('\n')) {
    const kv = /^([A-Za-z][\w-]*)\s*:\s*(.*)$/.exec(line.trim());
    if (!kv) continue;
    meta[kv[1].toLowerCase()] = kv[2].trim().replace(/^(['"])(.*)\1$/, '$2');
  }
  return { meta, body: text.slice(match[0].length) };
}

const statusPill = {
  name: 'statusPill',
  level: 'inline',
  start(src) {
    const i = src.search(/\[status:/i);
    return i < 0 ? undefined : i;
  },
  tokenizer(src) {
    const m = /^\[status:\s*([a-z]+)\s*\]/i.exec(src);
    if (!m || !STATUSES.includes(m[1].toLowerCase())) return undefined;
    return { type: 'statusPill', raw: m[0], status: m[1].toLowerCase() };
  },
  renderer(token) {
    return pill(token.status);
  },
};

export function pill(status) {
  return `<span class="pill pill-${status}">${status}</span>`;
}

// GitHub-style alerts: `> [!NOTE] optional title` then quoted body lines.
function calloutExtension(inline) {
  return {
    name: 'callout',
    level: 'block',
    start(src) {
      const i = src.search(/^ {0,3}> ?\[!/m);
      return i < 0 ? undefined : i;
    },
    tokenizer(src) {
      const m = /^ {0,3}> ?\[!([A-Za-z]+)\][ \t]*([^\n]*)(?:\n|$)((?: {0,3}>[^\n]*(?:\n|$))*)/.exec(src);
      if (!m) return undefined;
      const kind = CALLOUTS[m[1].toUpperCase()];
      if (!kind) return undefined;
      const inner = m[3]
        .split('\n')
        .map((line) => line.replace(/^ {0,3}> ?/, ''))
        .join('\n');
      return {
        type: 'callout',
        raw: m[0],
        kind,
        title: m[2].trim(),
        tokens: this.lexer.blockTokens(inner, []),
      };
    },
    renderer(token) {
      const title = token.title ? inline(token.title) : CALLOUT_LABELS[token.kind];
      return (
        `<aside class="callout callout-${token.kind}">` +
        `<p class="callout-title">${title}</p>` +
        `${this.parser.parse(token.tokens)}</aside>\n`
      );
    },
  };
}

function splitPipes(line) {
  return line.split('|').map((part) => part.trim());
}

function renderStats(text, inline) {
  const tiles = text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [value, label = '', note = ''] = splitPipes(line);
      return (
        '<div class="stat">' +
        `<div class="stat-value">${inline(value)}</div>` +
        `<div class="stat-label">${inline(label)}</div>` +
        (note ? `<div class="stat-note">${inline(note)}</div>` : '') +
        '</div>'
      );
    });
  return `<div class="stats">${tiles.join('')}</div>\n`;
}

function renderCompare(text, inline, image) {
  const defaults = ['Before', 'After'];
  const panes = text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line, i) => {
      const [path, caption = ''] = splitPipes(line);
      return (
        '<figure class="compare-pane">' +
        image(path, caption || defaults[i] || '') +
        `<figcaption>${inline(caption || defaults[i] || '')}</figcaption>` +
        '</figure>'
      );
    });
  return `<div class="compare">${panes.join('')}</div>\n`;
}

// One Marked instance per render: the asset resolver differs per source file,
// and nothing leaks between pages.
export function createMarkdown({ resolveAsset = (href) => href } = {}) {
  const marked = new Marked({ gfm: true, breaks: false });
  const base = new Renderer();

  const inlineMd = (text) => marked.parseInline(text);

  const imageTag = (href, alt, title) => {
    const src = resolveAsset(href);
    if (!src) {
      return `<span class="image-missing">Image not found: ${escapeHtml(href)}</span>`;
    }
    const titleAttr = title ? ` title="${escapeHtml(title)}"` : '';
    return `<img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}"${titleAttr} loading="lazy">`;
  };

  marked.use({
    extensions: [statusPill, calloutExtension(inlineMd)],
    renderer: {
      code({ text, lang }) {
        const kind = (lang || '').trim().split(/\s+/)[0].toLowerCase();
        if (kind === 'stats') return renderStats(text, inlineMd);
        if (kind === 'compare') {
          return renderCompare(text, inlineMd, (path, alt) => imageTag(path, alt));
        }
        const label = kind ? `<span class="code-lang">${escapeHtml(kind)}</span>` : '';
        return `<div class="code">${label}<pre><code>${escapeHtml(text.replace(/\n$/, ''))}</code></pre></div>\n`;
      },
      // Raw HTML is shown as text: the component set is fixed on purpose.
      html(token) {
        const text = escapeHtml(token.text);
        return token.block ? `<p class="raw">${text.trim()}</p>\n` : text;
      },
      heading({ tokens, depth }) {
        const level = Math.min(Math.max(depth, 3), 6);
        return `<h${level}>${this.parser.parseInline(tokens)}</h${level}>\n`;
      },
      table(token) {
        return `<div class="table-wrap">${base.table.call(this, token)}</div>\n`;
      },
      list(token) {
        const tasks = token.items.filter((item) => item.task);
        if (tasks.length === 0) return false;
        const done = tasks.filter((item) => item.checked).length;
        const tag = token.ordered ? 'ol' : 'ul';
        const items = token.items.map((item) => this.listitem(item)).join('');
        return (
          `<div class="checklist"><p class="checklist-count">${done} of ${tasks.length} done</p>` +
          `<${tag} class="tasks">\n${items}</${tag}></div>\n`
        );
      },
      listitem(item) {
        if (!item.task) return false;
        const state = item.checked ? 'done' : 'pending';
        return `<li class="task task-${state}">${this.parser.parse(item.tokens)}</li>\n`;
      },
      checkbox({ checked }) {
        return `<span class="check" role="img" aria-label="${checked ? 'done' : 'pending'}"></span>`;
      },
      image({ href, title, text }) {
        return imageTag(href, text, title);
      },
      link(token) {
        const out = base.link.call(this, token);
        return /^https?:/i.test(token.href)
          ? out.replace(/^<a /, '<a target="_blank" rel="noopener noreferrer" ')
          : out;
      },
    },
  });

  return {
    lex: (body) => marked.lexer(body),
    parse: (tokens, links) => {
      const list = [...tokens];
      list.links = links;
      return marked.parser(list);
    },
    inline: inlineMd,
  };
}

function plainText(tokens) {
  return tokens
    .map((t) => (t.tokens ? plainText(t.tokens) : t.type === 'statusPill' ? '' : (t.text ?? '')))
    .join('')
    .replace(/\s+/g, ' ')
    .trim();
}

export function hashText(text) {
  return createHash('sha256').update(text.replace(/[ \t]+$/gm, '').trim()).digest('hex').slice(0, 16);
}

// Splits the document into header, intro, one section per H2, and the
// timeline section (kept apart so it shows in the rail, not the body).
export function parseDocument(source, md = createMarkdown(), { fallbackTitle = 'Untitled' } = {}) {
  const { meta, body } = splitFrontmatter(source);
  const tokens = md.lex(body);
  const links = tokens.links;

  let title = meta.title || '';
  let subtitleHtml = meta.subtitle ? md.inline(meta.subtitle) : '';
  const intro = [];
  const sections = [];
  let timeline = null;
  let current = null;
  let sawTitle = false;
  let awaitingSubtitle = false;

  for (const token of tokens) {
    if (token.type === 'heading' && token.depth === 1 && !sawTitle && !current && intro.length === 0) {
      sawTitle = true;
      if (!title) title = plainText(token.tokens);
      awaitingSubtitle = !subtitleHtml;
      continue;
    }
    if (token.type === 'heading' && token.depth === 2) {
      awaitingSubtitle = false;
      const heading = plainText(token.tokens);
      current = { heading, headingTokens: token.tokens, tokens: [], raw: '' };
      if (TIMELINE_HEADINGS.test(heading)) {
        timeline = timeline || current;
      } else {
        sections.push(current);
      }
      continue;
    }
    if (awaitingSubtitle && token.type === 'space') continue;
    if (awaitingSubtitle && token.type === 'paragraph') {
      subtitleHtml = md.parse([token], links).replace(/^<p>|<\/p>\n?$/g, '');
      awaitingSubtitle = false;
      continue;
    }
    awaitingSubtitle = false;
    if (current) {
      current.tokens.push(token);
      current.raw += token.raw;
    } else {
      intro.push(token);
    }
  }

  const used = new Set(['intro', 'timeline']);
  const uniqueId = (text) => {
    const stem = kebab(text) || 'section';
    let id = stem;
    for (let n = 2; used.has(id); n += 1) id = `${stem}-${n}`;
    used.add(id);
    return id;
  };

  const introRaw = intro.map((t) => t.raw).join('');
  return {
    meta,
    title: title || fallbackTitle,
    subtitleHtml,
    date: meta.date || '',
    intro: intro.some((t) => t.type !== 'space')
      ? { id: 'intro', key: 'intro', heading: 'Introduction', html: md.parse(intro, links), hash: hashText(introRaw) }
      : null,
    sections: sections.map((s) => ({
      id: uniqueId(s.heading),
      key: s.heading.toLowerCase(),
      heading: s.heading,
      headingHtml: md.parse([{ type: 'paragraph', tokens: s.headingTokens, raw: '', text: '' }], links)
        .replace(/^<p>|<\/p>\n?$/g, ''),
      html: md.parse(s.tokens, links),
      hash: hashText(s.raw),
    })),
    timelineItems: timeline ? listItemsOf(timeline.tokens) : [],
  };
}

// Top-level list items of the timeline section, as raw markdown text.
function listItemsOf(tokens) {
  const items = [];
  for (const token of tokens) {
    if (token.type !== 'list') continue;
    for (const item of token.items) items.push(item.text.trim());
  }
  return items;
}
