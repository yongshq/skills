#!/usr/bin/env python3
"""herald - render agent output as a local HTML review page and open it in the browser.

Usage:
    python3 herald.py notes.md [--out PATH] [--open] [--force]
    python3 herald.py a.md b.md ... [--title T] [--open] [--force]
    python3 herald.py FOLDER [--recursive] [--title T] [--open] [--force]
    python3 herald.py payload.json [--open] [--out PATH] [--channel NAME]
    cat payload.json | python3 herald.py - [--open]
    python3 herald.py --extract PAGE.html > notes.md
    python3 herald.py --install-extension [PATH]
    python3 herald.py --which-browser
    python3 herald.py --open-url http://localhost:5173/#/ledger --group Chamberlain

Writes the page and prints its path. Pass --open to also launch a browser,
and only when the user has asked to see it. A Markdown file (.md, or any
file passed with --from) renders with a timeline of its dated sections; it
is refused when its dated sections are out of order, unless --force. Several
Markdown files, or a folder of them, render as a booklet: a page of each
file with a sidebar listing them all, newest first; the booklet's own page
shows the newest. A JSON
payload renders the block list. --extract prints best-effort notes Markdown
recovered from an existing page, for migrating it. --install-extension
copies the tab group extension to where the browser loads it from.
--open-url opens a local dev server's page in the herald browser (never the
system default), and with --group NAME the extension puts it in a tab group
titled NAME.

See herald.md for the Markdown conventions and the payload schema.
"""

import base64
import contextlib
import glob
import hashlib
import html
import io
import itertools
import json
import math
import os
import platform
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import textwrap
import time
import urllib.parse
import urllib.request
from datetime import datetime

sys.dont_write_bytecode = True  # keep the skill directory free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract  # noqa: E402
import markdown  # noqa: E402

# Everything herald keeps lives under one folder: the pages, the browser
# config, and the extension copy. HERALD_HOME moves it (tests use it).
HERALD_HOME = os.path.abspath(os.path.expanduser(os.environ.get("HERALD_HOME") or "~/.herald"))
CACHE_DIR = os.path.join(HERALD_HOME, "pages")
CONFIG_FILE = os.path.join(HERALD_HOME, "config.json")

STATUS_LABELS = {
    "done": "done",
    "now": "in progress",
    "next": "next",
    "blocked": "blocked",
    "skip": "skipped",
}

# "READY", "BLOCKED: two writes first", "WAITING - on the supplier": the state word, then the rest.
STATE_VALUE = re.compile(r"^\s*(READY|BLOCKED|WAITING)\b[\s:,.\-]*(.*)$", re.I | re.S)

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #f7f6f3;
    --panel: #ffffff;
    --sunken: #f2f0ec;
    --border: #e2ded7;
    --border-strong: #cdc7bd;
    --text: #24211d;
    --muted: #6f6a63;
    --faint: #9a938a;
    --accent: #b4530a;
    --accent-soft: #fdf0e4;
    --ok: #2f7d52;
    --ok-soft: #e8f4ec;
    --danger: #b3341f;
    --danger-soft: #fcecea;
    --shadow: 0 1px 2px rgba(32,28,24,.05), 0 6px 18px rgba(32,28,24,.05);
    --radius: 12px;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16171a;
      --panel: #1e2024;
      --sunken: #17191c;
      --border: #2e3238;
      --border-strong: #414750;
      --text: #e7e5e1;
      --muted: #a3a8b0;
      --faint: #6f757d;
      --accent: #e8935a;
      --accent-soft: #2f2119;
      --ok: #6dc08c;
      --ok-soft: #1c2a22;
      --danger: #e5796a;
      --danger-soft: #2d1d1a;
      --shadow: 0 1px 2px rgba(0,0,0,.3), 0 6px 20px rgba(0,0,0,.25);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font: 15px/1.6 ui-sans-serif, -apple-system, "Segoe UI", Inter, Roboto, "Helvetica Neue", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .wrap { max-width: 820px; margin: 0 auto; padding: 40px 20px 96px; }

  header.page { margin-bottom: 28px; }
  header.page h1 { margin: 0 0 6px; font-size: 23px; font-weight: 650; letter-spacing: -.015em; }
  header.page p { margin: 0; color: var(--muted); font-size: 14px; max-width: 64ch; }
  .stamp { margin-top: 10px; font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; }

  .note {
    margin: 0 0 18px; padding: 12px 14px;
    border-left: 2px solid var(--border-strong);
    color: var(--muted); font-size: 14px; white-space: pre-wrap;
  }

  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow);
    margin-bottom: 18px;
    overflow: hidden;
  }
  .card-head {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    padding: 12px 14px 12px 16px;
    border-bottom: 1px solid var(--border);
  }
  .card-head.bare { border-bottom: 0; padding-bottom: 4px; }
  .label { font-size: 14px; font-weight: 600; letter-spacing: -.005em; }
  .meta {
    font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
    color: var(--muted); background: var(--bg);
    border: 1px solid var(--border); border-radius: 999px; padding: 2px 8px;
  }
  .spacer { flex: 1 1 auto; }
  .count { font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .edited {
    font-size: 11px; color: var(--accent); background: var(--accent-soft);
    border-radius: 999px; padding: 2px 8px; display: none;
  }
  .card.is-edited .edited { display: inline-block; }

  button {
    font: inherit; font-size: 13px; font-weight: 550;
    color: var(--text); background: var(--bg);
    border: 1px solid var(--border-strong); border-radius: 7px;
    padding: 5px 12px; cursor: pointer; white-space: nowrap;
    transition: background .12s ease, color .12s ease, border-color .12s ease;
  }
  button:hover { border-color: var(--accent); color: var(--accent); }
  button:active { transform: translateY(.5px); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button.ghost {
    border-color: transparent; background: transparent;
    color: var(--faint); padding: 5px 8px; display: none;
  }
  .card.is-edited button.ghost { display: inline-block; }
  button.ghost:hover { color: var(--accent); }
  button.copied { color: var(--ok); border-color: var(--ok); }

  .note-inline { padding: 10px 16px 0; color: var(--muted); font-size: 13px; white-space: pre-wrap; }

  textarea {
    display: block; width: 100%; border: 0; background: transparent;
    color: var(--text); font: inherit; line-height: 1.65;
    padding: 14px 16px 16px; resize: vertical;
    min-height: 80px; max-height: 70vh; overflow-y: auto;
  }
  textarea:focus { outline: none; }
  textarea::selection { background: var(--accent-soft); }

  /* ---- doc ---- */
  .doc { padding: 4px 16px 18px; }
  .doc-plain { padding: 0 2px; margin-bottom: 26px; }
  .doc > :first-child { margin-top: 12px; }
  .doc-plain > :first-child { margin-top: 0; }
  .doc > :last-child { margin-bottom: 0; }
  .doc h2 {
    font-size: 17px; font-weight: 640; letter-spacing: -.01em;
    margin: 28px 0 10px; padding-bottom: 6px; border-bottom: 1px solid var(--border);
  }
  .doc h3 { font-size: 15px; font-weight: 640; margin: 22px 0 8px; }
  .doc h4 {
    font-size: 12px; font-weight: 650; text-transform: uppercase;
    letter-spacing: .07em; color: var(--muted); margin: 20px 0 6px;
  }
  .doc p { margin: 0 0 12px; }
  .doc ul, .doc ol { margin: 0 0 12px; padding-left: 22px; }
  .doc li { margin-bottom: 5px; }
  .doc li > ul, .doc li > ol { margin: 5px 0 0; }
  .doc a { color: var(--accent); text-underline-offset: 2px; }
  .doc code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    font-size: .87em; background: var(--sunken);
    border: 1px solid var(--border); border-radius: 5px; padding: 1px 5px;
  }
  /* Scoped to the block, not .doc, so a fence boxes and scrolls wherever
     Markdown lands, step details included. The button rides the block's
     corner, outside the part that scrolls; the taller top padding keeps it
     clear of the first line. */
  .code-block { position: relative; margin: 0 0 14px; }
  .code-block pre {
    margin: 0; padding: 34px 14px 12px; overflow-x: auto;
    background: var(--sunken); border: 1px solid var(--border); border-radius: 9px;
  }
  .code-block pre code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    background: none; border: 0; padding: 0; font-size: 12.5px; line-height: 1.55;
  }
  .code-copy { position: absolute; top: 7px; right: 8px; font-size: 12px; padding: 2px 9px; }
  .doc blockquote {
    margin: 0 0 14px; padding: 2px 0 2px 14px;
    border-left: 2px solid var(--border-strong); color: var(--muted);
  }
  .doc blockquote > :last-child { margin-bottom: 0; }
  .doc hr { border: 0; border-top: 1px solid var(--border); margin: 22px 0; }
  .table-scroll { overflow-x: auto; margin: 0 0 14px; }
  .doc table { border-collapse: collapse; width: 100%; font-size: 14px; }
  .doc th, .doc td {
    text-align: left; padding: 7px 12px 7px 0;
    border-bottom: 1px solid var(--border); vertical-align: top;
  }
  .doc th {
    font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
    color: var(--muted); font-weight: 600;
  }
  .doc tbody tr:last-child td { border-bottom: 0; }

  /* ---- steps ---- */
  .steps { list-style: none; margin: 0; padding: 6px 16px 14px; counter-reset: step; }
  .steps li {
    position: relative; counter-increment: step;
    padding: 10px 0 10px 34px; border-bottom: 1px solid var(--border);
  }
  .steps li:last-child { border-bottom: 0; padding-bottom: 4px; }
  .steps li::before {
    content: counter(step);
    position: absolute; left: 0; top: 11px;
    width: 21px; height: 21px; border-radius: 50%;
    background: var(--sunken); border: 1px solid var(--border);
    color: var(--faint); font-size: 11px; font-weight: 600;
    display: flex; align-items: center; justify-content: center;
    font-variant-numeric: tabular-nums;
  }
  .steps li.s-done::before { content: "\\2713"; background: var(--ok-soft); border-color: var(--ok); color: var(--ok); }
  .steps li.s-now::before { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
  .steps li.s-blocked::before { content: "!"; background: var(--danger-soft); border-color: var(--danger); color: var(--danger); }
  .steps li.s-skip { opacity: .55; }
  .steps .step-title { font-weight: 550; }
  .steps li.s-done .step-title { color: var(--muted); font-weight: 500; }
  .steps li.s-skip .step-title { text-decoration: line-through; }
  .steps .step-detail { color: var(--muted); font-size: 13.5px; margin-top: 3px; }
  .steps .step-detail p { margin: 0 0 6px; }
  .steps .step-detail > :last-child { margin-bottom: 0; }
  .pill {
    display: inline-block; margin-left: 8px; vertical-align: 1.5px;
    font-size: 10.5px; text-transform: uppercase; letter-spacing: .06em;
    font-weight: 600; border-radius: 999px; padding: 1px 7px;
    background: var(--sunken); color: var(--faint); border: 1px solid var(--border);
  }
  .pill.p-done { background: var(--ok-soft); color: var(--ok); border-color: transparent; }
  .pill.p-now { background: var(--accent-soft); color: var(--accent); border-color: transparent; }
  .pill.p-blocked { background: var(--danger-soft); color: var(--danger); border-color: transparent; }

  /* ---- facts ---- */
  .facts { margin: 0; padding: 12px 16px 14px; display: grid; grid-template-columns: auto 1fr; gap: 7px 18px; }
  .facts dt {
    font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
    color: var(--muted); font-weight: 600; padding-top: 2px; white-space: nowrap;
  }
  .facts dd { margin: 0; font-size: 14px; }
  .facts dd code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    font-size: .87em; background: var(--sunken);
    border: 1px solid var(--border); border-radius: 5px; padding: 1px 5px;
  }
  .facts dd a { color: var(--accent); }

  #herald-banner {
    position: fixed; right: 18px; bottom: 18px; z-index: 99;
    display: flex; align-items: center; gap: 12px;
    background: var(--panel); color: var(--text);
    border: 1px solid var(--accent); border-radius: 10px;
    padding: 11px 13px 11px 15px; box-shadow: var(--shadow);
    font-size: 13.5px; max-width: min(92vw, 380px);
    animation: herald-rise .18s ease-out;
  }
  @keyframes herald-rise { from { opacity: 0; transform: translateY(6px); } }
  #herald-banner .msg { line-height: 1.4; }
  #herald-banner .msg small { display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }

  footer.page { margin-top: 32px; color: var(--faint); font-size: 12px; text-align: center; }
  kbd {
    font: inherit; font-size: 11px; color: var(--muted);
    border: 1px solid var(--border-strong); border-bottom-width: 2px;
    border-radius: 4px; padding: 1px 5px;
  }
  @media (max-width: 600px) {
    .wrap { padding: 24px 14px 72px; }
    .card-head { padding: 10px 12px; }
    textarea, .doc, .steps, .facts { padding-left: 12px; padding-right: 12px; }
    .facts { grid-template-columns: 1fr; gap: 2px 0; }
    .facts dd { margin-bottom: 8px; }
  }
__EXTRA_CSS__
</style>
</head>
<body>
<div class="wrap">
__HEADER__
__BLOCKS__
__FOOTER__
</div>
<script>
var HERALD = { version: "__VERSION__", verUrl: __VERURL__, pollMs: __POLLMS__ };
(function () {
  function fit(ta) {
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight + 2, window.innerHeight * 0.7) + 'px';
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var tmp = document.createElement('textarea');
      tmp.value = text;
      tmp.setAttribute('readonly', '');
      tmp.style.position = 'fixed';
      tmp.style.top = '-1000px';
      document.body.appendChild(tmp);
      tmp.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      document.body.removeChild(tmp);
      ok ? resolve() : reject(new Error('copy failed'));
    });
  }

  // An icon button keeps its icon: the message goes in its tooltip, and a
  // check stands in for the icon while .copied is on.
  function flash(btn, msg) {
    var icon = btn.querySelector('svg') !== null;
    if (btn._t) { clearTimeout(btn._t); } else { btn._label = icon ? btn.title : btn.textContent; }
    if (icon) { btn.title = msg; } else { btn.textContent = msg; }
    btn.classList.toggle('copied', !icon || msg === 'Copied');
    btn._t = setTimeout(function () {
      if (icon) { btn.title = btn._label; } else { btn.textContent = btn._label; }
      btn.classList.remove('copied');
      btn._t = null;
    }, 1400);
  }

  document.querySelectorAll('[data-copy]').forEach(function (btn) {
    var code = btn.getAttribute('data-copy') === 'code' ? btn.parentNode.querySelector('pre') : null;
    var card = code ? null : btn.closest('.card');
    var ta = card ? card.querySelector('textarea') : null;

    btn.addEventListener('click', function () {
      var text = code ? code.textContent : ta ? ta.value : (btn.getAttribute('data-raw') || '');
      copyText(text).then(
        function () { flash(btn, 'Copied'); },
        function () {
          // Leave the text selected so Ctrl+C has something to copy.
          if (ta) {
            ta.select();
          } else if (code) {
            var range = document.createRange();
            range.selectNodeContents(code);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
          }
          flash(btn, 'Press Ctrl+C');
        }
      );
    });

    if (!ta) { return; }

    var reset = card.querySelector('[data-reset]');
    var count = card.querySelector('.count');
    var original = ta.value;

    function sync() {
      fit(ta);
      var n = ta.value.length;
      if (count) { count.textContent = n.toLocaleString() + (n === 1 ? ' char' : ' chars'); }
      card.classList.toggle('is-edited', ta.value !== original);
    }

    if (reset) {
      reset.addEventListener('click', function () { ta.value = original; sync(); ta.focus(); });
    }
    ta.addEventListener('input', sync);
    ta.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); btn.click(); }
    });
    sync();
  });

  window.addEventListener('resize', function () {
    document.querySelectorAll('textarea').forEach(fit);
  });

  /* ---- hot reload -------------------------------------------------------
     A file:// page cannot fetch(), but it CAN load a <script> sibling, so the
     version marker is delivered as executable JS rather than read as data.
     An edited draft is never discarded: the page offers the reload instead of
     taking it. */
  var SCROLL_KEY = 'herald:scroll:' + HERALD.verUrl;

  try {
    var saved = sessionStorage.getItem(SCROLL_KEY);
    if (saved !== null) {
      sessionStorage.removeItem(SCROLL_KEY);
      window.scrollTo(0, parseInt(saved, 10) || 0);
    }
  } catch (e) { /* private window, or storage blocked: scroll just resets */ }

  function edited() {
    return document.querySelector('.card.is-edited') !== null;
  }

  function reload() {
    try { sessionStorage.setItem(SCROLL_KEY, String(window.scrollY)); } catch (e) {}
    location.reload();
  }

  var banner = null;
  function offer() {
    if (banner) { return; }
    banner = document.createElement('div');
    banner.id = 'herald-banner';
    var msg = document.createElement('div');
    msg.className = 'msg';
    msg.innerHTML = 'A newer version is ready.<small>Your edits are still here. Reloading replaces them.</small>';
    var go = document.createElement('button');
    go.type = 'button';
    go.textContent = 'Reload';
    go.addEventListener('click', reload);
    var no = document.createElement('button');
    no.type = 'button';
    no.className = 'ghost';
    no.style.display = 'inline-block';
    no.textContent = 'Keep';
    no.addEventListener('click', function () { banner.remove(); banner = null; });
    banner.appendChild(msg);
    banner.appendChild(no);
    banner.appendChild(go);
    document.body.appendChild(banner);
  }

  window.heraldVersion = function (v) {
    if (!v || v === HERALD.version) { return; }
    if (edited()) { offer(); } else { reload(); }
  };

  function poll() {
    if (document.visibilityState !== 'visible') { return; }
    var s = document.createElement('script');
    s.src = HERALD.verUrl + '?t=' + Date.now();
    s.onload = s.onerror = function () { s.remove(); };
    document.head.appendChild(s);
  }

  if (HERALD.pollMs > 0) {
    setInterval(poll, HERALD.pollMs);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') { poll(); }
    });
  }
})();
</script>
__EXTRA_JS__
</body>
</html>
"""


def esc(value):
    return html.escape(str(value), quote=True)


def card_head(label, meta=None, copy_raw=None, bare=False, extras=""):
    parts = ['<div class="card-head%s">' % (" bare" if bare else "")]
    if label:
        parts.append('<span class="label">%s</span>' % esc(label))
    if meta:
        parts.append('<span class="meta">%s</span>' % esc(meta))
    parts.append(extras)
    parts.append('<span class="spacer"></span>')
    if copy_raw is not None:
        parts.append('<button data-copy data-raw="%s" type="button">Copy</button>' % esc(copy_raw))
    parts.append("</div>")
    return "".join(parts)


def render_draft(block, idx, ident=None, back=None):
    """A draft card. ident is its anchor, for a Waiting on you step that
    names it; back is that card's id, which a gate's banner links to."""
    label = block.get("label") or "Draft %d" % idx
    gate = block.get("gate")
    extras = ('<span class="edited">edited</span><span class="spacer"></span>'
              '<span class="count"></span>'
              '<button class="ghost" data-reset type="button">Reset</button>')
    copy = ('<button data-copy data-gated title="%s" type="button">Copy</button>'
            % esc("Do first: %s" % gate)) if gate else '<button data-copy type="button">Copy</button>'
    # A gated head keeps Copy on its line, so its meta and label may be cut
    # short; their titles still hold all of it.
    full = (lambda text: ' title="%s"' % esc(text)) if gate else (lambda text: "")
    meta = ""
    if block.get("meta"):
        meta = '<span class="meta"%s>%s</span>' % (full(block["meta"]), esc(block["meta"]))
    head = ('<div class="card-head">'
            '<span class="label"%s>%s</span>%s%s%s</div>') % (full(label), esc(label), meta, extras, copy)
    anchor = ' id="%s"' % ident if ident else ""
    if gate:
        # What must happen before this is sent, said above the card rather
        # than in a tooltip, so it is read before the box is.
        link = ('<a class="gate-back" href="#%s">Waiting on you</a>' % back) if back else ""
        parts = ['<section class="card is-gated"%s data-gate="%s">' % (anchor, esc(gate)),
                 '<div class="gate" role="note"><span class="gate-word">Do first</span>'
                 '<span class="gate-text">%s</span>%s</div>' % (markdown.inline(str(gate)), link),
                 head]
    else:
        parts = ['<section class="card"%s>' % anchor, head]
    if block.get("note"):
        parts.append('<p class="note-inline">%s</p>' % esc(block["note"]))
    parts.append('<textarea name="draft" spellcheck="true" aria-label="%s">%s</textarea>'
                 % (esc(label), html.escape(block.get("body", ""), quote=False)))
    parts.append("</section>")
    return "\n".join(parts)


def render_note(block):
    return '<p class="note">%s</p>' % esc(block.get("body", ""))


def render_doc(block):
    body = block.get("body", "")
    inner = markdown.render(body)
    if not block.get("label"):
        return '<section class="doc doc-plain">%s</section>' % inner
    head = card_head(block["label"], block.get("meta"),
                     copy_raw=body if block.get("copyable") else None)
    return '<section class="card">%s<div class="doc">%s</div></section>' % (head, inner)


def render_steps(block):
    items = block.get("items") or []
    rows = []
    for item in items:
        if isinstance(item, str):
            item = {"title": item}
        status = (item.get("status") or "").lower()
        cls = " s-%s" % status if status in STATUS_LABELS else ""
        pill = ('<span class="pill p-%s">%s</span>' % (status, STATUS_LABELS[status])
                if status in STATUS_LABELS and status != "next" else "")
        detail = ('<div class="step-detail">%s</div>' % markdown.render(item["detail"])
                  if item.get("detail") else "")
        rows.append('<li class="%s"><span class="step-title">%s</span>%s%s</li>'
                    % (cls.strip(), esc(item.get("title", "")), pill, detail))
    body = '<ol class="steps">%s</ol>' % "".join(rows)
    if not block.get("label"):
        return '<section class="card">%s</section>' % body
    return '<section class="card">%s%s</section>' % (
        card_head(block["label"], block.get("meta")), body)


def render_facts(block, states=False):
    """A facts card. With `states`, a Status fact that opens with READY,
    BLOCKED or WAITING is lifted out of the list into a coloured banner across
    the top of the card, so where the work stands reads at a glance."""
    items = block.get("items") or []
    rows, banner = [], ""
    for item in items:
        if isinstance(item, dict):
            key, value = item.get("key", ""), item.get("value", "")
        else:
            key, value = (list(item) + ["", ""])[:2]
        state = STATE_VALUE.match(str(value)) if states and str(key).strip().lower() == "status" else None
        if state and not banner:
            word = state.group(1).upper()
            banner = ('<div class="state st-%s" data-key="%s" data-value="%s">'
                      '<span class="state-word">%s</span><span class="state-text">%s</span></div>'
                      % (word.lower(), esc(key), esc(value), word, markdown.inline(state.group(2))))
            continue
        rows.append("<dt>%s</dt><dd>%s</dd>" % (esc(key), markdown.inline(str(value))))
    body = banner + ('<dl class="facts">%s</dl>' % "".join(rows) if rows or not banner else "")
    if not block.get("label"):
        return '<section class="card">%s</section>' % body
    return '<section class="card">%s%s</section>' % (
        card_head(block["label"], block.get("meta"), bare=True), body)


# ---- stats, before and after, images and video ------------------------------
# The same components a Markdown page gets from ```stats, ```compare and
# ![alt](path), as blocks. A label puts them in a card; without one they sit
# on the page as they are.

def _rows(items, keys):
    out = []
    for item in items or []:
        if isinstance(item, dict):
            row = [item.get(k, "") for k in keys]
        elif isinstance(item, (list, tuple)):
            row = list(item)
        else:
            row = [item]
        out.append([str(v or "") for v in (row + [""] * len(keys))[:len(keys)]])
    return out


def _framed(block, inner):
    if not block.get("label"):
        return inner
    return '<section class="card">%s<div class="card-pad">%s</div></section>' % (
        card_head(block["label"], block.get("meta")), inner)


def render_stats(block):
    return _framed(block, markdown.stats_html(_rows(block.get("items"), ("value", "label", "note"))))


def render_compare(block):
    return _framed(block, markdown.compare_html(_rows(block.get("items"), ("src", "caption"))))


def render_media(block):
    caption = str(block.get("caption") or "")
    figure = '<figure class="media-fig">%s%s</figure>' % (
        markdown.media_tag(str(block.get("src") or ""), str(block.get("alt") or markdown.plain(caption))),
        "<figcaption>%s</figcaption>" % markdown.inline(caption) if caption else "")
    return _framed(block, figure)


MEDIA_TAGS = ('<div class="stats">', '<div class="compare">', '<figure class="media-fig">',
              '<img class="media"', '<video class="media"', '<span class="media-missing">')

MEDIA_CSS = """
  /* ---- stats, before and after, images and video ---- */
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin: 0 0 18px; }
  .stat {
    min-width: 0; padding: 12px 14px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; box-shadow: var(--shadow);
  }
  .card .stat, .doc .stat { background: var(--sunken); box-shadow: none; }
  .doc .stats, .card-pad .stats { margin-bottom: 14px; }
  .stat-value {
    font-size: 22px; font-weight: 650; letter-spacing: -.015em; line-height: 1.25;
    font-variant-numeric: tabular-nums; overflow-wrap: anywhere;
  }
  .stat-label { margin-top: 3px; font-size: 13px; color: var(--muted); }
  .stat-note { margin-top: 3px; font-size: 12px; color: var(--faint); }
  .compare { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0 0 18px; }
  .doc .compare, .card-pad .compare { margin-bottom: 14px; }
  .compare-pane, .media-fig { margin: 0; min-width: 0; }
  .media-fig { margin-bottom: 18px; }
  .card-pad .media-fig { margin-bottom: 14px; }
  .compare-pane figcaption, .media-fig figcaption { margin-top: 6px; font-size: 13px; color: var(--muted); }
  img.media, video.media {
    display: block; max-width: 100%; height: auto;
    background: var(--sunken); border: 1px solid var(--border); border-radius: 9px;
  }
  .doc img.media, .doc video.media { margin: 4px 0; }
  .media-missing {
    display: inline-block; padding: 6px 10px; font-size: 13px; color: var(--muted);
    border: 1px dashed var(--border-strong); border-radius: 8px;
  }
  .card-pad { padding: 14px 16px 2px; }
  @media (max-width: 600px) {
    .compare { grid-template-columns: minmax(0, 1fr); }
    .card-pad { padding-left: 12px; padding-right: 12px; }
  }
"""


def image_size(path):
    """(width, height) of a PNG, GIF or JPEG from its header, else None, so
    the page keeps its layout while an image loads and a hot reload lands
    back where the reader was."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:6] in (b"GIF87a", b"GIF89a"):
                return int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")
            if head[:2] != b"\xff\xd8":
                return None
            fh.seek(2)
            while True:
                mark = fh.read(2)
                if len(mark) < 2 or mark[0] != 0xFF:
                    return None
                length = int.from_bytes(fh.read(2), "big")
                # SOF0 to SOF15, less the DHT, JPG and DAC markers.
                if 0xC0 <= mark[1] <= 0xCF and mark[1] not in (0xC4, 0xC8, 0xCC):
                    frame = fh.read(5)
                    return int.from_bytes(frame[3:5], "big"), int.from_bytes(frame[1:3], "big")
                fh.seek(length - 2, 1)
    except (OSError, ValueError):
        return None


class Assets:
    """The media resolver for one page: a local image or video is copied into
    the page's assets folder, so the page shows it from anywhere; any other
    local file is never copied. A relative path is read from `base`, the
    folder of the Markdown or JSON file. A copy is redone only when the file
    changed, and its URL carries the file's mtime, so a changed image also
    changes the page's version and the open tab reloads."""

    def __init__(self, base, folder, prefix):
        self.base, self.folder, self.prefix = base, folder, prefix
        self.used = set()

    def __call__(self, href):
        clean = urllib.parse.unquote(re.sub(r"[?#].*$", "", href))
        kind = markdown.media_kind(clean)
        if not kind:
            return {"note": "Not an image or video, so not copied"}
        # The limit holds for the file, not the name in the link: a link
        # through a symlink is judged by what it points at.
        try:
            path = os.path.realpath(os.path.join(self.base, os.path.expanduser(clean)))
            st = os.stat(path)
        except (OSError, ValueError):
            return None
        if not os.path.isfile(path):
            return None
        if markdown.media_kind(path) != kind:
            return {"note": "Not an image or video, so not copied"}
        name = "%s-%s" % (hashlib.sha1(path.encode("utf-8")).hexdigest()[:8],
                          re.sub(r"[^\w.-]+", "_", os.path.basename(path)))
        copy = os.path.join(self.folder, name)
        try:
            have = os.stat(copy)
            fresh = have.st_size == st.st_size and int(have.st_mtime) == int(st.st_mtime)
        except OSError:
            fresh = False
        if not fresh:
            # A file that is unreadable, or gone since the stat, reads as missing.
            try:
                os.makedirs(self.folder, exist_ok=True)
                shutil.copy2(path, copy)
            except OSError:
                return None
        self.used.add(name)
        asset = {"src": "%s%s?v=%d" % (self.prefix, urllib.parse.quote(name), int(st.st_mtime))}
        size = image_size(path) if kind == "image" else None
        if size:
            asset["width"], asset["height"] = size
        return asset

    def prune(self):
        """Drop the copies this render no longer points at."""
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        for name in names:
            if name not in self.used:
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(self.folder, name))
        if not self.used:
            with contextlib.suppress(OSError):
                os.rmdir(self.folder)


# ---- graph ----------------------------------------------------------------
# A pannable node/edge diagram. The payload carries names and relationships
# only; every coordinate on the page is computed here, because the caller
# knows what connects to what and does not know where it should sit.
#
# Layered, left to right. An edge that spans more than one column gets a
# waypoint in each column it passes, so it runs in a lane of its own between
# the boxes there instead of under one of them. Edges leave and enter a box at
# spread ports, curve only in the open gap between two columns, and each gap
# is as wide as the labels and the slopes crossing it need. A diagram too wide
# for the card wraps onto more rows: an edge that wraps goes straight down
# from the bottom of its source when its target is under or left of it (else
# down the gap beside it), along the channel between the rows, and straight
# down into the top of its target when nothing sits above it there (else down
# the gap just left of it). A label sits on a clear stretch of its own edge,
# on a halo the line cannot show through.

GRAPH_HEAD_H = 30.0
GRAPH_ROW_H = 18.0
GRAPH_ROW_PAD = 9.0
GRAPH_GAP_X = 76.0       # least gap between two columns
GRAPH_GAP_Y = 30.0       # between two boxes in a column
GRAPH_LANE = 18.0        # between a box and an edge passing it, or two such edges
GRAPH_TRACK = 11.0       # between parallel edges in a wrap margin or channel
GRAPH_PAD = 26.0
GRAPH_PAD_FOOT = 40.0
GRAPH_HINT = 36.0        # screen px at the bottom of the view kept clear for the hint
GRAPH_HINT_W = 240.0     # and from its left edge, for as far as the hint reaches
GRAPH_MIN_W = 142.0
GRAPH_MAX_W = 320.0
GRAPH_GROUPS = 6
GRAPH_CHAR = 6.7         # one character of an edge label, 11px monospace
GRAPH_LABEL_H = 16.0
GRAPH_LABEL_MAX = 28     # characters of an edge label shown; the rest in its tooltip
GRAPH_CARD_MIN = 561.0      # the narrowest desktop card the view is shown in
GRAPH_FIT = (780.0, 380.0)   # the card's view, which a wrap tries to fill
GRAPH_WRAP_COLS = 5      # more columns than this, or wider than
GRAPH_WRAP_RATIO = 2.5   # this times the height, and rows are tried


def _graph_size(node):
    title = str(node.get("title") or node.get("id") or "")
    rows = [str(r) for r in (node.get("rows") or [])]
    widths = [len(title) * 7.7 + 26.0]
    widths += [len(r) * 7.05 + 26.0 for r in rows]
    width = max(min(max(widths), GRAPH_MAX_W), GRAPH_MIN_W)
    height = GRAPH_HEAD_H + (len(rows) * GRAPH_ROW_H + GRAPH_ROW_PAD if rows else 0.0)
    return round(width, 2), round(height, 2)


def _graph_tag(edge):
    return str(edge.get("card") or edge.get("label") or "")


def _graph_shown(tag):
    """The part of a label drawn on the line: a long one is cut short, so it
    does not widen its whole gap, and keeps its full text in a tooltip."""
    if len(tag) <= GRAPH_LABEL_MAX:
        return tag
    return tag[:GRAPH_LABEL_MAX - 1].rstrip() + "\u2026"


def _graph_acyclic(ids, links):
    """Which links to draw against the flow so the rest has no cycle.

    A depth-first walk in payload order, starting from the nodes nothing
    points at, flips every edge that closes a loop. The flipped edge is still
    drawn pointing the way the payload says.
    """
    out = {nid: [] for nid in ids}
    has_in = {e["to"] for e in links}
    for k, e in enumerate(links):
        out[e["from"]].append(k)
    flip = [False] * len(links)
    state = {nid: 0 for nid in ids}
    roots = [n for n in ids if n not in has_in] + [n for n in ids if n in has_in]
    for root in roots:
        if state[root]:
            continue
        state[root] = 1
        stack = [(root, iter(out[root]))]
        while stack:
            nid, todo = stack[-1]
            k = next(todo, None)
            if k is None:
                state[nid] = 2
                stack.pop()
                continue
            to = links[k]["to"]
            if state[to] == 1:
                flip[k] = True
            elif state[to] == 0:
                state[to] = 1
                stack.append((to, iter(out[to])))
    return flip


def _graph_layers(ids, pairs):
    """Longest-path columns, then a node with more edges out than in moves
    right, up against its nearest successor, so a lone source does not trail
    a long edge from the first column."""
    index = {nid: i for i, nid in enumerate(ids)}
    succ = {nid: [] for nid in ids}
    pred = {nid: [] for nid in ids}
    for a, b in pairs:
        succ[a].append(b)
        pred[b].append(a)
    need = {nid: len(pred[nid]) for nid in ids}
    ready = [nid for nid in ids if not need[nid]]
    topo = []
    while ready:
        nid = ready.pop(0)
        topo.append(nid)
        for b in succ[nid]:
            need[b] -= 1
            if not need[b]:
                ready.append(b)
                ready.sort(key=index.get)
    layer = {nid: 0 for nid in ids}
    for nid in topo:
        for b in succ[nid]:
            layer[b] = max(layer[b], layer[nid] + 1)
    for nid in reversed(topo):
        if succ[nid] and len(succ[nid]) > len(pred[nid]):
            layer[nid] = max(layer[nid], min(layer[b] for b in succ[nid]) - 1)
    seats = {v: i for i, v in enumerate(sorted(set(layer.values())))}
    return {nid: seats[layer[nid]] for nid in ids}


def _graph_crossings(order, gaps):
    pos = {}
    for col in order:
        for i, e in enumerate(col):
            pos[e] = i
    total = 0
    for segs in gaps:
        s = [(pos[u], pos[v]) for u, v in segs]
        for i in range(len(s)):
            for j in range(i + 1, len(s)):
                if (s[i][0] - s[j][0]) * (s[i][1] - s[j][1]) < 0:
                    total += 1
    return total


def _graph_order(layers, preds, succs, gaps):
    """Barycentre sweeps down and up the columns, keeping the order with the
    fewest crossings. A node with no neighbour on the side being read keeps
    its seat; ties keep the current order, so the result is stable."""

    def sweep(col, ref, nbrs):
        seat = {e: i for i, e in enumerate(ref)}

        def key(item):
            i, e = item
            s = [seat[x] for x in nbrs[e] if x in seat]
            return (sum(s) / len(s) if s else float(i), i)

        return [e for _, e in sorted(enumerate(col), key=key)]

    order = [list(c) for c in layers]
    best, fewest = [list(c) for c in order], _graph_crossings(order, gaps)
    for _ in range(8):
        if not fewest:
            break
        for c in range(1, len(order)):
            order[c] = sweep(order[c], order[c - 1], preds)
        for c in range(len(order) - 2, -1, -1):
            order[c] = sweep(order[c], order[c + 1], succs)
        count = _graph_crossings(order, gaps)
        if count < fewest:
            best, fewest = [list(c) for c in order], count
    return best


def _graph_pack(targets, seps):
    """Positions as close to `targets` as they can be while each sits at least
    seps[i] below the one before: least squares under order constraints, by
    pooling adjacent violators."""
    off = [0.0]
    for s in seps:
        off.append(off[-1] + s)
    pools = []
    for t, o in zip(targets, off):
        pools.append([t - o, 1])
        while len(pools) > 1 and pools[-2][0] * pools[-1][1] > pools[-1][0] * pools[-2][1]:
            s, n = pools.pop()
            pools[-1][0] += s
            pools[-1][1] += n
    flat = []
    for s, n in pools:
        flat += [s / n] * n
    return [z + o for z, o in zip(flat, off)]


def _graph_bezier(p0, c1, c2, p1, t):
    u = 1.0 - t
    return (u * u * u * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t * t * t * p1[0],
            u * u * u * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t * t * t * p1[1])


def _graph_tidy(points):
    """An orthogonal polyline without repeated points or straight-through
    corners, so a drop that needs no jog is drawn as one line."""
    out = []
    for p in points:
        if out and abs(p[0] - out[-1][0]) < 0.05 and abs(p[1] - out[-1][1]) < 0.05:
            continue
        if len(out) > 1 and any(abs(out[-2][a] - out[-1][a]) < 0.05 and abs(out[-1][a] - p[a]) < 0.05
                                for a in (0, 1)):
            out[-1] = p
            continue
        out.append(p)
    return out


def _graph_round(points, radius=8.0):
    """An orthogonal polyline as path ops, its corners rounded."""
    ops = []
    for i in range(1, len(points)):
        a, b = points[i - 1], points[i]
        if i + 1 < len(points):
            c = points[i + 1]
            r = min(radius, (abs(b[0] - a[0]) + abs(b[1] - a[1])) / 2.0,
                    (abs(c[0] - b[0]) + abs(c[1] - b[1])) / 2.0)
            din = ((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1]))
            dout = ((c[0] > b[0]) - (c[0] < b[0]), (c[1] > b[1]) - (c[1] < b[1]))
            if r > 0.5 and din != dout:
                ops.append(("L", (b[0] - din[0] * r, b[1] - din[1] * r)))
                ops.append(("Q", b, (b[0] + dout[0] * r, b[1] + dout[1] * r)))
                continue
        ops.append(("L", b))
    return ops


def _graph_sample(start, ops):
    pts, pen = [start], start
    for op in ops:
        if op[0] == "C":
            pts += [_graph_bezier(pen, op[1], op[2], op[3], k / 16.0) for k in range(1, 17)]
        else:
            end = op[-1]
            pts += [(pen[0] + (end[0] - pen[0]) * k / 12.0, pen[1] + (end[1] - pen[1]) * k / 12.0)
                    for k in range(1, 13)]
        pen = op[-1]
    return pts


def _graph_hits(a, b, pad=0.0):
    return (a[0] - pad < b[0] + b[2] and b[0] - pad < a[0] + a[2]
            and a[1] - pad < b[1] + b[3] and b[1] - pad < a[1] + a[3])


def _graph_crosses(p, q, r):
    """Whether the straight piece p-q of a line passes through rectangle r."""
    t0, t1 = 0.0, 1.0
    for s, d, lo, hi in ((p[0], q[0] - p[0], r[0], r[0] + r[2]),
                         (p[1], q[1] - p[1], r[1], r[1] + r[3])):
        if abs(d) < 1e-9:
            if not lo < s < hi:
                return False
            continue
        a, b = sorted(((lo - s) / d, (hi - s) / d))
        t0, t1 = max(t0, a), min(t1, b)
        if t0 >= t1:
            return False
    return True


def _graph_channel(runs):
    """The order, top to bottom, of the runs along one channel between two
    rows that crosses least. A run (key, x_in, x_out) comes down into the
    channel at x_in and leaves it downward at x_out, so it crosses a run below
    it when its way out lands inside that run, and a run above it when its way
    in drops through that one."""

    def cost(a, b):
        lo, hi = sorted((b[1], b[2]))
        n = lo < a[2] < hi
        lo, hi = sorted((a[1], a[2]))
        return n + (lo < b[1] < hi)

    runs = sorted(runs, key=lambda r: (r[1] + r[2], r[0]))
    if len(runs) > 6:
        return runs
    return list(min(itertools.permutations(runs),
                    key=lambda p: sum(cost(p[i], p[j]) for i in range(len(p))
                                      for j in range(i + 1, len(p)))))


def _graph_layout(nodes, edges):
    """Deterministic layered layout, left to right, wrapped onto rows when it
    would be too wide for the card.

    Returns the box of each node, one route per kept edge (in payload order)
    and the drawing's size. The same payload must always produce the same
    picture: the page hot-reloads on every rewrite, and a diagram that
    reshuffles itself when a typo is fixed is worse than no diagram.
    """
    ids = [n["id"] for n in nodes]
    index = {nid: i for i, nid in enumerate(ids)}
    links = [e for e in edges
             if e.get("from") in index and e.get("to") in index
             and e.get("from") != e.get("to")]
    flip = _graph_acyclic(ids, links)
    pairs = [(e["to"], e["from"]) if f else (e["from"], e["to"]) for e, f in zip(links, flip)]
    layer = _graph_layers(ids, pairs)

    # Elements: the nodes in payload order, then one waypoint per column an
    # edge passes through. Each edge becomes a chain of one-column segments.
    el = [{"node": nid, "layer": layer[nid], "w": _graph_size(n)[0], "h": _graph_size(n)[1]}
          for nid, n in zip(ids, nodes)]
    chains, segs = [], []
    for k, (a, b) in enumerate(pairs):
        chain = [index[a]]
        for c in range(layer[a] + 1, layer[b]):
            el.append({"node": None, "layer": c, "w": 0.0, "h": 2.0, "edge": k})
            chain.append(len(el) - 1)
        chain.append(index[b])
        chains.append(chain)
        segs += [(chain[i], chain[i + 1], k, i) for i in range(len(chain) - 1)]
    depth = max(layer.values()) + 1
    layers = [[] for _ in range(depth)]
    for i, e in enumerate(el):
        layers[e["layer"]].append(i)
    preds = [[] for _ in el]
    succs = [[] for _ in el]
    gaps = [[] for _ in range(depth)]
    for u, v, _, _ in segs:
        succs[u].append(v)
        preds[v].append(u)
        gaps[el[u]["layer"]].append((u, v))
    order = _graph_order(layers, preds, succs, gaps)

    def splits(rows):
        """Every way to cut the columns into `rows` rows of two or more,
        or just the even split when there would be too many to try."""
        cuts = [c for c in itertools.combinations(range(2, depth - 1), rows - 1)
                if all(b - a >= 2 for a, b in zip((0,) + c, c + (depth,)))]
        if len(cuts) > 40:
            even = [round(depth * r / rows) for r in range(1, rows)]
            cuts = [tuple(even)]
        for c in cuts:
            edges = (0,) + c + (depth,)
            yield [list(range(a, b)) for a, b in zip(edges, edges[1:])]

    def score(geo, bands):
        # A row costs, so does the share of edges that wrap round to the next
        # row, and so does every edge that goes the long way round: wrapping
        # has to earn its keep with a bigger fit and still read directly.
        fit = min(GRAPH_FIT[0] / geo["width"], GRAPH_FIT[1] / geo["height"])
        n = max(len(links), 1)
        cut = geo["wrapped"] / n
        loops = sum(max(0.0, r - 2.0) for r in geo["detour"]) / n
        far = max(geo["detour"] + [0.0])
        return fit / (1.1 ** (len(bands) - 1) * (1.0 + 0.3 * cut) * (1.0 + loops)
                      * (1.0 + max(0.0, far - 2.5)))

    ctx = {"links": links, "flip": flip, "el": el, "chains": chains, "segs": segs,
           "order": order, "preds": preds, "succs": succs, "nodes": ids}
    # Candidates are scored on a draft without labels, which is most of the
    # cost; only the winner is laid out in full.
    draft = dict(ctx, draft=True)
    best = [list(range(depth))]
    geo = _graph_geometry(draft, best)
    top = score(geo, best)
    wide = geo["width"] > GRAPH_WRAP_RATIO * geo["height"]
    if depth > 3 and (depth > GRAPH_WRAP_COLS or wide):
        for rows in range(2, min(depth // 2, 4) + 1):
            for bands in splits(rows):
                mark = score(_graph_geometry(draft, bands), bands)
                if mark > top:
                    best, top = bands, mark
    return _graph_geometry(ctx, best)


def _graph_geometry(ctx, bands):
    """Place and route everything for one split of the columns into rows."""
    el, preds, succs = ctx["el"], ctx["preds"], ctx["succs"]
    band_of = {}
    for r, cols in enumerate(bands):
        for c in cols:
            band_of[c] = r
    lay = [e["layer"] for e in el]

    def same(a, b):
        return band_of[lay[a]] == band_of[lay[b]]

    # An edge whose ends sit in different rows wraps. It gives up its
    # waypoints and becomes one segment, routed round the boxes between its
    # ends instead of along every column on the way.
    links, chains = ctx["links"], ctx["chains"]
    wrapped = [not same(ch[0], ch[-1]) for ch in chains]
    live = [bool(e["node"]) or not wrapped[e["edge"]] for e in el]
    order = [[e for e in col if live[e]] for col in ctx["order"]]
    segs = [sg for sg in ctx["segs"] if not wrapped[sg[2]]]
    segs += [(ch[0], ch[-1], k, 0) for k, ch in enumerate(chains) if wrapped[k]]

    def sep(a, b):
        gap = GRAPH_GAP_Y if el[a]["node"] and el[b]["node"] else GRAPH_LANE
        return el[a]["h"] / 2.0 + el[b]["h"] / 2.0 + gap

    # Vertical: stack each column, then pull every element toward the mean of
    # its neighbours in the same row, a few sweeps each way. Waypoints pull
    # harder, so a long edge runs straight.
    cy = [0.0] * len(el)
    for col in order:
        y = 0.0
        for i, e in enumerate(col):
            if i:
                y += sep(col[i - 1], e)
            cy[e] = y
        for e in col:
            cy[e] -= y / 2.0
    pull = [[(x, 1.0 + (not el[e]["node"]) * 2.0 + (not el[x]["node"]) * 2.0)
             for x in preds[e] + succs[e] if live[x] and same(e, x)] for e in range(len(el))]
    for sweep in range(12):
        cols = range(len(order)) if sweep % 2 == 0 else range(len(order) - 1, -1, -1)
        for c in cols:
            col = order[c]
            if not col:
                continue
            want = []
            for e in col:
                weight = sum(w for _, w in pull[e])
                want.append(sum(w * cy[x] for x, w in pull[e]) / weight if weight else cy[e])
            placed = _graph_pack(want, [sep(col[i], col[i + 1]) for i in range(len(col) - 1)])
            for e, y in zip(col, placed):
                cy[e] = y

    band_h = []
    for cols in bands:
        members = [e for c in cols for e in order[c]]
        top = min(cy[e] - el[e]["h"] / 2.0 for e in members)
        for e in members:
            cy[e] -= top
        band_h.append(max(cy[e] + el[e]["h"] / 2.0 for e in members))

    # Which segment of each labelled edge should carry its label: the one
    # nearest the middle of the edge, preferring a gap inside a row.
    tags = [_graph_shown(_graph_tag(e)) for e in links]
    home = {}
    for k, chain in enumerate(chains):
        if not tags[k]:
            continue
        if wrapped[k]:
            home[k] = 0
            continue
        n = len(chain) - 1
        picks = sorted(range(n), key=lambda i: (abs(i - (n - 1) / 2.0), i))
        inside = [i for i in picks if same(chain[i], chain[i + 1])]
        home[k] = inside[0] if inside else picks[0]

    # Horizontal: column widths, then gaps wide enough for the labels homed
    # in them and the slopes and edge count crossing them.
    depth = len(order)
    col_w = [max([el[e]["w"] for e in order[c]] or [0.0]) or 24.0 for c in range(depth)]
    gap = [GRAPH_GAP_X] * depth
    count = [0] * depth
    for u, v, k, i in segs:
        if not same(u, v):
            continue
        c = lay[u]
        count[c] += 1
        gap[c] = max(gap[c], 40.0 + 0.2 * abs(cy[u] - cy[v]))
        if home.get(k) == i:
            gap[c] = max(gap[c], len(tags[k]) * GRAPH_CHAR + 30.0)
    for c in range(depth):
        gap[c] = max(gap[c], 48.0 + 7.0 * count[c]) + ctx.get("widen", {}).get(c, 0.0)

    # Which side a wrapping edge leaves and enters by. It leaves from the
    # bottom of its source, straight down into the channel, when its target
    # starts left of where the source ends (at or left of the source's
    # column, or under it) and no box sits below the source in its column;
    # otherwise from the right side. It enters a target with no box above it
    # in its row from the top, otherwise from the left. Every row starts at
    # the same x, so the columns' x before the lanes widen the gaps is enough
    # to tell left from right.
    draft_x = [0.0] * depth
    for cols in bands:
        x = 0.0
        for c in cols:
            draft_x[c] = x
            x += col_w[c] + gap[c]

    def span(e):
        x0 = draft_x[lay[e]] + (col_w[lay[e]] - el[e]["w"]) / 2.0
        return x0, x0 + el[e]["w"]

    def alone(e, below):
        col = order[lay[e]]
        i = col.index(e)
        return not any(el[x]["node"] for x in (col[i + 1:] if below else col[:i]))

    down, top_in = set(), set()
    for s, (u, v, _, _) in enumerate(segs):
        if same(u, v):
            continue
        if (span(v)[0] < span(u)[1] or band_of[lay[v]] - band_of[lay[u]] > 1) and alone(u, True):
            down.add(s)
        if alone(v, False):
            top_in.add(s)

    # Ports: the edges leaving one side of a box spread down that side in the
    # order of where they go, so they fan out instead of leaving as one line.
    # An edge wrapping to a later row by a side leaves at the bottom of that
    # side, toward the channel it goes down to, and arrives at the top, from
    # the channel it comes down from.
    out_y, in_y = {}, {}
    leaving = [[] for _ in el]
    arriving = [[] for _ in el]
    by_edge = [[] for _ in chains]
    for s, (u, v, k, _) in enumerate(segs):
        leaving[u].append(s)
        arriving[v].append(s)
        by_edge[k].append(s)
    for e in range(len(el)):
        if not el[e]["node"]:
            continue
        for side, ends in (("out", 1), ("in", 0)):
            mine = [s for s in (leaving[e] if side == "out" else arriving[e])
                    if s not in (down if side == "out" else top_in)]
            mine.sort(key=lambda s: (1 if same(segs[s][0], segs[s][1]) else 2 if side == "out" else 0,
                                     cy[segs[s][ends]], segs[s][2]))
            n = len(mine)
            room = max(el[e]["h"] - 20.0, 0.0)
            step = min(12.0, room / (n - 1)) if n > 1 else 0.0
            for j, s in enumerate(mine):
                (out_y if side == "out" else in_y)[s] = cy[e] + (j - (n - 1) / 2.0) * step
    for s, (u, v, _, _) in enumerate(segs):
        out_y.setdefault(s, cy[u] + (el[u]["h"] / 2.0 if s in down else 0.0))
        in_y.setdefault(s, cy[v] - (el[v]["h"] / 2.0 if s in top_in else 0.0))

    # Wrapping edges: straight down from the bottom of the source, or down a
    # lane in the gap beside it, to the channel under its row, along the
    # channel, and straight down into the top of the target, or down a lane
    # in the gap just left of it (in the left margin when the target opens
    # its row). Only an edge that skips a whole row also runs down the left
    # margin past it. The lanes in one gap nest so they do not cross each
    # other: the lowest port leaves nearest its column, the highest arrives
    # nearest.
    first = {cols[0] for cols in bands}
    drops, entries = {}, {}
    margin = [[] for _ in bands]
    passing = []
    for s, (u, v, _, _) in enumerate(segs):
        if same(u, v):
            continue
        if s not in down:
            drops.setdefault(lay[u], []).append(s)
        skips = band_of[lay[v]] - band_of[lay[u]] > 1
        if skips:
            passing.append(s)
        if s in top_in or (skips and lay[v] in first):
            continue
        if lay[v] in first:
            margin[band_of[lay[v]]].append(s)
        else:
            entries.setdefault(lay[v], []).append(s)
    for c in range(depth):
        n = len(drops.get(c, ())) + len(entries.get(c + 1, ()))
        if n and c != bands[band_of[c]][-1]:
            gap[c] = max(gap[c] + n * GRAPH_TRACK, 2 * GRAPH_LANE + (n - 1) * GRAPH_TRACK + 12.0)
    inner = max(len(m) for m in margin)
    left = inner + len(passing)
    lead = GRAPH_PAD + (GRAPH_LANE + (left - 1) * GRAPH_TRACK if left else 0.0)

    col_x = [0.0] * depth
    for cols in bands:
        x = lead
        for c in cols:
            col_x[c] = x
            x += col_w[c] + gap[c]

    box = []
    for i, e in enumerate(el):
        c = lay[i]
        box.append((col_x[c] + (col_w[c] - e["w"]) / 2.0, cy[i] - e["h"] / 2.0, e["w"], e["h"]))

    lane_x = {}
    for c, mine in drops.items():
        for j, s in enumerate(sorted(mine, key=lambda s: (-out_y[s], s))):
            lane_x[s, 0] = col_x[c] + col_w[c] + GRAPH_LANE + j * GRAPH_TRACK
    for c, mine in entries.items():
        for j, s in enumerate(sorted(mine, key=lambda s: (in_y[s], s))):
            lane_x[s, 2] = col_x[c] - GRAPH_LANE - j * GRAPH_TRACK
    for mine in margin:
        for j, s in enumerate(sorted(mine, key=lambda s: (in_y[s], s))):
            lane_x[s, 2] = lead - GRAPH_LANE - j * GRAPH_TRACK
    for j, s in enumerate(passing):
        lane_x[s, 1] = lead - GRAPH_LANE - (inner + j) * GRAPH_TRACK

    # Ports on a bottom or a top spread along it, each as near the way its
    # edge goes as the others allow, so a target under its source is reached
    # by one straight drop.
    def spread(ends, want, key):
        for e, mine in sorted(ends.items()):
            lo, hi = box[e][0] + 14.0, box[e][0] + box[e][2] - 14.0
            mine.sort(key=lambda s: (want(s), s))
            step = min(12.0, (hi - lo) / (len(mine) - 1)) if len(mine) > 1 else 0.0
            placed = _graph_pack([min(max(want(s), lo), hi) for s in mine], [step] * (len(mine) - 1))
            # Back inside the side, moving only the ports that stick out.
            for i in range(len(placed)):
                placed[i] = max(placed[i], lo + i * step, placed[i - 1] + step if i else lo)
            for i in range(len(placed) - 1, -1, -1):
                placed[i] = min(placed[i], hi - (len(placed) - 1 - i) * step,
                                placed[i + 1] - step if i + 1 < len(placed) else hi)
            for s, x in zip(mine, placed):
                lane_x[s, key] = x

    def centre(e):
        return box[e][0] + box[e][2] / 2.0

    bottoms, tops_ = {}, {}
    for s in sorted(down):
        bottoms.setdefault(segs[s][0], []).append(s)
    for s in sorted(top_in):
        tops_.setdefault(segs[s][1], []).append(s)
    spread(bottoms, lambda s: lane_x.get((s, 1), lane_x.get((s, 2), centre(segs[s][1]))), 0)
    spread(tops_, lambda s: lane_x.get((s, 1), lane_x[s, 0]), 2)

    # A line down into a row must not carry on the line of another edge
    # coming down into the same channel from the row above, as a top entry
    # under a drop out of the box above does: the two read as one line, the
    # upper box wired straight to the lower. A port that does moves along
    # its side of the box, to the nearest point clear of every such line
    # and of its neighbours on that side: an entry on the top first, else
    # the exit on the bottom. It moves a port a few px, too little to score
    # a wrap on, so drafts skip it.
    def unstack(e, s, key, ports, others):
        lo, hi = box[e][0] + 14.0, box[e][0] + box[e][2] - 14.0
        step = min(12.0, (hi - lo) / len(ports)) if ports else 0.0

        def ok(x):
            return (all(abs(x - o) >= GRAPH_TRACK for o in others)
                    and all(abs(x - lane_x[p, key]) >= step - 0.01 for p in ports))

        x0 = lane_x[s, key]
        if ok(x0):
            return
        for d in range(1, int(hi - lo) + 1):
            for x in (x0 - d, x0 + d):
                if lo <= x <= hi and ok(x):
                    lane_x[s, key] = x
                    return

    for r in [] if ctx.get("draft") else range(len(bands) - 1):
        into = [s for s, (u, v, _, _) in enumerate(segs)
                if not same(u, v) and band_of[lay[u]] == r and (s, 0) in lane_x]
        onto = [s for s, (u, v, _, _) in enumerate(segs)
                if not same(u, v) and band_of[lay[v]] == r + 1 and (s, 2) in lane_x]
        for s in onto:
            if s in top_in:
                v = segs[s][1]
                unstack(v, s, 2, [t for t in tops_[v] if t != s],
                        [lane_x[t, 0] for t in into if segs[t][2] != segs[s][2]])
        for s in into:
            if s in down:
                u = segs[s][0]
                unstack(u, s, 0, [t for t in bottoms[u] if t != s],
                        [lane_x[t, 2] for t in onto if segs[t][2] != segs[s][2]])
    runs = [[] for _ in bands]
    for s, (u, v, _, _) in enumerate(segs):
        if same(u, v):
            continue
        xs_ = [lane_x[s, p] for p in range(3) if (s, p) in lane_x]
        rows_ = [band_of[lay[u]], band_of[lay[v]] - 1][:len(xs_) - 1]
        for p, r in enumerate(rows_):
            runs[r].append(((s, p), xs_[p], xs_[p + 1]))

    tops, y = [], GRAPH_PAD
    track = {}
    for r, cols in enumerate(bands):
        tops.append(y)
        y += band_h[r]
        mine = _graph_channel(runs[r])
        n = len(mine)
        labelled = any(segs[key[0]][2] in home for key, _, _ in mine)
        step = GRAPH_LABEL_H + 6.0 if labelled else GRAPH_TRACK
        for j, (key, _, _) in enumerate(mine):
            track[key] = y + GRAPH_LANE + j * step
        y += 2 * GRAPH_LANE + (n - 1) * step if n else GRAPH_GAP_Y * 1.5
    for i in range(len(el)):
        x, by, w, h = box[i]
        box[i] = (x, by + tops[band_of[lay[i]]], w, h)
    for s in out_y:
        out_y[s] += tops[band_of[lay[segs[s][0]]]]
        in_y[s] += tops[band_of[lay[segs[s][1]]]]

    # Routes, in the direction of the flow; a flipped edge gets its arrow at
    # the start instead of the end.
    routes = []
    for k, chain in enumerate(chains):
        first, s = chain[0], by_edge[k][0]
        start = ((lane_x[s, 0] if s in down else box[first][0] + box[first][2]), out_y[s])
        ops, owner, pen = [], [], start
        for s in by_edge[k]:
            u, v, _, i = segs[s]
            cu, cv = lay[u], lay[v]
            y0, y1 = out_y[s], in_y[s]
            x_end = box[v][0] if el[v]["node"] else col_x[cv]
            here = []
            if same(u, v):
                right, left = col_x[cu] + col_w[cu], col_x[cv]
                if pen[0] < right - 0.05:
                    here.append(("L", (right, y0)))
                bow = (left - right) / 2.0
                if abs(y1 - y0) < 0.05:
                    here.append(("L", (left, y1)))
                else:
                    here.append(("C", (right + bow, y0), (left - bow, y1), (left, y1)))
                if x_end > left + 0.05:
                    here.append(("L", (x_end, y1)))
            else:
                pts, level = [pen], y0
                lanes = [lane_x[s, p] for p in range(3) if (s, p) in lane_x]
                for p, x in enumerate(lanes):
                    pts.append((x, level))
                    level = track[s, p] if p < len(lanes) - 1 else y1
                    pts.append((x, level))
                if s not in top_in:
                    pts.append((x_end, y1))
                here += _graph_round(_graph_tidy(pts))
            if not el[v]["node"]:
                here.append(("L", (col_x[cv] + col_w[cv], y1)))
            for op in here:
                ops.append(op)
                owner.append(i)
                pen = op[-1]
        routes.append({"start": start, "ops": ops, "owner": owner, "back": ctx["flip"][k]})

    # Labels: try spots along the homed segment first, then the rest of the
    # edge, and keep the first one clear of every box, every placed label and
    # every other line; failing that, the least crowded one.
    rects = box[:len(ctx["nodes"])]
    # Every line as short straight pieces, filed by the grid cells they touch.
    cell, grid = 32.0, {}
    for j, route in enumerate([] if ctx.get("draft") else routes):
        pts = _graph_sample(route["start"], route["ops"])
        for p, q in zip(pts, pts[1:]):
            for gx in range(int(min(p[0], q[0]) // cell), int(max(p[0], q[0]) // cell) + 1):
                for gy in range(int(min(p[1], q[1]) // cell), int(max(p[1], q[1]) // cell) + 1):
                    grid.setdefault((gx, gy), []).append((j, p, q))

    def lines_under(r, k):
        """How many other edges pass under the rectangle r."""
        hit = set()
        wide = (r[0] - 1.0, r[1] - 1.0, r[2] + 2.0, r[3] + 2.0)
        for gx in range(int(wide[0] // cell), int((wide[0] + wide[2]) // cell) + 1):
            for gy in range(int(wide[1] // cell), int((wide[1] + wide[3]) // cell) + 1):
                for j, p, q in grid.get((gx, gy), ()):
                    if j != k and j not in hit and _graph_crosses(p, q, wide):
                        hit.add(j)
        return len(hit)

    placed, crowded, stack, clash = [], {}, {}, 0
    for k, route in enumerate(routes):
        route["label"] = None
        if not tags[k] or ctx.get("draft"):
            continue
        lw = len(tags[k]) * GRAPH_CHAR + 10.0
        spots, pen = [], route["start"]
        for op, i in zip(route["ops"], route["owner"]):
            rank = (abs(i - home[k]), i)
            if op[0] == "C":
                for n, t in enumerate((0.5, 0.38, 0.62, 0.27, 0.73, 0.17, 0.83, 0.1, 0.9)):
                    spots.append((rank, 0, n, _graph_bezier(pen, op[1], op[2], op[3], t)))
            elif op[0] == "L" and abs(op[1][1] - pen[1]) < 0.05:
                lo, hi = sorted((pen[0], op[1][0]))
                if hi - lo >= lw + 8.0:
                    for n, f in enumerate((0.5, 0.3, 0.7)):
                        x = min(max(lo + (hi - lo) * f, lo + lw / 2.0 + 4.0), hi - lw / 2.0 - 4.0)
                        spots.append((rank, 1, n, (x, pen[1])))
                    # Up against either end, clear of the arrowhead, so labels
                    # on lines side by side can take turns.
                    if hi - lo >= lw + 24.0:
                        spots.append((rank, 1, 3, (lo + lw / 2.0 + 12.0, pen[1])))
                        spots.append((rank, 1, 4, (hi - lw / 2.0 - 12.0, pen[1])))
                else:
                    # A run too short for the label: it overhangs the run.
                    spots.append((rank, 2, 0, ((lo + hi) / 2.0, pen[1])))
            elif (op[0] == "L" and abs(op[1][0] - pen[0]) < 0.05
                  and abs(op[1][1] - pen[1]) >= GRAPH_LABEL_H + 8.0):
                # A wrapping edge's lane or drop: on it, or failing that beside
                # it, halfway down or a little above or below.
                for n, (dx, f) in enumerate(itertools.product(
                        (0.0, lw / 2.0 + 4.0, -lw / 2.0 - 4.0), (0.5, 0.3, 0.7))):
                    spots.append((rank, 3, n, (pen[0] + dx, pen[1] + (op[1][1] - pen[1]) * f)))
            pen = op[-1]
        spots.sort(key=lambda sp: sp[:3])
        best = None
        for n, (_, _, _, (x, y)) in enumerate(spots):
            r = (x - lw / 2.0, y - GRAPH_LABEL_H / 2.0, lw, GRAPH_LABEL_H)
            bad = 1000 * sum(1 for b in rects if _graph_hits(r, b, 3.0))
            bad += 1000 * sum(1 for p in placed if _graph_hits(r, p, 2.0))
            bad += 100 * lines_under(r, k)
            score = (bad, n)
            if best is None or score < best[0]:
                best = (score, r)
            if not bad:
                break
        if best is None:
            continue
        route["label"] = best[1]
        placed.append(best[1])
        # Even another edge's line under it counts: the halo would hide that
        # stretch of the line, which then looks broken.
        clash += best[0][0]
        if best[0][0]:
            seg = segs[by_edge[k][home[k]]]
            if same(seg[0], seg[1]):
                c = lay[seg[0]]
                crowded[c] = max(crowded.get(c, 0.0), lw / 4.0 + 8.0)
                # Labels on each other, as on edges side by side between the
                # same two boxes, need the room to stagger along the gap in
                # one go: as wide as all of them together.
                over = [j for j, p in enumerate(placed[:-1]) if _graph_hits(best[1], p, 2.0)]
                if over:
                    stack.setdefault(c, set()).update(over + [len(placed) - 1])
    for c, mine in stack.items():
        crowded[c] = max(crowded[c], sum(placed[j][2] for j in mine))

    kept = [b for b, ok in zip(box, live) if ok]
    xs = [b[0] + b[2] for b in kept] + list(lane_x.values())
    xs += [r["label"][0] + r["label"][2] for r in routes if r["label"]]
    ys = [b[1] + b[3] for b in kept] + [r["label"][1] + r["label"][3] for r in routes if r["label"]]
    ys += [op[-1][1] for r in routes for op in r["ops"]]
    lines = [_graph_sample(r["start"], r["ops"]) for r in routes]
    width = max(xs) + GRAPH_PAD
    # The view's hint sits over the bottom GRAPH_HINT px and the left
    # GRAPH_HINT_W px of the card's 780 x 380 view. When anything drawn would
    # reach that corner at the scale the drawing is fitted at, the foot grows:
    # the drawing is never shown bigger than the view's height allows, so a
    # foot of f under content h stays at least f * 380 / (h + f) px tall,
    # whatever the card's width, and that is solved for the hint's band.
    bottom = max(ys)
    foot = GRAPH_PAD_FOOT
    marks = [(b[0], b[1] + b[3]) for b in kept]
    marks += [(r["label"][0], r["label"][1] + r["label"][3]) for r in routes if r["label"]]
    marks += [p for pts in lines for p in pts]
    # The drawing sits centred in the card, so on any desktop card (561 to
    # 780px) it is fitted one of two ways. Fitted by height, on cards at or
    # above the width it exactly fills the view at, a narrower card only
    # moves it left: the narrowest such card is the worst. Fitted by width,
    # below that, it sits at the left edge and shrinks with the card, so a
    # mark (x, y) in the lower half of the drawing is in the hint on the
    # cards from where it drops into the band to where it moves right of
    # the hint, and that range is tested against those cards.
    height = bottom + foot
    tight = width * GRAPH_FIT[1] / height
    lo, hi = GRAPH_CARD_MIN, min(GRAPH_FIT[0], tight)
    card = min(max(tight, GRAPH_CARD_MIN), GRAPH_FIT[0])
    scale = min(card / width, GRAPH_FIT[1] / height)
    ox = (card - width * scale) / 2.0
    oy = (GRAPH_FIT[1] - height * scale) / 2.0
    hit = any(ox + x * scale < GRAPH_HINT_W and oy + y * scale > GRAPH_FIT[1] - GRAPH_HINT
              for x, y in marks)
    for x, y in ([] if hit or lo >= hi else marks):
        if y > height / 2.0:
            enters = (GRAPH_FIT[1] / 2.0 - GRAPH_HINT) * width / (y - height / 2.0)
            leaves = GRAPH_HINT_W * width / x if x > 0 else hi
            if max(enters, lo) < min(leaves, hi):
                hit = True
                break
    if hit:
        foot = max(GRAPH_PAD_FOOT, GRAPH_HINT * bottom / (GRAPH_FIT[1] - GRAPH_HINT))
    # How far each edge goes for the shortest way it could go clear of the
    # boxes, to score a wrap. Inside a row that is straight across the gaps
    # between its ends. A wrapping edge can leave by the bottom of its source
    # or a lane beside it, and arrive by the top of its target or a lane
    # beside it, whichever are free; the shortest such way goes straight down
    # and along the channels.
    detour = []
    for k, pts in enumerate(lines):
        a, b = box[chains[k][0]], box[chains[k][-1]]
        length = sum(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(pts, pts[1:]))
        if wrapped[k]:
            u, v = chains[k][0], chains[k][-1]
            ways_out = [(GRAPH_LANE, a[0] + a[2] + GRAPH_LANE, a[0] + a[2] + GRAPH_LANE, a[1] + a[3] / 2.0)]
            if alone(u, True):
                ways_out.append((0.0, a[0], a[0] + a[2], a[1] + a[3]))
            ways_in = [(GRAPH_LANE, b[0] - GRAPH_LANE, b[0] - GRAPH_LANE, b[1] + b[3] / 2.0)]
            if alone(v, False):
                ways_in.append((0.0, b[0], b[0] + b[2], b[1]))
            short = min(m + n + abs(y1 - y0) + max(0.0, x2 - x1, x0 - x3)
                        for m, x0, x1, y0 in ways_out for n, x2, x3, y1 in ways_in)
        else:
            short = math.hypot(max(0.0, b[0] - a[0] - a[2]),
                               max(0.0, b[1] - a[1] - a[3], a[1] - b[1] - b[3]))
        detour.append(length / short if short > 1.0 else 1.0)
    geo = {"box": {nid: box[i] for i, nid in enumerate(ctx["nodes"])},
           "routes": routes, "links": links, "wrapped": sum(wrapped), "detour": detour,
           "width": round(width, 2), "height": round(bottom + foot, 2)}
    # A label with no clear spot widens its gap and the row is laid out again,
    # a few times at most. A round that clears nothing is not worth the room
    # it takes, so the last one that did is kept.
    geo["clash"] = clash
    widen = ctx.get("widen", {})
    if crowded and ctx.get("rounds", 0) < 3:
        more = dict(widen)
        for c, extra in crowded.items():
            more[c] = more.get(c, 0.0) + extra
        again = _graph_geometry(dict(ctx, widen=more, rounds=ctx.get("rounds", 0) + 1), bands)
        if again["clash"] < clash:
            return again
    return geo


def _graph_path(route):
    d = ["M%.1f,%.1f" % route["start"]]
    for op in route["ops"]:
        if op[0] == "C":
            d.append("C%.1f,%.1f %.1f,%.1f %.1f,%.1f" % (op[1] + op[2] + op[3]))
        elif op[0] == "Q":
            d.append("Q%.1f,%.1f %.1f,%.1f" % (op[1] + op[2]))
        else:
            d.append("L%.1f,%.1f" % op[1])
    return " ".join(d)


def render_graph(block):
    nodes = [n for n in (block.get("nodes") or []) if n.get("id")]
    if not nodes:
        return '<p class="note">Graph block has no nodes.</p>'
    edges = block.get("edges") or []
    geo = _graph_layout(nodes, edges)
    width, height = geo["width"], geo["height"]

    groups, svg = {}, []
    svg.append('<defs><marker id="gtip" viewBox="0 0 8 8" refX="7" refY="4" '
               'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
               '<path d="M0,0 L8,4 L0,8 z" class="gtip"/></marker></defs>')

    # Every line first, then every label on its halo, then the boxes, so no
    # line is drawn over a label and nothing is drawn over a box.
    for route in geo["routes"]:
        svg.append('<path class="gedge" d="%s" %s="url(#gtip)"/>'
                   % (_graph_path(route), "marker-start" if route["back"] else "marker-end"))
    # A label cut short keeps its full text in a tooltip. In the expanded
    # view, where a diagram is read without a mouse, a tap on it shows the
    # whole text, drawn last so no box hides it.
    whole = []
    for route, e in zip(geo["routes"], geo["links"]):
        if route["label"]:
            x, y, w, h = route["label"]
            tag = _graph_tag(e)
            shown = _graph_shown(tag)
            tip = "<title>%s</title>" % esc(tag) if shown != tag else ""
            card = ('<rect class="gcard-bg" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="4"/>'
                    '<text class="gcard" x="%.1f" y="%.1f" text-anchor="middle">%s%s</text>'
                    % (x, y, w, h, x + w / 2.0, y + h / 2.0 + 3.8, tip, esc(shown)))
            if not tip:
                svg.append(card)
                continue
            svg.append('<g class="gcut" data-cut="%d">%s</g>' % (len(whole), card))
            fw = len(tag) * GRAPH_CHAR + 10.0
            fx = min(max(x + w / 2.0 - fw / 2.0, 0.0), max(width - fw, 0.0))
            whole.append('<g class="gfull" data-cut="%d"><rect class="gfull-bg" x="%.1f" y="%.1f" '
                         'width="%.1f" height="%.1f" rx="4"/><text class="gfull-text" x="%.1f" y="%.1f" '
                         'text-anchor="middle">%s</text></g>'
                         % (len(whole), fx, y, fw, h, fx + fw / 2.0, y + h / 2.0 + 3.8, esc(tag)))

    for node in nodes:
        x, y, w, h = geo["box"][node["id"]]
        p = {"x": x, "y": y, "w": w, "h": h}
        group = node.get("group")
        if group and group not in groups:
            groups[group] = len(groups) % GRAPH_GROUPS
        tint = " g-%d" % groups[group] if group else ""
        svg.append('<g class="gnode">')
        svg.append('<rect class="gbody" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="9"/>'
                   % (p["x"], p["y"], p["w"], p["h"]))
        # Top corners rounded, bottom square, so the header meets the row list flush.
        svg.append('<path class="ghead%s" d="M%.1f,%.1f a9,9 0 0 1 9,-9 h%.1f '
                   'a9,9 0 0 1 9,9 v%.1f h%.1f z"/>'
                   % (tint, p["x"], p["y"] + 9, p["w"] - 18, GRAPH_HEAD_H - 9, -p["w"]))
        svg.append('<rect class="gline" x="%.1f" y="%.1f" width="%.1f" height="1"/>'
                   % (p["x"], p["y"] + GRAPH_HEAD_H, p["w"]))
        svg.append('<text class="gtitle" x="%.1f" y="%.1f">%s</text>'
                   % (p["x"] + 12, p["y"] + 20, esc(node.get("title") or node["id"])))
        for i, row in enumerate(node.get("rows") or []):
            svg.append('<text class="grow" x="%.1f" y="%.1f">%s</text>'
                       % (p["x"] + 12,
                          p["y"] + GRAPH_HEAD_H + 14 + i * GRAPH_ROW_H,
                          esc(str(row))))
        svg.append('<rect class="gframe" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="9"/>'
                   % (p["x"], p["y"], p["w"], p["h"]))
        svg.append("</g>")
    svg += whole

    label = block.get("label") or "Diagram"
    legend = ""
    if groups:
        chips = "".join('<span class="gchip g-%d">%s</span>' % (i, esc(g))
                        for g, i in sorted(groups.items(), key=lambda kv: kv[1]))
        legend = '<div class="graph-legend">%s</div>' % chips

    body = (
        '<div class="graph-wrap" data-graph data-label="%s">'
        '<div class="graph-stage">'
        '<div class="graph-view">'
        '<svg data-gw="%.1f" data-gh="%.1f" viewBox="0 0 %.1f %.1f" '
        'preserveAspectRatio="xMidYMid meet" role="img" aria-label="%s">%s</svg>'
        "</div>"
        '<div class="graph-hint">Drag to pan, scroll to zoom, click to expand</div>'
        "</div>"
        '<div class="graph-tools">'
        '<button type="button" data-gfit class="ghost-tool">Fit</button>'
        '<button type="button" data-gopen class="ghost-tool">Expand</button>'
        "</div>"
        "%s</div>"
    ) % (esc(label), width, height, width, height, esc(label), "".join(svg), legend)

    return '<section class="card graph-card">%s%s</section>' % (
        card_head(block.get("label"), block.get("meta")), body)


GRAPH_CSS = """
  .graph-card { overflow: hidden; }
  .graph-wrap { position: relative; background: var(--sunken); }
  .graph-stage { position: relative; }
  .graph-view { height: 380px; overflow: hidden; cursor: grab; touch-action: none; }
  .graph-view.is-panning { cursor: grabbing; }
  .graph-view > svg { display: block; width: 100%; height: 100%; user-select: none; }
  .gbody { fill: var(--panel); }
  .gframe { fill: none; stroke: var(--border-strong); stroke-width: 1; }
  .gline { fill: var(--border); }
  .ghead { fill: var(--accent-soft); }
  .gtitle {
    fill: var(--text); font: 650 13px ui-sans-serif, -apple-system, "Segoe UI", Inter, Arial, sans-serif;
  }
  .grow {
    fill: var(--muted);
    font: 12px ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
  }
  .gedge { fill: none; stroke: var(--border-strong); stroke-width: 1.4; }
  .gtip { fill: var(--border-strong); }
  .gcard, .gfull-text {
    fill: var(--muted);
    font: 11px ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
  }
  .gcard-bg { fill: var(--sunken); }
  #graph-overlay .gcard-bg { fill: var(--bg); }
  .gfull { display: none; }
  #graph-overlay .gfull.is-open { display: inline; }
  #graph-overlay .gcut { cursor: pointer; }
  .gfull-bg { fill: var(--bg); stroke: var(--border); stroke-width: 1; }
  .g-0 { fill: var(--accent-soft); }
  .g-1 { fill: var(--ok-soft); }
  .g-2 { fill: var(--danger-soft); }
  .g-3 { fill: var(--sunken); }
  .g-4 { fill: var(--bg); }
  .g-5 { fill: var(--panel); }
  .graph-tools {
    position: absolute; right: 10px; top: 10px; display: flex; gap: 6px;
    opacity: 0; transition: opacity .14s ease;
  }
  .graph-wrap:hover .graph-tools, .graph-tools:focus-within { opacity: 1; }
  .graph-tools button { font-size: 12px; padding: 4px 10px; background: var(--panel); }
  .graph-hint {
    position: absolute; left: 14px; bottom: 10px; pointer-events: none;
    font-size: 11.5px; color: var(--faint);
  }
  .graph-legend {
    display: flex; flex-wrap: wrap; gap: 6px;
    padding: 9px 14px; border-top: 1px solid var(--border); background: var(--panel);
  }
  .gchip {
    font-size: 11.5px; color: var(--muted); border: 1px solid var(--border);
    border-radius: 20px; padding: 2px 10px;
  }
  .gchip.g-0 { background: var(--accent-soft); }
  .gchip.g-1 { background: var(--ok-soft); }
  .gchip.g-2 { background: var(--danger-soft); }
  .gchip.g-3 { background: var(--sunken); }
  .gchip.g-4 { background: var(--bg); }
  .gchip.g-5 { background: var(--panel); }
  #graph-overlay {
    position: fixed; inset: 0; z-index: 200; background: var(--bg);
    display: flex; flex-direction: column; animation: herald-rise .16s ease-out;
  }
  #graph-overlay .obar {
    display: flex; align-items: center; gap: 12px;
    padding: 11px 16px; border-bottom: 1px solid var(--border); background: var(--panel);
  }
  #graph-overlay .obar .label {
    font-size: 12px; font-weight: 600; letter-spacing: .06em;
    text-transform: uppercase; color: var(--muted);
  }
  #graph-overlay .obar .spacer { flex: 1; }
  #graph-overlay .graph-view { flex: 1; height: auto; }
  @media (max-width: 600px) {
    .graph-view { height: 300px; }
    .graph-hint { display: none; }
  }
"""

GRAPH_JS = """
(function () {
  function ready(fn) {
    if (document.readyState !== 'loading') { fn(); }
    else { document.addEventListener('DOMContentLoaded', fn); }
  }

  // Pan and zoom by rewriting the viewBox. preserveAspectRatio does the
  // initial fit for free, so "fit" is just a reset to the content box.
  function wire(view, onExpand) {
    var svg = view.querySelector('svg');
    if (!svg) { return; }
    var W = parseFloat(svg.getAttribute('data-gw'));
    var H = parseFloat(svg.getAttribute('data-gh'));
    var vb = { x: 0, y: 0, w: W, h: H };

    function apply() {
      svg.setAttribute('viewBox', vb.x + ' ' + vb.y + ' ' + vb.w + ' ' + vb.h);
    }
    function fit() { vb = { x: 0, y: 0, w: W, h: H }; apply(); }

    // With xMidYMid meet the drawing is letterboxed inside the element, so
    // client pixels map to user units through the fitted scale plus that offset.
    function frame() {
      var r = view.getBoundingClientRect();
      var s = Math.min(r.width / vb.w, r.height / vb.h);
      return { r: r, s: s, ox: (r.width - vb.w * s) / 2, oy: (r.height - vb.h * s) / 2 };
    }

    view.addEventListener('wheel', function (e) {
      e.preventDefault();
      var f = frame();
      var ux = vb.x + (e.clientX - f.r.left - f.ox) / f.s;
      var uy = vb.y + (e.clientY - f.r.top - f.oy) / f.s;
      var k = e.deltaY > 0 ? 1.12 : 1 / 1.12;
      var w = Math.min(Math.max(vb.w * k, W / 14), W * 6);
      k = w / vb.w;
      vb.x = ux - (ux - vb.x) * k;
      vb.y = uy - (uy - vb.y) * k;
      vb.w = w; vb.h = vb.h * k;
      apply();
    }, { passive: false });

    var drag = null;
    view.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) { return; }
      drag = { x: e.clientX, y: e.clientY, moved: 0, s: frame().s };
      view.setPointerCapture(e.pointerId);
    });
    view.addEventListener('pointermove', function (e) {
      if (!drag) { return; }
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      if (drag.moved > 3) { view.classList.add('is-panning'); }
      vb.x -= dx / drag.s; vb.y -= dy / drag.s;
      drag.x = e.clientX; drag.y = e.clientY;
      apply();
    });
    view.addEventListener('pointerup', function (e) {
      if (!drag) { return; }
      var tap = drag.moved <= 3;
      drag = null;
      view.classList.remove('is-panning');
      try { view.releasePointerCapture(e.pointerId); } catch (err) {}
      if (tap && onExpand) { onExpand(); }
      else if (tap) { reveal(svg, e); }
    });
    view.addEventListener('pointercancel', function () {
      drag = null; view.classList.remove('is-panning');
    });

    return { fit: fit, svg: svg };
  }

  // In the expanded view a tap on a label cut short shows its whole text,
  // and any other tap hides it again.
  function reveal(svg, e) {
    var hit = document.elementFromPoint(e.clientX, e.clientY);
    var cut = hit && hit.closest ? hit.closest('.gcut') : null;
    var open = svg.querySelectorAll('.gfull.is-open');
    for (var i = 0; i < open.length; i++) { open[i].classList.remove('is-open'); }
    if (cut) {
      var full = svg.querySelector('.gfull[data-cut="' + cut.getAttribute('data-cut') + '"]');
      if (full) { full.classList.add('is-open'); }
    }
  }

  // The overlay gets a clone with its own state, so closing it leaves the
  // preview exactly where it was left.
  function expand(wrap) {
    if (document.getElementById('graph-overlay')) { return; }
    var ov = document.createElement('div');
    ov.id = 'graph-overlay';
    var bar = document.createElement('div');
    bar.className = 'obar';
    bar.innerHTML = '<span class="label"></span><span class="spacer"></span>'
      + '<button type="button" data-ofit>Fit</button>'
      + '<button type="button" data-oclose>Close</button>';
    bar.querySelector('.label').textContent = wrap.getAttribute('data-label') || 'Diagram';
    var host = document.createElement('div');
    host.className = 'graph-view';
    host.appendChild(wrap.querySelector('svg').cloneNode(true));
    ov.appendChild(bar); ov.appendChild(host);
    document.body.appendChild(ov);
    document.body.style.overflow = 'hidden';

    var api = wire(host, null);
    api.fit();

    function close() {
      ov.remove();
      document.body.style.overflow = '';
      document.removeEventListener('keydown', onKey);
    }
    function onKey(e) { if (e.key === 'Escape') { close(); } }
    document.addEventListener('keydown', onKey);
    bar.querySelector('[data-oclose]').addEventListener('click', close);
    bar.querySelector('[data-ofit]').addEventListener('click', api.fit);
  }

  ready(function () {
    var wraps = document.querySelectorAll('[data-graph]');
    for (var i = 0; i < wraps.length; i++) {
      (function (wrap) {
        var view = wrap.querySelector('.graph-view');
        var api = wire(view, function () { expand(wrap); });
        if (!api) { return; }
        wrap.querySelector('[data-gfit]').addEventListener('click', function (e) {
          e.stopPropagation(); api.fit();
        });
        wrap.querySelector('[data-gopen]').addEventListener('click', function (e) {
          e.stopPropagation(); expand(wrap);
        });
      }(wraps[i]));
    }
  });
})();
"""

# ---- what to do next ------------------------------------------------------
# A page's state banner, its Waiting on you card and a gated draft's "Do first"
# banner. Like the graph, the CSS reaches only the pages that use one of them.

ACTION_CSS = """
  :root {
    --warn: #8f5a00;
    --warn-soft: #fcf1d8;
    --info: #22609f;
    --info-soft: #e6eff9;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --warn: #e2b155;
      --warn-soft: #2d2513;
      --info: #7eaee6;
      --info-soft: #182434;
    }
  }
  /* ---- state banner: the Status fact, lifted to the top of its card ---- */
  .state {
    display: flex; align-items: baseline; gap: 12px;
    padding: 11px 16px; border-bottom: 1px solid var(--border);
    font-size: 14px; line-height: 1.5;
  }
  .state:last-child { border-bottom: 0; }
  .state-word {
    flex: none; font-size: 11.5px; font-weight: 700; letter-spacing: .08em;
    border-radius: 6px; padding: 2px 9px; color: var(--panel);
  }
  .state code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    font-size: .87em; background: var(--panel); border-radius: 5px; padding: 1px 5px;
  }
  .state a { color: inherit; }
  .st-blocked { background: var(--danger-soft); }
  .st-blocked .state-word { background: var(--danger); }
  .st-waiting { background: var(--sunken); color: var(--muted); }
  .st-waiting .state-word { background: var(--faint); }
  .st-ready { background: var(--ok-soft); }
  .st-ready .state-word { background: var(--ok); }

  /* ---- next steps: the send order, the first open step marked now ---- */
  .next-steps { border-color: var(--border-strong); }
  .ns-list { list-style: none; margin: 0; padding: 4px 0 6px; }
  .ns {
    position: relative; display: grid; grid-template-columns: 22px auto minmax(0, 1fr);
    column-gap: 10px; align-items: baseline;
    padding: 9px 16px 9px 13px; border-left: 3px solid transparent;
  }
  .ns + .ns { border-top: 1px solid var(--border); }
  .ns-num {
    font-size: 12px; font-weight: 650; color: var(--faint); text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .ns-pill {
    font-size: 10.5px; font-weight: 650; text-transform: uppercase; letter-spacing: .06em;
    border-radius: 999px; padding: 1px 8px; white-space: nowrap;
    background: var(--sunken); color: var(--faint); border: 1px solid var(--border);
  }
  .ns-you .ns-pill { background: var(--warn-soft); color: var(--warn); border-color: var(--warn); }
  .ns-wait .ns-pill { background: var(--sunken); color: var(--muted); }
  .ns-send .ns-pill { background: var(--info-soft); color: var(--info); border-color: var(--info); }
  .ns-done .ns-pill { background: var(--ok-soft); color: var(--ok); border-color: transparent; }
  .ns-body { min-width: 0; }
  .ns-title { font-weight: 550; }
  .ns-done .ns-title { color: var(--muted); font-weight: 450; text-decoration: line-through; }
  .ns-done .ns-num { color: var(--ok); }
  .ns .step-detail { color: var(--muted); font-size: 13.5px; margin-top: 3px; }
  .ns .step-detail p { margin: 0 0 6px; }
  .ns .step-detail > :last-child { margin-bottom: 0; }
  .ns code, .ns-extra code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    font-size: .87em; background: var(--sunken);
    border: 1px solid var(--border); border-radius: 5px; padding: 1px 5px;
  }
  .ns a { color: var(--accent); }
  .ns.is-now { background: var(--accent-soft); border-left-color: var(--accent); }
  .ns.is-now .ns-num { color: var(--accent); }
  .ns-now {
    margin-left: 8px; font-size: 10.5px; font-weight: 700; text-transform: uppercase;
    letter-spacing: .08em; color: var(--accent); white-space: nowrap;
  }
  .ns-now::before { content: "\\2190  "; }
  .ns-extra { padding: 4px 16px 12px; border-top: 1px solid var(--border); font-size: 14px; }
  .ns-extra p { margin: 8px 0 0; }

  /* ---- gated draft: what has to happen before it is sent ---- */
  .card.is-gated { border-color: var(--warn); }
  .gate {
    display: flex; align-items: baseline; gap: 10px;
    padding: 9px 16px; background: var(--warn-soft); color: var(--text);
    border-bottom: 1px solid var(--warn); font-size: 13.5px; line-height: 1.45;
  }
  .gate-word {
    flex: none; font-size: 11px; font-weight: 700; text-transform: uppercase;
    letter-spacing: .07em; color: var(--warn);
  }
  .gate code {
    font-family: ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, monospace;
    font-size: .87em; background: var(--panel); border-radius: 5px; padding: 1px 5px;
  }
  .gate-back {
    flex: none; margin-left: auto; font-size: 12px; font-weight: 600;
    color: var(--warn); white-space: nowrap;
  }
  .gate-back::before { content: "\\2191  "; }
  .ns a.ns-draft { color: var(--info); font-weight: 600; }
  button[data-gated]::after {
    content: "gated"; margin-left: 7px; vertical-align: 1px;
    font-size: 9.5px; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
    color: var(--warn); background: var(--warn-soft); border-radius: 999px; padding: 1px 6px;
  }
  /* the badge widens Copy, so the head stops wrapping and the meta gives way */
  .card.is-gated .card-head { flex-wrap: nowrap; }
  .card.is-gated button { flex: none; }
  .card.is-gated .card-head .label, .card.is-gated .card-head .meta {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  /* the label is what a [send] step names, so it never cuts; the meta does */
  .card.is-gated .card-head .label { flex-shrink: 0; }
  .card.is-gated .card-head .meta { flex-shrink: 1000; }
  @media (max-width: 600px) {
    /* too narrow to share: the label takes its own line, whole, and the
       meta goes (its title still holds it) */
    .card.is-gated .card-head { flex-wrap: wrap; }
    .card.is-gated .card-head .label { flex-basis: 100%; white-space: normal; }
    .card.is-gated .card-head .meta { display: none; }
    .state, .gate, .ns-extra { padding-left: 12px; padding-right: 12px; }
    .ns { padding-right: 12px; padding-left: 9px; grid-template-columns: 18px minmax(0, 1fr); }
    .ns-body { grid-column: 2; }
    .ns-pill { justify-self: start; }
  }
"""

ACTION_JS = """
(function () {
  /* A jump between Waiting on you and a draft scrolls there, as the timeline
     does, and leaves the location hash alone: #herald is the marker the tab
     group extension keys on. */
  document.addEventListener('click', function (e) {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) { return; }
    var a = e.target.closest && e.target.closest('a.ns-draft, a.gate-back');
    var el = a && document.getElementById(a.getAttribute('href').slice(1));
    if (!el) { return; }
    e.preventDefault();
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
})();
"""

# ---- prose fences and sent messages ----------------------------------------
# A ```text (or bare) fence holds prose, and a ```sent fence a message already
# sent: both read as a draft's box does, wrapped in its font, not as code.

FENCE_TAGS = ('<div class="code-block is-prose">', '<section class="card is-sent">')

FENCE_CSS = """
  .code-block.is-prose pre { white-space: pre-wrap; overflow-wrap: anywhere; overflow-x: visible; }
  .code-block.is-prose pre code, .sent-body {
    font-family: ui-sans-serif, -apple-system, "Segoe UI", Inter, Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 15px; line-height: 1.65;
  }
  /* ---- sent: a record of a message, read-only, neutral beside the drafts ---- */
  .card.is-sent { border-color: var(--border-strong); box-shadow: none; }
  .card.is-sent .card-head { background: var(--sunken); }
  .sent-badge {
    font-size: 10.5px; font-weight: 650; text-transform: uppercase; letter-spacing: .06em;
    color: var(--muted); background: var(--panel);
    border: 1px solid var(--border-strong); border-radius: 999px; padding: 1px 8px;
  }
  .sent-body {
    padding: 14px 16px 16px; color: var(--text);
    white-space: pre-wrap; overflow-wrap: anywhere;
  }
  @media (max-width: 600px) {
    .sent-body { padding-left: 12px; padding-right: 12px; }
  }
"""

NEXT_TAGS = ("you", "wait", "send", "done")
# "1. [send] reply to the client", "- [wait: supplier] answer": the item, then its tag.
NEXT_ITEM = re.compile(r"^( {0,3})(?:\d{1,9}[.)]|[-*+])[ \t]+(.*)$")
NEXT_TAG = re.compile(r"^\[(%s)(?:[ \t]*:[ \t]*([^\]]*?))?[ \t]*\][ \t]*(.*)$" % "|".join(NEXT_TAGS), re.I)
# A [send] step names its draft by label, in straight or curly quotes.
NEXT_QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')


def next_steps_items(text):
    """The Waiting on you list as [{tag, who, title, detail}], plus any Markdown
    around it. Steps are the list items at the list's own indent; a line
    indented under an item (a sub-list included), or straight after its text,
    belongs to that item."""
    items, extra, cur, prev, top = [], [], None, "", None
    for line in text.split("\n"):
        m = NEXT_ITEM.match(line)
        if m and top is None:
            top = len(m.group(1))
        if m and not (cur is not None and len(m.group(1)) > top):
            cur = {"first": m.group(2), "rest": []}
            items.append(cur)
        elif cur is not None and (not line.strip() or line[:1] in " \t" or prev.strip()):
            cur["rest"].append(line)
        else:
            cur = None
            extra.append(line)
        prev = line
    out = []
    for item in items:
        tag = NEXT_TAG.match(item["first"].strip())
        out.append({
            "tag": tag.group(1).lower() if tag else "",
            "who": (tag.group(2) or "").strip() if tag else "",
            "title": tag.group(3) if tag else item["first"].strip(),
            "detail": textwrap.dedent("\n".join(item["rest"])).strip("\n"),
        })
    return out, "\n".join(extra).strip()


# The card holds only the user's own manual work: a [send] or [wait] step, old
# notes included, is left out, since drafts and Status say those.
CARD_TAGS = ("you", "", "done")


def owed_steps(text):
    """next_steps_items, the steps the card shows."""
    items, extra = next_steps_items(text)
    return [it for it in items if it["tag"] in CARD_TAGS], extra


def send_target(title, labels):
    """Where a [send] step's title names a draft, as (start, end, label), or
    None. labels holds the squashed labels of the page's drafts. A quoted
    label wins; failing that, the longest label written out unquoted as a
    whole phrase, any case, the earliest of equal lengths. Code spans and
    links never count."""
    shut = [m.span() for m in markdown._CODE_SPAN.finditer(title)]
    shut += [m.span() for m in markdown._LINK.finditer(title)]

    def free(start, end):
        return not any(start < b and a < end for a, b in shut)

    for m in NEXT_QUOTED.finditer(title):
        want = squash_label(m.group(1) or m.group(2))
        if want in labels and free(*m.span()):
            return m.start(), m.end(), want
    # Longest label first, then the earliest in the title, so two labels of
    # one length never hang on set order. Only letters and digits bound the
    # phrase: an underscore around it is emphasis, not part of a word.
    hits = []
    for want in labels:
        words = want.split()
        if not words:
            continue
        phrase = r"(?<![^\W_])%s(?![^\W_])" % r"\s+".join(map(re.escape, words))
        m = next((m for m in re.finditer(phrase, title, re.I) if free(*m.span())), None)
        if m:
            hits.append((-len(want), m.start(), want, m.end()))
    if hits:
        _, start, want, end = min(hits)
        return start, end, want
    return None


def squash_label(label):
    return " ".join(str(label).split()).lower()


def step_title(it, anchors):
    """A step's title, the draft label it names a jump to that draft's card.
    The title renders as one piece, the label held back by a placeholder,
    so inline Markdown around it still pairs up."""
    hit = send_target(it["title"], anchors) if it["tag"] == "send" else None
    if not hit:
        return markdown.inline(it["title"])
    start, end, want = hit
    title = it["title"]
    out = markdown.inline(title[:start] + "\x01" + title[end:])
    return out.replace("\x01", '<a class="ns-draft" href="#%s">%s</a>' % (
        anchors[want], markdown.inline(title[start:end])), 1)


def render_next_steps(text, anchors=None, ident=None):
    """The Waiting on you card: the manual work owed before a draft goes
    out, numbered, a pill per tag (an untagged step is [you]), the first step
    not done marked now; [send] and [wait] steps are left out. anchors maps a draft label to its card's id, so an
    old [send] step that names it, quoted or written out whole, jumps there."""
    anchors = anchors or {}
    items, extra = owed_steps(text)
    now = next((i for i, it in enumerate(items) if it["tag"] != "done"), None)
    rows = []
    for i, it in enumerate(items):
        tag = it["tag"] or "you"
        label = "%s: %s" % (tag, it["who"]) if it["who"] else tag
        cls = "ns" + (" ns-%s" % tag if tag else "") + (" is-now" if i == now else "")
        pill = '<span class="ns-pill">%s</span>' % esc(label) if tag else "<span></span>"
        detail = ('<div class="step-detail">%s</div>' % markdown.render(it["detail"])
                  if it["detail"] else "")
        rows.append('<li class="%s" data-tag="%s"><span class="ns-num">%d</span>%s'
                    '<div class="ns-body"><span class="ns-title">%s</span>%s%s</div></li>'
                    % (cls, esc(label), i + 1, pill, step_title(it, anchors),
                       '<span class="ns-now">now</span>' if i == now else "", detail))
    done = sum(1 for it in items if it["tag"] == "done")
    count = '<span class="count">%d of %d done</span>' % (done, len(items)) if items else ""
    parts = ['<section class="card next-steps"%s aria-label="Waiting on you">'
             % (' id="%s"' % ident if ident else ""),
             card_head("Waiting on you", extras=count)]
    if rows:
        parts.append('<ol class="ns-list">%s</ol>' % "".join(rows))
    if extra:
        parts.append('<div class="ns-extra">%s</div>' % markdown.render(extra))
    parts.append("</section>")
    return "".join(parts)


RENDERERS = {"note": render_note, "doc": render_doc, "steps": render_steps,
             "facts": render_facts, "graph": render_graph, "stats": render_stats,
             "compare": render_compare, "media": render_media, "image": render_media,
             "video": render_media}


def build(payload, ver_url="", poll_ms=0, assets=None):
    """Render a JSON payload. `assets` resolves its images and videos."""
    with markdown.media(assets):
        return _build(payload, ver_url, poll_ms)


def _build(payload, ver_url, poll_ms):
    title = payload.get("title") or "Herald"
    blocks = payload.get("blocks") or []

    head = ['<header class="page">', "<h1>%s</h1>" % esc(title)]
    if payload.get("subtitle"):
        head.append("<p>%s</p>" % esc(payload["subtitle"]))
    head.append('<div class="stamp">%s</div>' % datetime.now().strftime("%a %d %b %Y, %H:%M"))
    head.append("</header>")

    rendered, drafts = [], 0
    for block in blocks:
        kind = (block.get("type") or "draft").lower()
        if kind in RENDERERS:
            rendered.append(RENDERERS[kind](block))
        else:
            drafts += 1
            rendered.append(render_draft(block, drafts))

    if not rendered:
        rendered.append('<p class="note">Nothing to review.</p>')

    footer = ('<footer class="page">Edit anything before you copy. '
              "<kbd>Ctrl</kbd>+<kbd>Enter</kbd> in a box copies it.</footer>") if drafts else ""

    # The canvas code is ~350 lines and most pages hold no diagram, so it is
    # emitted only when one is actually present.
    graphed = any((b.get("type") or "").lower() == "graph" for b in blocks)
    gated = any(b.get("gate") and (b.get("type") or "draft").lower() not in RENDERERS
                for b in blocks)

    return finish(title, head, rendered, footer,
                  (GRAPH_CSS if graphed else "") + (ACTION_CSS if gated else ""),
                  "<script>%s</script>" % GRAPH_JS if graphed else "",
                  ver_url, poll_ms)


def finish(title, head, rendered, footer, extra_css, extra_js, ver_url, poll_ms):
    # Markdown makes these wherever it lands, so the page they land on is
    # what asks for their styles. A tag never comes from escaped text.
    blocks = "\n".join(rendered)
    if any(tag in blocks for tag in FENCE_TAGS):
        extra_css += FENCE_CSS
    if any(tag in blocks for tag in MEDIA_TAGS):
        extra_css += MEDIA_CSS
    page = (PAGE.replace("__TITLE__", esc(title))
                .replace("__HEADER__", "\n".join(head))
                .replace("__BLOCKS__", blocks)
                .replace("__FOOTER__", footer)
                .replace("__EXTRA_CSS__", extra_css)
                .replace("__EXTRA_JS__", extra_js))

    # The version is a digest of the page as rendered, so an identical rerun
    # produces an identical token and an open window stays put instead of
    # flickering through a pointless reload.
    version = hashlib.sha1(page.encode("utf-8")).hexdigest()[:16]
    page = (page.replace("__VERSION__", version)
                .replace("__VERURL__", json.dumps(ver_url).replace("<", "\\u003c"))
                .replace("__POLLMS__", str(int(poll_ms))))
    return page, version


# ---- Markdown pages ---------------------------------------------------------
# Any Markdown file renders as a page, so the work lives in one place and the
# page is a view of it. Only this path carries the timeline: a JSON payload
# page has none.
#
#   # Garden shed rebuild               page title
#   **Status:** BLOCKED: ...            leading "**Key:** value" lines, a facts card;
#                                       a READY/BLOCKED/WAITING Status is its banner
#   ## Waiting on you                   "1. [you] ...": a card right under the facts
#                                       (the old "## Next steps" too)
#   ## 2026-09-29 Ordered the timber    dated section: id, timeline entry
#   ## Detail                           undated section, rendered as it is
#   ```draft label="To the supplier" meta="Email" note="..." gate="..."
#   literal text                        an editable draft card with Copy
#   ```

TICKET_KEY = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
# A title naming a ticket key ("ABC-123 Fix the login") links the key when
# this is set, to the tracker's browse URL the key is appended to.
TICKET_URL = os.environ.get("HERALD_TICKET_URL", "")
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
NOTE_FENCE = markdown._FENCE  # one fence rule, so a fence closes where it renders closed
# A draft fence is our own syntax, and its attributes are free text that may
# quote inline code, so it is matched before the CommonMark no-backtick rule.
# "draft" must end in whitespace or the line, as "sent" must.
DRAFT_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*(draft)(?=\s|$)(.*)$")
NOTE_HEADING = re.compile(r"^(#{1,2})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
AGENT_TAG = re.compile(r"\s*\(agent\)$", re.I)
NEXT_HEADING = re.compile(r"^\s*(?:waiting on you|next steps)\s*:?\s*$", re.I)
# "**Key:** value", "**Key**: value", "**Key** value"; with a colon, the value may be empty.
FACT_LINE = re.compile(r"^\*\*([^*]+?)(:?)\*\*(:?)(?:\s+(.*))?$")
# Ids the page's own scripts and styles use; a section slug never takes one.
RESERVED_IDS = ("herald-timeline", "herald-tip", "herald-banner", "graph-overlay", "gtip")
FENCE_ATTR = markdown.FENCE_ATTR
SENT_FENCE = markdown.SENT_FENCE  # a record, not a draft: it stays in the Markdown
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)

# The header's copy buttons draw an icon, not a word: two overlapping
# sheets, and a check that stands in for them once the copy lands.
COPY_ICON = (
    '<svg class="icon-copy" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="9" y="9" width="12" height="12" rx="2"/>'
    '<path d="M5 15H4.5A1.5 1.5 0 0 1 3 13.5v-9A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V5"/></svg>'
    '<svg class="icon-done" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>')

# The window width from which the timeline is a rail beside the column, as the
# CSS and the script below both spell it; a booklet page swaps in its own.
RAIL_QUERY = "(min-width: 1360px)"

TIMELINE_CSS = """
  /* ---- timeline ----
     Built in the browser from every element carrying data-date: a sticky,
     collapsible bar on narrow screens, a fixed rail beside the column on
     wide ones. Each day is one row of a two-column grid: a quiet date,
     written once, beside its events. One thin line runs between them with a
     small node per day; the accent marks only the section being read. */
  .note-sec + .note-sec, .note-sec + .card, .card + .note-sec { margin-top: 30px; }
  .stamp a { color: var(--accent); text-underline-offset: 2px; }
  /* Copy beside the title and the ticket key: quiet until hovered, and inline
     so it rides the text it copies without changing the header's height. */
  button.head-copy {
    display: inline-flex; padding: 3px; margin-left: 6px; vertical-align: middle;
    color: var(--faint); background: transparent; border-color: transparent; border-radius: 5px;
  }
  button.head-copy svg { width: 14px; height: 14px; }
  button.head-copy .icon-done, button.head-copy.copied .icon-copy { display: none; }
  button.head-copy.copied .icon-done { display: block; }
  .head-last { white-space: nowrap; }
  header.page h1 { overflow-wrap: anywhere; }
  .stamp button.head-copy { padding: 2px; margin: 0 2px 0 3px; vertical-align: -3px; }
  .stamp button.head-copy svg { width: 13px; height: 13px; }
  button.head-copy:hover { color: var(--accent); border-color: var(--border); }
  button.head-copy.copied { color: var(--ok); border-color: transparent; }
  /* The page's title and ticket link stay pinned while the detail scrolls.
     The negative margins cancel the padding, so nothing moves at rest; the
     narrow-screen bar sticks just below it, at the height the script measures. */
  header.page {
    position: sticky; top: 0; z-index: 40;
    margin: -12px -20px 17px; padding: 12px 20px 10px;
    background: var(--bg); border-bottom: 1px solid var(--border);
  }
  .wrap [id] { scroll-margin-top: calc(var(--herald-head, 0px) + 64px); }
  #herald-timeline {
    position: sticky; top: var(--herald-head, 0px); z-index: 50;
    margin: -8px -20px 22px; padding: 8px 20px;
    background: var(--bg); border-bottom: 1px solid var(--border);
  }
  #herald-timeline summary {
    display: flex; align-items: center; gap: 8px; cursor: pointer;
    list-style: none; font-size: 13px; padding: 3px 0; min-width: 0;
  }
  #herald-timeline summary::-webkit-details-marker { display: none; }
  #herald-timeline summary::before {
    content: "\\25B8"; color: var(--faint); font-size: 11px; transition: transform .12s ease;
  }
  #herald-timeline details[open] summary::before { transform: rotate(90deg); }
  #herald-timeline summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 6px; }
  #herald-timeline .tl-title {
    font-size: 11px; font-weight: 650; letter-spacing: .07em; text-transform: uppercase;
    color: var(--muted);
  }
  #herald-timeline .tl-count { flex: none; font-size: 11px; color: var(--faint); font-variant-numeric: tabular-nums; }
  #herald-timeline .tl-latest {
    color: var(--faint); font-size: 12.5px; min-width: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  #herald-timeline .tl-latest::before { content: "\\00b7"; margin-right: 8px; }
  #herald-timeline .tl-days {
    list-style: none; margin: 6px 0 4px; padding: 0 4px 0 0;
    max-height: 50vh; overflow-y: auto; overscroll-behavior: contain;
    scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent;
  }
  /* Date | line | events. The line is one 1px segment per day, joined into a
     single rule from the first day's node to the last event. */
  #herald-timeline .tl-day {
    position: relative; display: grid; grid-template-columns: 40px minmax(0, 1fr);
    column-gap: 15px; align-items: baseline;
  }
  #herald-timeline .tl-day:not(:last-child) { padding-bottom: 8px; }
  #herald-timeline .tl-day::before {
    content: ""; position: absolute; left: 47px; top: 0; bottom: 0;
    width: 1px; background: var(--border);
  }
  #herald-timeline .tl-day:first-child::before { top: 12px; }
  #herald-timeline .tl-day:last-child::before { bottom: 12px; }
  #herald-timeline .tl-day::after {
    content: ""; position: absolute; left: 45px; top: 10px;
    width: 5px; height: 5px; border-radius: 50%;
    background: var(--border-strong); box-shadow: 0 0 0 3px var(--bg);
  }
  #herald-timeline .tl-when {
    display: flex; flex-direction: column; text-align: right;
    font-size: 11.5px; line-height: 18px; color: var(--faint);
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }
  #herald-timeline .tl-when:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; border-radius: 4px; }
  #herald-timeline .tl-age { font-size: 11px; line-height: 14px; }
  /* The date's tooltip: the full date and time, one shared box. */
  #herald-timeline .tl-tip {
    position: fixed; z-index: 60; max-width: 300px; padding: 6px 10px;
    background: var(--panel); color: var(--text);
    border: 1px solid var(--border-strong); border-radius: 8px; box-shadow: var(--shadow);
    font-size: 12px; line-height: 1.5; white-space: pre-line; pointer-events: none;
    visibility: hidden;
  }
  #herald-timeline .tl-tip.is-shown { visibility: visible; }
  #herald-timeline .tl-events { list-style: none; margin: 0; padding: 0; }
  #herald-timeline .tl-event { position: relative; }
  #herald-timeline .tl-item {
    display: block; padding: 3px 8px;
    border-radius: 6px; color: var(--muted); text-decoration: none;
    font-size: 13px; line-height: 1.4;
    transition: background-color .12s ease, color .12s ease;
  }
  #herald-timeline .tl-label {
    display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
    overflow: hidden; overflow-wrap: anywhere;
  }
  #herald-timeline .tl-event.is-newest .tl-item,
  #herald-timeline .tl-item:hover { color: var(--text); }
  #herald-timeline .tl-item:hover { background: var(--panel); }
  #herald-timeline .tl-item:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  /* The one accent: a short bar over the line (and over a day's node) beside
     the section in view. */
  #herald-timeline .tl-event::before {
    content: ""; position: absolute; z-index: 1; left: -9px; top: 3px; bottom: 3px;
    width: 3px; border-radius: 2px; background: transparent;
    transition: background-color .15s ease;
  }
  #herald-timeline .tl-event.is-current::before { background: var(--accent); }
  #herald-timeline .tl-event.is-current .tl-item { color: var(--text); }
  .tl-flash { animation: tl-flash 1.8s ease-out; border-radius: 8px; }
  @keyframes tl-flash {
    0%, 35% { box-shadow: 0 0 0 4px var(--accent-soft), 0 0 0 5px var(--accent);
              background-color: var(--accent-soft); }
    100% { box-shadow: 0 0 0 4px transparent, 0 0 0 5px transparent; }
  }
  @media (min-width: 1360px) {
    .wrap [id] { scroll-margin-top: calc(var(--herald-head, 0px) + 24px); }
    #herald-timeline {
      /* Narrower just past the breakpoint, so its right edge keeps 20px. */
      position: fixed; top: 40px; left: calc(50% + 426px); width: min(260px, calc(50% - 446px));
      margin: 0; padding: 0; border: 0; background: transparent;
    }
    #herald-timeline summary { cursor: default; pointer-events: none; padding: 0 0 4px 63px; }
    #herald-timeline summary::before, #herald-timeline .tl-latest { display: none; }
    #herald-timeline .tl-days { max-height: calc(100vh - 116px); }
  }
  @media (max-width: 600px) {
    header.page, #herald-timeline { margin-left: -14px; margin-right: -14px; padding-left: 14px; padding-right: 14px; }
  }
  @media (prefers-reduced-motion: reduce) {
    #herald-timeline *, .tl-flash { transition: none; animation: none; }
  }
"""

TIMELINE_JS = """
(function () {
  /* Read from the DOM rather than from data baked into the script, so the
     timeline is always exactly the dated sections on the page. The location
     hash is never touched: #herald is the marker the tab group extension
     keys on. */
  var ISO = /^\\d{4}-\\d{2}-\\d{2}$/;
  var WIDE = window.matchMedia('(min-width: 1360px)');
  var DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  var MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                     'September', 'October', 'November', 'December'];
  var HHMM = /^\\d{2}:\\d{2}$/;
  var TIME_TEXT = /(?:\\bat\\s+)?\\bT?\\d{1,2}:\\d{2}(?::\\d{2})?(?:\\s*[ap]\\.?m\\b\\.?)?/i;

  function squash(t) { return (t || '').replace(/\\s+/g, ' ').trim(); }

  function local(iso) {
    var p = iso.split('-');
    return new Date(+p[0], p[1] - 1, +p[2]);
  }
  // "Mon 29 Sep", with the year only when it is not this one.
  function friendly(iso) {
    var d = local(iso);
    var s = DAYS[d.getDay()] + ' ' + d.getDate() + ' ' + MONTHS[d.getMonth()];
    return d.getFullYear() === new Date().getFullYear() ? s : s + ' ' + d.getFullYear();
  }
  // "29 Sep", for the rail's date column; the weekday is in its tooltip.
  function short(iso) {
    var d = local(iso);
    return d.getDate() + ' ' + MONTHS[d.getMonth()];
  }
  // "Tuesday, 29 September 2026", for the date's own tooltip.
  function full(iso) {
    var d = local(iso);
    return WEEKDAYS[d.getDay()] + ', ' + d.getDate() + ' ' + MONTH_NAMES[d.getMonth()] + ' ' + d.getFullYear();
  }
  function age(iso) {
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((today - local(iso)) / 86400000);
  }
  // "6 days ago": the same steps as relative(), spelled out.
  function ago(iso) {
    var n = age(iso);
    function count(k, unit) { return k + ' ' + unit + (k === 1 ? '' : 's'); }
    if (n === 0) { return 'today'; }
    if (n === 1) { return 'yesterday'; }
    if (n === -1) { return 'tomorrow'; }
    if (n < 0) { return 'in ' + count(-n, 'day'); }
    if (n < 14) { return count(n, 'day') + ' ago'; }
    if (n < 60) { return count(Math.round(n / 7), 'week') + ' ago'; }
    if (n < 365) { return count(Math.round(n / 30), 'month') + ' ago'; }
    return count(Math.round(n / 365), 'year') + ' ago';
  }
  // The date's tooltip: the full date, with the time its heading wrote (as
  // written, never converted or invented), and its age. A day whose
  // entries carry different times lists each "HH:MM label" on its own line.
  function dayTip(date, entries) {
    var timed = entries.filter(function (e) { return e.time; });
    var times = timed.map(function (e) { return e.time; }).filter(function (t, i, all) {
      return all.indexOf(t) === i;
    });
    if (!timed.length) { return full(date) + ' \\u00b7 ' + ago(date); }
    if (times.length === 1 && timed.length === entries.length) {
      return full(date) + ', ' + times[0] + ' \\u00b7 ' + ago(date);
    }
    return [full(date) + ' \\u00b7 ' + ago(date)].concat(timed.map(function (e) {
      // The label still says the time as the heading wrote it; said once here.
      var label = e.label.replace(TIME_TEXT, ' ').replace(/^[\\s,:]+|[\\s,:]+$/g, '');
      return e.time + ' ' + (squash(label) || e.label);
    })).join('\\n');
  }
  function relative(iso) {
    var n = age(iso);
    if (n === 0) { return 'today'; }
    if (n === 1) { return 'yesterday'; }
    if (n === -1) { return 'tomorrow'; }
    if (n < 0) { return 'in ' + (-n) + 'd'; }
    if (n < 14) { return n + 'd ago'; }
    if (n < 60) { return Math.round(n / 7) + 'w ago'; }
    if (n < 365) { return Math.round(n / 30) + 'mo ago'; }
    return Math.round(n / 365) + 'y ago';
  }

  var items = [];
  document.querySelectorAll('.wrap [data-date][id]').forEach(function (el) {
    var d = el.getAttribute('data-date');
    if (!ISO.test(d)) { return; }
    var t = el.getAttribute('data-time');
    items.push({ date: d, time: HHMM.test(t) ? t : '', label: squash(el.getAttribute('data-event')) || 'Update',
                 el: el });
  });
  if (!items.length) { return; }

  // Date first, then page order, so two events on one day read top to bottom.
  items.sort(function (a, b) {
    if (a.date !== b.date) { return a.date < b.date ? -1 : 1; }
    return (a.el.compareDocumentPosition(b.el) & 4) ? -1 : 1;
  });
  var newest = items[items.length - 1];

  var nav = document.createElement('nav');
  nav.id = 'herald-timeline';
  nav.setAttribute('aria-label', 'Timeline');
  var box = document.createElement('details');
  box.open = WIDE.matches;
  var sum = document.createElement('summary');
  sum.innerHTML = '<span class="tl-title">Timeline</span><span class="tl-count"></span>'
    + '<span class="tl-latest"></span>';
  sum.querySelector('.tl-count').textContent = String(items.length);
  sum.querySelector('.tl-count').setAttribute('aria-label', items.length + ' events');
  sum.querySelector('.tl-latest').textContent = 'Latest: ' + newest.label + ', ' + relative(newest.date);
  box.appendChild(sum);
  // On a wide window the rail is always open and its summary only a title:
  // out of the tab order, and no click or key can fold it.
  function railMode() { sum.tabIndex = WIDE.matches ? -1 : 0; }
  railMode();
  sum.addEventListener('click', function (e) { if (WIDE.matches) { e.preventDefault(); } });

  function flash(el) {
    el.classList.remove('tl-flash');
    void el.offsetWidth;
    el.classList.add('tl-flash');
    clearTimeout(el._tl);
    el._tl = setTimeout(function () { el.classList.remove('tl-flash'); }, 1900);
  }

  var list = document.createElement('ol');
  list.className = 'tl-days';
  var day = null, days = [];
  items.forEach(function (item) {
    if (!day || day.date !== item.date) {
      var dli = document.createElement('li');
      dli.className = 'tl-day';
      // The date once per day. Under it, only what the date alone does not
      // say: a year that is not this one, and how long ago the newest day was.
      // Hovering or focusing it shows the full date and time.
      var head = document.createElement('div');
      head.className = 'tl-when';
      head.tabIndex = 0;
      head.setAttribute('aria-describedby', 'herald-tip');
      var when = document.createElement('time');
      when.setAttribute('datetime', item.date);
      when.textContent = short(item.date);
      head.appendChild(when);
      var year = item.date.slice(0, 4);
      [year === String(new Date().getFullYear()) ? '' : year,
       item.date === newest.date ? relative(item.date) : ''].forEach(function (text) {
        if (!text) { return; }
        var note = document.createElement('span');
        note.className = 'tl-age';
        note.textContent = text;
        head.appendChild(note);
      });
      var events = document.createElement('ol');
      events.className = 'tl-events';
      dli.appendChild(head);
      dli.appendChild(events);
      list.appendChild(dli);
      day = { date: item.date, events: events, head: head, items: [] };
      days.push(day);
    }
    day.items.push(item);
    var li = document.createElement('li');
    li.className = 'tl-event' + (item === newest ? ' is-newest' : '');
    var row = document.createElement('a');
    row.className = 'tl-item';
    row.href = '#' + item.el.id;
    // The full label, however the rail clamps it, with the weekday and age.
    row.title = item.label + '\\n' + friendly(item.date) + ', ' + relative(item.date);
    var what = document.createElement('span');
    what.className = 'tl-label';
    what.textContent = item.label;
    row.appendChild(what);
    row.addEventListener('click', function (e) {
      e.preventDefault();
      if (!WIDE.matches) { box.open = false; }
      pinned = item;
      mark(item);
      item.el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      flash(item.el);
    });
    item.li = li;
    item.row = row;
    li.appendChild(row);
    day.events.appendChild(li);
  });
  box.appendChild(list);
  nav.appendChild(box);

  // One tooltip for every date, placed under the date it describes (above,
  // near the bottom of the window) and kept inside the window.
  var tip = document.createElement('div');
  tip.className = 'tl-tip';
  tip.id = 'herald-tip';
  tip.setAttribute('role', 'tooltip');
  nav.appendChild(tip);
  function showTip(head) {
    tip.textContent = head._tip;
    tip.classList.add('is-shown');
    var r = head.getBoundingClientRect();
    var top = r.bottom + 6;
    if (top + tip.offsetHeight > window.innerHeight - 8) { top = Math.max(8, r.top - 6 - tip.offsetHeight); }
    tip.style.top = top + 'px';
    tip.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 8 - tip.offsetWidth)) + 'px';
  }
  function hideTip() { tip.classList.remove('is-shown'); }
  days.forEach(function (d) {
    d.head._tip = dayTip(d.date, d.items);
    d.head.addEventListener('mouseenter', function () { showTip(d.head); });
    d.head.addEventListener('focus', function () { showTip(d.head); });
    d.head.addEventListener('mouseleave', function () {
      if (document.activeElement === d.head) { showTip(d.head); } else { hideTip(); }
    });
    d.head.addEventListener('blur', hideTip);
    d.head.addEventListener('keydown', function (e) { if (e.key === 'Escape') { hideTip(); } });
  });
  list.addEventListener('scroll', hideTip, { passive: true });
  window.addEventListener('scroll', hideTip, { passive: true });

  // Scrollspy: the row of the dated section under the reading line is
  // highlighted. A click pins its row until the reader scrolls by hand, so
  // the smooth scroll does not flicker through the sections it passes.
  var current = null, pinned = null, queued = false;
  function mark(item) {
    if (item === current) { return; }
    if (current) { current.li.classList.remove('is-current'); current.row.removeAttribute('aria-current'); }
    current = item;
    if (!item) { return; }
    item.li.classList.add('is-current');
    item.row.setAttribute('aria-current', 'location');
    var top = item.li.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
    var view = list.clientHeight;
    if (view && (top < list.scrollTop || top + item.li.offsetHeight > list.scrollTop + view)) {
      list.scrollTop = top - view / 3;
    }
  }
  function spy() {
    queued = false;
    if (pinned) { mark(pinned); return; }
    // The line sits below whatever is pinned over the content: the header,
    // and on a narrow screen the bar stuck under it. It also sits below where
    // a clicked section lands, so that section is still the one being read.
    var cover = header ? header.getBoundingClientRect().bottom : 0;
    if (!WIDE.matches) { cover = Math.max(cover, nav.getBoundingClientRect().bottom); }
    var land = parseFloat(getComputedStyle(items[0].el).scrollMarginTop) || 0;
    var line = Math.max(Math.min(window.innerHeight * 0.3, 160), cover + 8, land + 8);
    var atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
    // The last dated section to start above the line, while any of it is
    // still showing below the cover; at the very bottom, the lowest one
    // showing. In the gap just after a section slides under the cover, the
    // next, but only when nothing else sits between them: in an undated
    // section, nothing.
    var hit = null, hitTop = -Infinity, lowest = null, lowTop = -Infinity;
    var passedBottom = -Infinity, next = null, nextTop = Infinity;
    items.forEach(function (item) {
      var r = item.el.getBoundingClientRect();
      if (r.top <= line) { passedBottom = Math.max(passedBottom, r.bottom); }
      if (r.bottom <= cover || r.top >= window.innerHeight) { return; }
      if (r.top <= line && r.top > hitTop) { hit = item; hitTop = r.top; }
      if (r.top > line && r.top < nextTop) { next = item; nextTop = r.top; }
      if (atEnd && r.top > lowTop) { lowest = item; lowTop = r.top; }
    });
    mark(lowest || hit || (nextTop - passedBottom <= 40 ? next : null));
  }
  function queue() { if (!queued) { queued = true; requestAnimationFrame(spy); } }
  function unpin() { if (pinned) { pinned = null; queue(); } }
  window.addEventListener('scroll', queue, { passive: true });
  window.addEventListener('resize', queue);
  // A key that scrolls the page unpins wherever focus is: after a click the
  // focus stays on the row, inside the nav.
  var SCROLL_KEYS = /^( |Spacebar|PageUp|PageDown|Home|End|ArrowUp|ArrowDown|Up|Down)$/;
  ['wheel', 'touchstart', 'mousedown', 'keydown'].forEach(function (type) {
    window.addEventListener(type, function (e) {
      if (!nav.contains(e.target) || (type === 'keydown' && SCROLL_KEYS.test(e.key))) { unpin(); }
    }, { passive: true });
  });

  // The page script has already restored the scroll position of a hot
  // reload; on a narrow screen the bar is in the flow, so hold the content
  // still by scrolling past whatever the bar pushed down.
  var wrap = document.querySelector('.wrap');
  var header = wrap.querySelector('header.page');
  var anchorEl = header ? header.nextElementSibling : wrap.firstElementChild;
  var before = anchorEl ? anchorEl.getBoundingClientRect().top : 0;
  if (header) { header.insertAdjacentElement('afterend', nav); }
  else { wrap.insertBefore(nav, wrap.firstChild); }
  // The pinned header's height, so the bar sticks below it and a section
  // scrolled to lands clear of it; a title that rewraps changes it.
  function headHeight() {
    if (header) { document.documentElement.style.setProperty('--herald-head', header.offsetHeight + 'px'); }
  }
  headHeight();
  window.addEventListener('resize', headHeight);
  if (anchorEl && window.scrollY > 0) {
    window.scrollBy(0, anchorEl.getBoundingClientRect().top - before);
  }
  spy();

  if (WIDE.addEventListener) {
    WIDE.addEventListener('change', function () {
      if (WIDE.matches) { box.open = true; }
      railMode();
      queue();
    });
  }
  box.addEventListener('toggle', queue);
})();
"""


def warn(msg):
    print("herald: %s" % msg, file=sys.stderr)


def _strip_comments(md):
    """Drop HTML comments outside code fences: notes templates carry them as
    guidance for the writer, and markdown.py would print them as text."""
    out, chunk, fence = [], [], None

    def flush():
        if chunk:
            out.extend(HTML_COMMENT.sub("", "\n".join(chunk)).split("\n"))
            del chunk[:]

    for line in md.split("\n"):
        m = DRAFT_FENCE.match(line) or SENT_FENCE.match(line) or NOTE_FENCE.match(line)
        if fence is not None:
            out.append(line)
            if markdown._closes(line, fence):
                fence = None
        elif m:
            flush()
            fence = m.group(1)
            out.append(line)
        else:
            chunk.append(line)
    flush()
    return "\n".join(out)


def parse_notes(md):
    """Split Markdown notes into a title, leading facts, and sections.

    Each section is {heading, date, event, parts}; parts are ("md", text) and
    ("draft", attrs, body) in source order. Text before the first "##" is
    section zero with heading None.
    """
    heading, meta, facts, sections = _parse_notes(md)
    return heading or meta.get("title") or None, facts, sections


def _parse_notes(md):
    """parse_notes, with the "# " title as written (None without one) and
    the frontmatter as a dict kept apart: (heading, meta, facts, sections)."""
    md = md.replace("\r\n", "\n")
    # YAML frontmatter is the file's own metadata, not page content: dropped,
    # but its title stands in when there is no "# " heading.
    front, meta = FRONTMATTER.match(md), {}
    if front:
        for line in front.group(1).split("\n"):
            key, sep, value = line.partition(":")
            if sep:
                meta[key.strip().lower()] = value.strip().strip("\"'")
        md = md[front.end():]
    lines = _strip_comments(md).split("\n")
    title, facts = None, []
    sections = [{"heading": None, "date": None, "event": None, "parts": []}]
    buf, fence = [], None

    def flush():
        text = "\n".join(buf).strip("\n")
        if text.strip():
            sections[-1]["parts"].append(("md", text))
        del buf[:]

    for line in lines:
        if fence is not None:
            if markdown._closes(line, fence["mark"]):
                if fence["kind"] == "draft":
                    sections[-1]["parts"].append(("draft", fence["attrs"], "\n".join(fence["body"])))
                else:
                    buf.append(line)
                fence = None
            elif fence["kind"] == "draft":
                fence["body"].append(line)
            else:
                buf.append(line)
            continue

        m = DRAFT_FENCE.match(line) or SENT_FENCE.match(line) or NOTE_FENCE.match(line)
        if m:
            if m.group(2) == "draft":
                flush()
                fence = {"kind": "draft", "mark": m.group(1), "body": [],
                         "attrs": dict(FENCE_ATTR.findall(m.group(3)))}
            else:
                fence = {"kind": "code", "mark": m.group(1)}
                buf.append(line)
            continue

        head = NOTE_HEADING.match(line)
        if len(sections) == 1:
            ahead = not sections[0]["parts"] and not "\n".join(buf).strip()
            if title is None and head and len(head.group(1)) == 1 and ahead:
                title = head.group(2)
                continue
            fact = FACT_LINE.match(line.strip())
            if fact and ahead and (fact.group(4) or fact.group(2) or fact.group(3)):
                facts.append([fact.group(1).strip(), (fact.group(4) or "").strip()])
                continue

        if head and len(head.group(1)) == 2:
            flush()
            heading = head.group(2)
            date, event = heading_date(heading)
            sections.append({"heading": heading, "date": date, "event": event, "parts": []})
            continue
        buf.append(line)

    if fence is not None:
        warn("an unclosed %s fence runs to the end of the notes" % fence["kind"])
        if fence["kind"] == "draft":
            sections[-1]["parts"].append(("draft", fence["attrs"], "\n".join(fence["body"])))
    flush()
    return title, meta, facts, sections


def heading_date(heading):
    """(date, event) for a heading that names its day, first or last, by the
    rule --extract uses; else (None, None). The event is what the timeline
    shows: the heading as plain text, without the date or a closing "(agent)"."""
    text = markdown.plain(heading)
    date = extract.event_date(text)
    if not date:
        return None, None
    return date, AGENT_TAG.sub("", extract.without_date(text, date))


def heading_time(heading, date):
    """"18:19" for a heading whose date is followed by a time, "2026-09-30
    18:19" or "2026-09-30 6:19 PM", else None. The time is as written in the
    notes, never converted, and never invented when there is none."""
    m = re.search(r"(?<![\d-])%s(?:T|,?[ \t]+(?:at[ \t]+)?)(\d{1,2}):(\d{2})(?::\d{2})?"
                  r"(?:[ \t]*([ap])\.?m\b\.?)?(?![\d:])" % re.escape(date),
                  markdown.plain(heading), re.I)
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if minute > 59 or (half and not 1 <= hour <= 12) or hour > 23:
        return None
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return "%02d:%02d" % (hour, minute)


def order_problems(sections):
    """What is out of order among the dated sections, oldest first being the
    rule: a list of messages, empty when the order is right. Undated sections
    are not checked. A time compares only against a time on the same day."""
    dated = [(i, sec["date"], heading_time(sec["heading"], sec["date"]), sec)
             for i, sec in enumerate(sections) if sec["date"]]

    def older(a, b):
        return a[1] < b[1] or (a[1] == b[1] and a[2] and b[2] and a[2] < b[2])

    # Each section is compared with the newest seen so far, not its neighbour,
    # so an untimed section cannot hide a time order broken around it.
    problems, seen = [], None
    for d in dated:
        if seen and older(d, seen):
            problems.append("## %s comes after ## %s, which is newer"
                            % (d[3]["heading"], seen[3]["heading"]))
        elif not (seen and seen[1] == d[1] and seen[2] and not d[2]):
            seen = d
    if not dated:
        return problems
    newest = max(dated, key=lambda d: (d[1], d[2] or ""))
    if any(p[0] == "draft" for p in newest[3]["parts"]):
        for d in dated:
            sent = any(SENT_FENCE.match(line) for p in d[3]["parts"] if p[0] == "md"
                       for line in p[1].split("\n"))
            if d[0] > newest[0] and sent and older(d, newest):
                problems.append("a sent fence in ## %s comes after the draft in ## %s, "
                                "the newest section" % (d[3]["heading"], newest[3]["heading"]))
    return problems


def slug(text, limit=48):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return s[:limit].rstrip("-")


def unique_id(base, used):
    candidate, n = base, 1
    while candidate in used:
        n += 1
        candidate = "%s-%d" % (base, n)
    used.add(candidate)
    return candidate


def build_notes(md, name="", ver_url="", poll_ms=0, assets=None, nav=None, links=None):
    """Render a page from Markdown notes, with a timeline of its dated
    sections. `assets` resolves its images and videos. In a booklet, `nav`
    is the sidebar listing its files (book_nav) and `links` resolves links
    to the other files in it; without them the page is a page of its own."""
    with markdown.media(assets), markdown.links(links):
        return _build_notes(md, name, ver_url, poll_ms, nav)


def _build_notes(md, name, ver_url, poll_ms, nav=None):
    title, facts, sections = parse_notes(md)
    title = title or name or "Herald"
    key = TICKET_KEY.search(title) if TICKET_URL else None

    # Quick copies of the title and the ticket link, for pasting elsewhere.
    # The title's last word holds on to its button, so a full line wraps the
    # two together rather than leaving the button alone on a line of its own.
    # A last word too long for a phone's line (a URL, a path) is left free to
    # break inside itself instead, or it would push the header off screen.
    copy_btn = ('<button class="head-copy" data-copy data-raw="%s" title="%s" aria-label="%s" '
                'type="button">' + COPY_ICON + '</button>')
    lead, gap, last = title.rpartition(" ")
    glue = '<span class="head-last">%s%s</span>' if len(last) <= 24 else "%s%s"
    head = ['<header class="page">']
    if nav is not None:
        head.insert(0, nav)
    head += ["<h1>%s%s%s</h1>" % (esc(lead), gap, glue % (
        esc(last), copy_btn % (esc(title), "Copy the title", "Copy title")))]
    stamp = datetime.now().strftime("%a %d %b %Y, %H:%M")
    if key:
        url = TICKET_URL + key.group(1)
        stamp = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>%s, %s' % (
            esc(url), key.group(1), copy_btn % (esc(url), "Copy the ticket link", "Copy ticket link"),
            stamp)
    head.append('<div class="stamp">%s</div>' % stamp)
    head.append("</header>")

    rendered, drafts, gated, used = [], 0, False, set(RESERVED_IDS)
    if facts:
        rendered.append(render_facts({"items": facts}, states=True))

    # The first undated "## Waiting on you" (or the old "## Next steps")
    # leaves the flow and sits right under the facts, so the manual work owed
    # is the first thing on the page. With no step of the user's left in it, there
    # is no card, and no gate links back to one.
    nxt = next((sec for sec in sections[1:] if not sec["date"]
                and NEXT_HEADING.match(markdown.plain(sec["heading"]))), None)
    back, anchors = None, {}
    steps_md = ""
    if nxt is not None:
        steps_md = "\n\n".join(p[1] for p in nxt["parts"] if p[0] == "md")
    owed = owed_steps(steps_md)[0]
    if owed:
        back = unique_id("waiting-on-you", used)
        # A draft a [send] step names by label gets an anchor to jump to;
        # the first draft of that label, when two share one.
        named = {squash_label(p[1]["label"]) for sec in sections for p in sec["parts"]
                 if p[0] != "md" and p[1].get("label")}
        for it in owed:
            hit = send_target(it["title"], named) if it["tag"] == "send" else None
            if hit and hit[2] not in anchors:
                anchors[hit[2]] = unique_id(slug("draft " + hit[2]), used)
    linked = set()

    def parts_html(parts, lead=""):
        nonlocal drafts, gated
        out = []
        for part in parts:
            if part[0] == "md":
                out.append('<div class="doc doc-plain">%s</div>' % markdown.render(lead + part[1]))
                lead = ""
            else:
                drafts += 1
                attrs = part[1]
                gated = gated or bool(attrs.get("gate"))
                want = squash_label(attrs.get("label") or "")
                ident = anchors.get(want) if want not in linked else None
                linked.add(want)
                out.append(render_draft({"label": attrs.get("label"), "meta": attrs.get("meta"),
                                         "note": attrs.get("note"), "gate": attrs.get("gate"),
                                         "body": part[2]}, drafts, ident=ident, back=back))
        if lead:
            out.insert(0, '<div class="doc doc-plain">%s</div>' % markdown.render(lead))
        return out

    if nxt is not None:
        if owed:
            rendered.append(render_next_steps(steps_md, anchors, back))
        rendered.extend(parts_html([p for p in nxt["parts"] if p[0] != "md"]))

    rendered.extend(parts_html(sections[0]["parts"]))
    for n, sec in enumerate(sections[1:], 1):
        if sec is nxt:
            continue
        if sec["date"]:
            ident = unique_id(slug("%s %s" % (sec["date"], sec["event"])), used)
            attrs = ' id="%s" data-date="%s" data-event="%s"' % (
                ident, sec["date"], esc(sec["event"] or "Update"))
            time = heading_time(sec["heading"], sec["date"])
            if time:
                attrs += ' data-time="%s"' % time
        else:
            attrs = ' id="%s"' % unique_id(slug(sec["heading"]) or "s-%d" % n, used)
        inner = parts_html(sec["parts"], lead="## %s\n\n" % sec["heading"])
        rendered.append('<section class="note-sec"%s>\n%s\n</section>' % (attrs, "\n".join(inner)))

    if not rendered:
        rendered.append('<p class="note">Nothing in the notes yet.</p>')
    footer = ('<footer class="page">Edit anything before you copy. '
              "<kbd>Ctrl</kbd>+<kbd>Enter</kbd> in a box copies it.</footer>") if drafts else ""
    acting = (bool(owed) or gated
              or any(k.strip().lower() == "status" and STATE_VALUE.match(v) for k, v in facts))
    timeline_css, timeline_js = TIMELINE_CSS, TIMELINE_JS
    if nav is not None:
        # The sidebar takes the left of the window, so the rail moves out of
        # the column's way sooner: the same rail, at the booklet's breakpoint.
        timeline_css = timeline_css.replace(RAIL_QUERY, BOOK_RAIL_QUERY)
        timeline_js = timeline_js.replace(RAIL_QUERY, BOOK_RAIL_QUERY) + BOOK_NAV_JS
    return finish(title, head, rendered, footer,
                  timeline_css + (ACTION_CSS if acting else "")
                  + (BOOK_NAV_CSS if nav is not None else ""),
                  "<script>%s</script>" % (timeline_js + (ACTION_JS if nxt is not None else "")),
                  ver_url, poll_ms)


# ---- booklets ---------------------------------------------------------------
# Several Markdown files (or a folder of them) as one booklet: the booklet's
# own page of each file, the page that file renders to alone plus a sidebar
# listing every file in the booklet, newest first, and links to the other
# members pointing at this booklet's pages instead of the raw Markdown. The
# booklet's own page shows the newest file. A lone render of a member
# refreshes those pages too.

# Where the sidebar sits beside the column, and the rail beside both.
BOOK_SIDE_MIN = 900
BOOK_RAIL_QUERY = "(min-width: 1200px)"

BOOK_NAV_CSS = """
  /* ---- booklet sidebar ----
     Every file in the booklet, newest first, the one on this page marked.
     A fixed column on the left of a wide window (the timeline rail keeps the
     right); on a narrow one, a Contents toggle above the header, closed. */
  .book-nav { margin: -8px 0 22px; }
  button.book-toggle {
    display: flex; align-items: center; gap: 10px; width: 100%%;
    padding: 8px 12px; text-align: left; font-weight: 500;
    color: var(--text); background: var(--panel); border-color: var(--border); border-radius: 9px;
  }
  button.book-toggle:hover { color: var(--text); border-color: var(--border-strong); }
  button.book-toggle::after {
    content: "\\25BE"; margin-left: auto; color: var(--faint); font-size: 12px;
    transition: transform .12s ease;
  }
  .book-nav.is-open button.book-toggle::after { transform: rotate(180deg); }
  .book-toggle-k {
    flex: none; font-size: 11px; font-weight: 650; letter-spacing: .07em;
    text-transform: uppercase; color: var(--muted);
  }
  .book-toggle-cur { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .book-side {
    display: none; margin-top: 6px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    box-shadow: var(--shadow);
  }
  .book-nav.is-open .book-side { display: block; }
  .book-head { padding: 12px 16px 6px; }
  .book-name { font-size: 14px; font-weight: 650; letter-spacing: -.005em; overflow-wrap: anywhere; }
  .book-count { font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; }
  .book-list {
    position: relative; list-style: none; margin: 0; padding: 4px 8px 10px;
    max-height: 60vh; overflow-y: auto; overscroll-behavior: contain;
    scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent;
  }
  .book-list li + li { margin-top: 2px; }
  .book-link {
    position: relative; display: block; padding: 6px 10px 7px 12px; border-radius: 7px;
    color: var(--muted); text-decoration: none;
    transition: background-color .12s ease, color .12s ease;
  }
  .book-link:hover { background: var(--sunken); color: var(--text); }
  .book-link:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .book-link[aria-current="page"] { background: var(--accent-soft); color: var(--text); }
  .book-link[aria-current="page"]::before {
    content: ""; position: absolute; left: 3px; top: 8px; bottom: 8px;
    width: 3px; border-radius: 2px; background: var(--accent);
  }
  .book-title {
    display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
    font-size: 13.5px; font-weight: 550; line-height: 1.4; overflow-wrap: anywhere;
  }
  .book-date {
    display: block; margin-top: 1px; font-size: 11.5px; line-height: 1.4; color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .book-date.from-mtime { color: var(--faint); }
  @media (min-width: %(side)dpx) {
    body { padding-left: 256px; }
    /* Centred in the room beside the sidebar, but never flush to it: once
       that room is short, the column keeps a gutter on its left. */
    .wrap { margin-left: max(28px, calc((100%% - 820px) / 2)); }
    .book-nav { margin: 0; }
    button.book-toggle { display: none; }
    .book-side, .book-nav.is-open .book-side {
      position: fixed; z-index: 30; top: 0; bottom: 0; left: 0; width: 256px;
      display: flex; flex-direction: column; margin: 0;
      background: var(--sunken); border: 0; border-right: 1px solid var(--border);
      border-radius: 0; box-shadow: none;
    }
    .book-head { flex: none; padding: 40px 20px 12px; }
    .book-list { flex: 1 1 auto; max-height: none; padding: 0 10px 28px; }
  }
  %(rail)s {
    /* Sidebar, column, rail: the column centred between the two, the rail
       just right of it, or against the window's edge when the column has
       shrunk to fit. */
    body:has(#herald-timeline) { padding-right: 272px; }
    #herald-timeline { left: min(calc(50%% + 418px), calc(100%% - 256px)); width: 236px; }
  }
  @media (prefers-reduced-motion: reduce) {
    .book-link, button.book-toggle::after { transition: none; }
  }
""" % {"side": BOOK_SIDE_MIN, "rail": "@media " + BOOK_RAIL_QUERY}

BOOK_NAV_JS = """
(function () {
  /* The sidebar: on a narrow window the toggle opens and closes it; wherever
     it shows, the file on this page is scrolled into view in its list. */
  var nav = document.querySelector('.book-nav');
  if (!nav) { return; }
  var toggle = nav.querySelector('.book-toggle');
  var list = nav.querySelector('.book-list');
  var here = list.querySelector('[aria-current]');
  function reveal() {
    if (!here || !list.clientHeight) { return; }
    var top = here.offsetTop, view = list.clientHeight;
    if (top < list.scrollTop || top + here.offsetHeight > list.scrollTop + view) {
      list.scrollTop = Math.max(0, top - view / 3);
    }
  }
  function setOpen(open) {
    nav.classList.toggle('is-open', open);
    toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) { reveal(); }
  }
  toggle.addEventListener('click', function () { setOpen(!nav.classList.contains('is-open')); });
  nav.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && nav.classList.contains('is-open')) { setOpen(false); toggle.focus(); }
  });
  var SIDE = window.matchMedia('(min-width: %dpx)');
  if (SIDE.addEventListener) { SIDE.addEventListener('change', reveal); }
  reveal();

  /* The booklet's own page shows its newest file, but never turns into
     another file under a reader: when its marker says it now shows another
     one, this tab goes to the page of the file it was showing, at the same
     place, and that page's sidebar has the new order. With a draft edited,
     the page still offers the reload first, and taking it goes there too.
     When that file has left the booklet (the marker lists the pages it
     holds), there is no page of it to go to: this one reloads instead. */
  var FOLLOW = 'herald:follow:';
  try {
    // Arrived from the booklet's own page: its place, once laid out. A
    // fresh page restores a reload's place before its layout is done.
    var at = sessionStorage.getItem(FOLLOW + HERALD.verUrl);
    if (at !== null) {
      sessionStorage.removeItem(FOLLOW + HERALD.verUrl);
      var land = function () { window.scrollTo(0, parseInt(at, 10) || 0); };
      land();
      window.addEventListener('load', land);
    }
  } catch (e) { /* storage blocked: the page opens at its top */ }
  var shows = nav.getAttribute('data-shows');
  var reload = window.heraldVersion;
  if (!shows || !reload) { return; }
  function away() {
    try {
      sessionStorage.setItem(FOLLOW + nav.getAttribute('data-shows-ver'), String(window.scrollY));
    } catch (e) { /* storage blocked: the page opens at its top */ }
    location.replace(shows + location.hash);
  }
  window.heraldVersion = function (v, now, holds) {
    if (!v || v === HERALD.version || !now || now === shows
        || (holds && holds.indexOf(shows) < 0)) { reload(v); return; }
    if (document.querySelector('.card.is-edited') === null) { away(); return; }
    reload(v);
    var banner = document.getElementById('herald-banner');
    if (banner && !banner.hasAttribute('data-away')) {
      banner.setAttribute('data-away', '');
      banner.addEventListener('click', function (e) {
        var go = e.target.closest('button');
        if (go && !go.classList.contains('ghost')) { e.stopPropagation(); away(); }
      }, true);
    }
  };
})();
""" % BOOK_SIDE_MIN

MD_EXTS = (".md", ".markdown")
# A line that opens with a block-level HTML tag ("<details>", "<div>"), any
# closing tag ("</div>") or a comment: markup, not prose. A prose line that
# opens with an inline tag ("<b>Status:</b> shipped") is prose: its tags go,
# its words stay.
BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|"
    "details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    "h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
    "optgroup|option|p|param|pre|script|search|section|style|summary|table|tbody|td|"
    "textarea|tfoot|th|thead|title|tr|track|ul")
HTML_LINE = re.compile(r"<!--|</[A-Za-z]|<(?:%s)(?:\s|/?>|$)" % BLOCK_TAGS, re.IGNORECASE)
# Only HTML's own inline tags go: "Press <Enter>" or "HashMap<String>" is
# prose, shown as written on the file's own page, so it stays. So is a tag
# name no later closing tag closes ("<Button>", "List<A>", "Press <b> to
# bold"), and a closing tag with nothing open to close: one that has none of
# its own (VOID_TAGS) goes unpaired, as does a comment.
INLINE_TAGS = (
    "a|abbr|acronym|audio|b|bdi|bdo|big|br|button|canvas|cite|code|data|del|dfn|em|embed|"
    "font|i|img|input|ins|kbd|label|mark|meter|object|picture|progress|q|rp|rt|ruby|s|samp|"
    "select|small|source|span|strike|strong|sub|sup|svg|time|tt|u|var|video|wbr")
INLINE_TAG = re.compile(r"<!--.*?-->|</?(%s)(?:\s[^<>]*)?/?>" % INLINE_TAGS, re.IGNORECASE)
VOID_TAGS = ("br", "wbr", "img", "input", "embed", "source")
# A line break reads as a space between the words either side of it.
BREAK_TAGS = ("br", "wbr")
# A member page's channel is its booklet's, this, then the file's own name and
# hash: each booklet has its own copy of each file's page.
MEMBER_SEP = "--"


def summary_line(sections):
    """The first line of the first paragraph, as plain text: not a heading,
    list, table, quote, rule, picture, raw HTML or anything inside a fence."""
    for sec in sections:
        for part in sec["parts"]:
            if part[0] != "md":
                continue
            fence = None
            for line in part[1].split("\n"):
                if fence is not None:
                    if markdown._closes(line, fence):
                        fence = None
                    continue
                m = SENT_FENCE.match(line) or NOTE_FENCE.match(line)
                if m:
                    fence = m.group(1)
                    continue
                text = line.strip()
                if (not text or text.startswith(("|", ">")) or markdown._HEADING.match(text)
                        or markdown._LI.match(line) or markdown._HR.match(line)
                        or markdown._IMAGE.fullmatch(text) or HTML_LINE.match(text)):
                    continue
                text = strip_tags(text).strip()
                if not text:
                    continue
                # Every link reads as its words here, whatever its target.
                text = markdown._IMAGE.sub(lambda m: m.group(1), text)
                return markdown.plain(markdown._LINK.sub(
                    lambda m: m.group(1) or m.group(2), text)).strip()
    return ""


def strip_tags(text):
    """A line without its inline HTML tags and comments, outside `code`: a
    non-void tag only when a later closing tag of its name closes it, the
    nearest open one first, so "List<A> and <a>link</a>" keeps its "<A>"."""
    prose, code, last = [], [], 0
    for m in markdown._CODE_SPAN.finditer(text):
        prose.append(text[last:m.start()])
        code.append(m.group(0))
        last = m.end()
    prose.append(text[last:])
    tags = [(i, m) for i, part in enumerate(prose) for m in INLINE_TAG.finditer(part)]
    paired, opened = set(), {}
    for i, m in tags:
        name = (m.group(1) or "").lower()
        if not name or name in VOID_TAGS:
            continue
        if not m.group(0).startswith("</"):
            opened.setdefault(name, []).append((i, m.start()))
        elif opened.get(name):
            paired.update((opened[name].pop(), (i, m.start())))

    def drop(i, m):
        name = (m.group(1) or "").lower()
        if name in BREAK_TAGS:
            return " "
        if not name or name in VOID_TAGS or (i, m.start()) in paired:
            return ""
        return m.group(0)
    prose = [re.sub(" {2,}", " ", INLINE_TAG.sub(lambda m: drop(i, m), part))
             for i, part in enumerate(prose)]
    return "".join(p + c for p, c in zip(prose, code + [""]))


def booklet_entry(path, md):
    """What the sidebar says of one file: {path, title, summary, date,
    time, mtime}. The date is the "# " heading's, else the newest dated
    section's (a living file's latest entry, whichever way its sections run),
    else the frontmatter's, else the file's modified time (mtime is then
    True)."""
    with contextlib.redirect_stderr(io.StringIO()):
        heading, meta, _, sections = _parse_notes(md)
    title = heading or meta.get("title") or os.path.splitext(os.path.basename(path))[0]
    date = heading and heading_date(heading)[0]
    when = date and heading_time(heading, date)
    if not date:
        dated = [(sec["date"], heading_time(sec["heading"], sec["date"]) or "")
                 for sec in sections[1:] if sec["date"]]
        if dated:
            date, when = max(dated)
            when = when or None
    if not date and meta.get("date"):
        date = extract.event_date(meta["date"])
        when = date and heading_time(meta["date"], date)
    mtime = not date
    if mtime:
        stamp = datetime.fromtimestamp(os.path.getmtime(path))
        date, when = stamp.strftime("%Y-%m-%d"), stamp.strftime("%H:%M")
    return {"path": path, "title": markdown.plain(title).strip(), "summary": summary_line(sections),
            "date": date, "time": when, "mtime": mtime}


def booklet_order(entries):
    """Newest first; a time breaks a tie on the same day, then the path."""
    entries = sorted(entries, key=lambda e: e["path"])
    return sorted(entries, key=lambda e: (e["date"], e["time"] or ""), reverse=True)


def book_nav(title, entries, current, shows=None):
    """The sidebar on every page of a booklet: the booklet's title, then one
    link per entry, in the order given, to entry["href"]: its title, its date
    beneath, its summary as the link's tooltip. The entry for `current`, the
    file this page shows, is marked as the page. On a narrow window it folds
    into a Contents toggle naming that file. `shows`, on the booklet's own
    page, is (that file's page, its marker) as hrefs."""
    count = len(entries)
    shown = next((e["title"] for e in entries if e["path"] == current), "")
    rows = []
    for e in entries:
        rows.append(
            '<li><a class="book-link" href="%s"%s%s><span class="book-title">%s</span>'
            '<span class="book-date%s" title="%s">%s</span></a></li>' % (
                esc(e["href"]), ' title="%s"' % esc(e["summary"]) if e["summary"] else "",
                ' aria-current="page"' if e["path"] == current else "", esc(e["title"]),
                " from-mtime" if e["mtime"] else "",
                "file modified" if e["mtime"] else "dated in the file", esc(e["date"])))
    return ('<nav class="book-nav" aria-label="Booklet"%s>'
            '<button class="book-toggle" type="button" aria-expanded="false">'
            '<span class="book-toggle-k">Contents</span><span class="book-toggle-cur">%s</span>'
            '</button><div class="book-side"><div class="book-head">'
            '<div class="book-name">%s</div><div class="book-count">%d %s</div></div>'
            '<ol class="book-list">%s</ol></div></nav>' % (
                ' data-shows="%s" data-shows-ver="%s"' % tuple(map(esc, shows)) if shows else "",
                esc(shown), esc(title), count, "file" if count == 1 else "files", "".join(rows)))


POLL_MS = 1500
CHANNEL_TTL_DAYS = 14


def default_channel():
    """One channel per agent session, derived automatically.

    Parallel sessions must not share a channel: they would overwrite each
    other's page and hot-reload each other's window. Taking the id from the
    environment means that separation holds even when the caller passes no
    --channel at all.
    """
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    safe = re.sub(r"[^A-Za-z0-9]", "", sid)[:8]
    return "s-" + safe if safe else "session"


def md_channel(path):
    """One channel per Markdown file, keyed by its absolute path: one file is
    one page and one tab, whichever session renders it."""
    path = os.path.realpath(path)
    stem = slug(os.path.splitext(os.path.basename(path))[0], 32) or "notes"
    return "md-%s-%s" % (stem, hashlib.sha1(path.encode("utf-8")).hexdigest()[:8])


def book_channel(paths, folder=None, recursive=False):
    """One channel per booklet, keyed by its folder (and whether it reaches
    into subfolders), else by the sorted set of its files' absolute paths:
    the same booklet is the same page and the same tab."""
    if folder is not None:
        key = "dir:" + os.path.realpath(folder) + (":recursive" if recursive else "")
    else:
        key = "\n".join(sorted(paths))
    return "book-%s-%s" % (slug(booklet_folder_name(paths, folder), 32) or "booklet",
                           hashlib.sha1(key.encode("utf-8")).hexdigest()[:8])


def member_channel(book, path):
    """A file's page in one booklet: under that booklet's channel, so the
    same file in two booklets is two pages, each with its own way back."""
    return book + MEMBER_SEP + md_channel(path)[len("md-"):]


def booklet_folder_name(paths, folder=None):
    """The name of the folder the booklet is, or that its files share."""
    if folder is None:
        folder = os.path.commonpath(paths)
        if folder in paths:
            folder = os.path.dirname(folder)
    return os.path.basename(os.path.realpath(folder))


def booklet_files(args, recursive=False):
    """The Markdown files a booklet holds, as absolute real paths in the
    order named: a folder stands for the files in it (and in its subfolders,
    with `recursive`). Exits on a file it cannot take. Returns (paths, the
    ones a folder brought in rather than named)."""
    paths, from_folder = [], set()
    for arg in args:
        if os.path.isdir(arg):
            pattern = os.path.join(glob.escape(arg), "**", "*") if recursive else os.path.join(
                glob.escape(arg), "*")
            found = sorted(p for p in glob.glob(pattern, recursive=recursive)
                           if p.lower().endswith(MD_EXTS) and os.path.isfile(p))
            if not found:
                sys.exit("herald: no Markdown files in %s%s" % (arg, "" if recursive else
                                                                 " (--recursive reaches into its folders)"))
            paths.extend(found)
            from_folder.update(map(os.path.realpath, found))
        elif not arg.lower().endswith(MD_EXTS):
            sys.exit("herald: a booklet takes Markdown files and folders, not %s" % arg)
        elif not os.path.isfile(arg):
            sys.exit("herald: cannot read %s: No such file" % arg)
        else:
            paths.append(arg)
    seen, out = set(), []
    for p in map(os.path.realpath, paths):
        if p not in seen:
            seen.add(p)
            out.append(p)
    named = {os.path.realpath(a) for a in args if not os.path.isdir(a)}
    return out, from_folder - named


def channel_paths(channel):
    base = os.path.join(CACHE_DIR, channel)
    return base + ".html", base + ".ver.js", base + ".state.json"


def out_paths(out):
    """An --out page behaves like a channel: it hot-reloads and keeps one tab.

    Its marker and state sit in a hidden .herald/ folder beside it, so a
    tracked folder gains one directory to ignore rather than two stray files
    per page. Without them every rewrite left the open tab stale and every
    --open launched another tab.
    """
    page = os.path.abspath(out)
    folder, name = os.path.split(page)
    stem = name[:-5] if name.endswith(".html") else name
    side = os.path.join(folder, ".herald")
    return page, os.path.join(side, stem + ".ver.js"), os.path.join(side, stem + ".state.json")


def assets_folder(ver_path):
    """A page's copied images and videos, beside its version marker."""
    return ver_path[:-len(".ver.js")] + ".assets"


def read_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def write_state(path, state):
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
    except OSError:
        pass


def prune():
    cutoff = time.time() - CHANNEL_TTL_DAYS * 86400
    try:
        names = os.listdir(CACHE_DIR)
    except OSError:
        return

    def old(name):
        try:
            return os.path.getmtime(os.path.join(CACHE_DIR, name)) < cutoff
        except OSError:
            return False

    # A booklet's pages live and age out together, on its record: every
    # render of the booklet, and every lone render of a file in it, rewrites
    # the record, while a lone render may rewrite only one page (not even the
    # booklet's own), and no sidebar may link to a page already gone.
    keep, drop = set(), set()
    for name in names:
        if not name.endswith(".book.json"):
            continue
        channel = name[:-len(".book.json")]
        members = {member_channel(channel, p) for p in book_paths(os.path.join(CACHE_DIR, name))}
        if channel + ".html" in names and not old(name):
            keep |= members | {channel}
        else:
            drop |= members | {channel}

    # Channels: drop the whole set (page, marker, state, assets) once
    # untouched for a fortnight. A live window polls its own marker, so
    # anything this old has no reader left.
    channels = {name[:-len(".html")] for name in names if name.endswith(".html")} | drop
    for channel in sorted(channels):
        if channel in keep or not (channel in drop or old(channel + ".html")):
            continue
        page = os.path.join(CACHE_DIR, channel + ".html")
        for path in (page, page[:-5] + ".ver.js", page[:-5] + ".state.json",
                     page[:-5] + ".book.json"):
            try:
                os.remove(path)
            except OSError:
                pass
        shutil.rmtree(page[:-5] + ".assets", ignore_errors=True)


# ---- the browser ------------------------------------------------------------
# Two platforms, one behaviour: the page opens as a tab carrying the #herald
# marker, a tab already showing it is found through the debug browser's
# DevTools HTTP endpoint (/json/list) and brought forward instead of opened
# again, and when that endpoint cannot be reached the state file is trusted.
#
# macOS: Microsoft Edge Dev on its debug profile only, started with the
# user's `edge-debug` launcher when its debug port (9222) does not answer, and
# handed each URL through that port, never by AppleScript. Else Microsoft Edge,
# else the system default. The system default browser is never changed: the
# app is named on every open. HERALD_BROWSER, then a reeve household's
# browser pick, then "browser" in config.json come before all of these.
#
# WSL: Windows Chrome, as chrome.exe, into the debug profile when the debug
# Chrome is listening on its port (9223), so agents can see the page.

MAC = sys.platform == "darwin"
WSL = not MAC and ("microsoft" in platform.release().lower() or bool(os.environ.get("WSL_DISTRO_NAME")))
DEBUG_PORT = os.environ.get("HERALD_DEBUG_PORT") or ("9223" if WSL else "9222")
MAC_BROWSERS = ("Microsoft Edge Dev", "Microsoft Edge")

# Chrome and Edge cannot put a tab in a group from the command line, so the
# page opens as a plain tab carrying this hash, and the extension in
# extension/ moves every tab that has it into the one "Herald Artifacts" group.
# The hash is inert to the page itself and survives its hot reload.
HERALD_MARKER = "#herald"
EXTENSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "extension")


def configured_browser():
    """The "browser" in config.json, or None. A missing file is normal; a
    file that is not valid JSON, or a browser that is not a name, is warned
    about and ignored."""
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    try:
        config = json.loads(text)
    except ValueError as e:
        warn("ignoring %s: not valid JSON (%s)" % (CONFIG_FILE, e))
        return None
    browser = config.get("browser") if isinstance(config, dict) else None
    if browser is None:
        return None
    if not isinstance(browser, str) or not browser.strip():
        warn('ignoring "browser" in %s: expected an app or command name' % CONFIG_FILE)
        return None
    return browser.strip()


# A reeve household keeps one browser pick per machine, for every tool on it:
# REEVE_BROWSER_FILE holds one line, the browser's absolute executable path,
# and exists only while a browser is picked. herald follows it ahead of its
# own config.json, which only a machine with no pick falls back to (one
# setting, not two that can disagree); HERALD_BROWSER still beats it for one
# run. On macOS the path, symlinks followed, maps to the .app bundle that holds
# it, opened by name as any other app (so an Edge Dev pick takes the debug
# profile route); elsewhere the path is the browser command. On WSL pages open
# in Windows, so only a Windows .exe pick is followed there.
REEVE_HOME = os.path.abspath(os.path.expanduser(os.environ.get("REEVE_HOME") or "~/.reeve"))
REEVE_BROWSER_FILE = os.path.join(REEVE_HOME, "config", "browser-chrome")


def mac_app_of(path):
    """The .app bundle holding an executable path (the outermost, so a
    helper inside an app maps to the app itself), or None."""
    parts = path.split("/")
    for i, part in enumerate(parts):
        if part.endswith(".app"):
            return "/".join(parts[:i + 1])
    return None


def reeve_browser():
    """The browser a reeve household picked, as resolve_browser names one (an
    app name on macOS, a command elsewhere), or None. No file is normal; a
    file that cannot be read, is empty, or names a path that is not absolute
    or not there is warned about and ignored."""
    try:
        with open(REEVE_BROWSER_FILE, encoding="utf-8") as fh:
            path = fh.read().strip()
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        warn("ignoring %s: could not read it (%s)" % (REEVE_BROWSER_FILE, e))
        return None
    problem = None
    if not path:
        problem = "it is empty"
    elif not os.path.isabs(path):
        problem = "%s is not an absolute path" % path
    elif not os.path.exists(path):
        problem = "%s does not exist" % path
    elif MAC:
        app = mac_app_of(os.path.realpath(path))
        if not app or not os.path.isdir(app):
            problem = "%s is not inside a .app bundle" % path
        else:
            return os.path.basename(app)[:-len(".app")]
    if problem:
        warn("ignoring %s: %s" % (REEVE_BROWSER_FILE, problem))
        return None
    return path


def same_browser(name, picked):
    """Whether a config.json "browser" names the browser picked: the same
    app name (macOS, any case), or a command that is the picked path."""
    if name.lower() == picked.lower():
        return True
    found = shutil.which(name) if not MAC else None
    return bool(found) and os.path.realpath(found) == os.path.realpath(picked)


WSL_SKIPPED_PICK = "the reeve browser pick (%s) is a Linux browser, skipped on WSL"


def resolve_browser():
    """(browser, why). browser is an app name on macOS and a command
    elsewhere; None means the platform default (on macOS the system default
    browser, on WSL Windows Chrome). HERALD_BROWSER, then the reeve pick, then
    config.json, then detection; each warning is said once per call."""
    if os.environ.get("HERALD_BROWSER"):
        return os.environ["HERALD_BROWSER"], "HERALD_BROWSER"
    picked = reeve_browser()
    configured = configured_browser()
    skipped = None
    if picked and WSL and not picked.lower().endswith(".exe"):
        # Skipped means no Linux browser at all: only a .exe counts as the
        # Windows browser, so a config.json command such as "firefox" and
        # find_chrome's Linux fallbacks are passed over here.
        skipped = picked
        unused = ""
        if configured and not is_exe(configured):
            unused = ' ("browser" (%s) in %s is not a Windows .exe, not used)' % (
                configured, CONFIG_FILE)
            configured = None
        windows = configured or fallback_chrome(WSL_SKIPPED_PICK % skipped)
        if windows:
            warn("reeve's pick is a Linux browser (%s); herald opens pages in Windows, using "
                 "%s%s" % (picked, windows, unused))
        else:
            warn("reeve's pick is a Linux browser (%s) and no Windows browser was found%s: "
                 "--open and render use wslview, else the Windows default browser "
                 "(cmd.exe /c start), else open nothing, never a Linux browser; --open-url "
                 "opens nothing" % (picked, unused))
        picked = None
    if picked:
        if configured and not same_browser(configured, picked):
            warn('ignoring "browser" (%s) in %s: the household browser pick (%s, in %s) '
                 'wins; change the pick with `reeve-browser choose <name>`'
                 % (configured, CONFIG_FILE, picked, REEVE_BROWSER_FILE))
        return picked, "the reeve browser pick in %s" % REEVE_BROWSER_FILE
    if configured:
        if skipped:
            return configured, "%s; %s" % (CONFIG_FILE, WSL_SKIPPED_PICK % skipped)
        return configured, CONFIG_FILE
    if MAC:
        for name in MAC_BROWSERS:
            for folder in ("/Applications", os.path.expanduser("~/Applications")):
                app = os.path.join(folder, name + ".app")
                if os.path.isdir(app):
                    return name, "%s is installed" % app
        return None, "neither %s is installed" % " nor ".join(MAC_BROWSERS)
    if skipped:
        return None, WSL_SKIPPED_PICK % skipped
    return None, "no HERALD_BROWSER, config browser or reeve browser pick set"


CHROME_PATHS = (
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
)


def find_chrome():
    for candidate in CHROME_PATHS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    for pattern in ("/mnt/c/Users/*/AppData/Local/Google/Chrome/Application/chrome.exe",):
        for candidate in sorted(glob.glob(pattern)):
            if os.access(candidate, os.X_OK):
                return candidate
    for name in ("chrome.exe", "google-chrome", "google-chrome-stable", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def is_exe(browser):
    """Whether a browser command is a Windows .exe (the WSL side of it)."""
    return browser.lower().endswith(".exe")


def fallback_chrome(why):
    """find_chrome for a route resolve_browser gave no browser: after a
    Linux pick was skipped on WSL, only a Windows .exe, never its Linux
    fallbacks (google-chrome, chromium on PATH), else None."""
    found = find_chrome()
    if found and why.endswith("skipped on WSL") and not is_exe(found):
        return None
    return found


def file_url(path):
    """A URL the browser can open, including from the Windows side of WSL."""
    path = os.path.abspath(path)
    if shutil.which("wslpath"):
        try:
            win = subprocess.run(["wslpath", "-w", path], check=True,
                                 capture_output=True, text=True).stdout.strip()
            if win:
                return "file:" + urllib.parse.quote(win.replace("\\", "/"), safe="/:")
        except (subprocess.CalledProcessError, OSError):
            pass
    return "file://" + urllib.parse.quote(path, safe="/:")


def windows_env(name):
    """A Windows environment variable, read through cmd.exe from WSL, or ""."""
    if not shutil.which("cmd.exe"):
        return ""
    try:
        # cwd on the Windows side, or cmd.exe warns about a UNC working directory.
        value = subprocess.run(["cmd.exe", "/c", "echo", "%" + name + "%"], cwd="/mnt/c",
                               stdin=subprocess.DEVNULL, check=True, capture_output=True,
                               text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    return "" if "%" in value else value


# On WSL, when the dedicated debug Chrome is running, open pages there so
# agents can see them. A bare chrome.exe call always lands in the everyday
# profile; passing that instance's --user-data-dir hands the URL to the
# running debug instance instead. Its folder is HERALD_PROFILE_DIR, else
# %USERPROFILE%\ChromeDebug. Detected by asking the debug Chrome itself for
# its pages (debug_targets); failing that, by a listener on its debug port via
# Windows-side netstat (WSL cannot see Windows loopback), tried twice since
# cmd.exe starts slowly under memory pressure. stdin is /dev/null so cmd.exe
# cannot eat a caller's input. Landing in the everyday profile is said on
# stderr, never silent.
PROFILE_DIR = os.environ.get("HERALD_PROFILE_DIR", "")


def debug_profile_dir():
    if PROFILE_DIR:
        return PROFILE_DIR
    home = windows_env("USERPROFILE")
    return home + "\\ChromeDebug" if home else ""


def debug_profile_args():
    if not (shutil.which("cmd.exe") or shutil.which("curl.exe")):
        return []  # not WSL or Windows: the Windows profile path means nothing here
    folder = debug_profile_dir()
    if not folder:
        return []
    args = ["--user-data-dir=" + folder]
    if debug_targets() is not None:
        return args
    if not shutil.which("cmd.exe"):
        return []
    failure = None
    for timeout in (5, 10):
        try:
            out = subprocess.run(["cmd.exe", "/c", "netstat -ano -p TCP"],
                                 stdin=subprocess.DEVNULL, capture_output=True,
                                 text=True, timeout=timeout, cwd="/mnt/c").stdout
        except (OSError, subprocess.SubprocessError) as e:
            failure = e
            continue
        needle = "127.0.0.1:%s " % DEBUG_PORT
        if any(needle in line and "LISTENING" in line for line in out.splitlines()):
            return args
        print("herald: warning: the debug Chrome is not listening on port %s, so this "
              "page opens outside the debug profile, in the everyday Chrome."
              % DEBUG_PORT, file=sys.stderr)
        return []
    print("herald: warning: could not tell whether the debug Chrome is running (DevTools "
          "on port %s unreachable, netstat probe failed twice: %s), so this page opens "
          "outside the debug profile, in the everyday Chrome."
          % (DEBUG_PORT, type(failure).__name__), file=sys.stderr)
    return []


def _decoded(body):
    try:
        return json.loads(body)
    except ValueError:
        return body


def devtools(path, ok=lambda value: value is not None, timeout=0.5):
    """GET a DevTools HTTP endpoint on the debug port: its JSON (or its text
    when it is not JSON) when `ok` accepts it, else None. Direct first; on
    WSL, failing that, through Windows' own curl.exe, since the port listens
    on Windows loopback only and something else may answer on WSL's own."""
    url = "http://127.0.0.1:%s%s" % (DEBUG_PORT, path)
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # Exception, not OSError: a non-HTTP listener on the port raises
        # http.client errors that are not OSError subclasses.
        with direct.open(url, timeout=timeout) as resp:
            value = _decoded(resp.read().decode("utf-8"))
        if ok(value):
            return value
    except Exception:
        pass
    curl = shutil.which("curl.exe")
    if not curl:
        return None
    try:
        body = subprocess.run([curl, "-s", "-m", "2", url], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=3, cwd="/mnt/c").stdout
    except (OSError, subprocess.SubprocessError):
        return None
    value = _decoded(body) if body else None
    return value if ok(value) else None


def debug_targets():
    """The debug browser's tabs, or None when it cannot be reached."""
    return devtools("/json/list", lambda value: isinstance(value, list))


def url_key(url):
    """A file URL reduced to what names the file: no #herald marker, no query."""
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme.lower(), parts.netloc.lower(), urllib.parse.unquote(parts.path))


def find_tab(targets, path):
    """The debug browser's tab showing this page, or None."""
    want = url_key(file_url(path))
    return next((t for t in targets if isinstance(t, dict) and t.get("type") == "page"
                 and url_key(t.get("url", "")) == want), None)


def find_book_tab(targets, page_path):
    """The debug browser's tab for a booklet: the one showing its own page,
    else one showing any of its member pages (the reader followed a sidebar
    link in the same tab). None when neither is open."""
    tab = find_tab(targets, page_path)
    if tab is not None:
        return tab
    # Its member pages by the files it records, not by name: a page whose
    # channel merely starts with this booklet's is not one of them.
    folder, name = os.path.split(page_path)
    channel = name[:-len(".html")]
    for path in book_paths(page_path[:-len(".html")] + ".book.json"):
        tab = find_tab(targets, os.path.join(folder, member_channel(channel, path) + ".html"))
        if tab is not None:
            return tab
    return None


def tab_is_open(targets, path):
    return find_tab(targets, path) is not None


def activate(tab):
    """Bring a debug browser tab forward; best effort."""
    if tab.get("id"):
        devtools("/json/activate/" + urllib.parse.quote(str(tab["id"]), safe=""))


def wait_for_tab(path, tries=8):
    """After an open, whether the tab shows up in the debug browser, so the
    next --open knows its tabs can be checked there."""
    for _ in range(tries):
        targets = debug_targets()
        if targets is None:
            return False
        if tab_is_open(targets, path):
            return True
        time.sleep(0.25)
    return False


def open_in_browser(path, route=None):
    """Open the page as a marked tab for the extension to group, in the
    browser resolve_browser picks, or `route` when the caller already has it.

    Returns (opener, profile): profile is "debug" when the tab went to the
    debug browser, whose tabs debug_targets can see, else "default". opener
    is None when nothing could open it.
    """
    return launch(file_url(path) + HERALD_MARKER, path, lambda: wait_for_tab(path), route=route)


# macOS: a URL goes to the named app as an AppleScript `open location`, not
# `open -a APP URL`. `open` hands a file URL to LaunchServices as a document,
# so the browser gets the bare file and the #herald marker is lost: the tab is
# never grouped. `open location` sends the URL itself (a GetURL Apple event),
# fragment and query included, and `tell application` launches the app first
# when it is not running. The app name and the URL go in as arguments, never
# spliced into the script, so no quote or backslash in either needs escaping,
# and a name the system does not know is a runtime error rather than a
# "Where is ...?" dialog at compile time. `activate` then brings the browser to
# the front, as `open -a` did: `open location` alone can leave it behind the
# terminal when no extension focuses the tab's window.
OPEN_LOCATION = ("on run argv", "tell application (item 1 of argv)",
                 "open location (item 2 of argv)", "activate", "end tell", "end run")
# The same, to an app named by its bundle id: how the system default browser
# is reached, since LaunchServices records it by id, not by name.
OPEN_LOCATION_BY_ID = ("on run argv", "tell application id (item 1 of argv)",
                       "open location (item 2 of argv)", "activate", "end tell", "end run")
# Where macOS records the default handler for each URL scheme.
LAUNCH_SERVICES = os.path.expanduser("~/Library/Preferences/com.apple.LaunchServices/"
                                     "com.apple.launchservices.secure.plist")


def mac_open_command(app, url, by_id=False):
    """The osascript command that opens url, unchanged, in the macOS app (by
    its bundle id when by_id)."""
    cmd = ["osascript"]
    for line in OPEN_LOCATION_BY_ID if by_id else OPEN_LOCATION:
        cmd += ["-e", line]
    return cmd + [app, url]


def default_browser_id():
    """The bundle id of the system default browser (the https handler, else
    the http one) as LaunchServices records it, or None when it records none."""
    try:
        with open(LAUNCH_SERVICES, "rb") as fh:
            handlers = plistlib.load(fh).get("LSHandlers") or []
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
        return None
    for scheme in ("https", "http"):
        for entry in handlers:
            if isinstance(entry, dict) and entry.get("LSHandlerURLScheme") == scheme:
                bundle = entry.get("LSHandlerRoleAll")
                if isinstance(bundle, str) and bundle.strip():
                    return bundle.strip()
    return None


# macOS, Edge Dev: the debug profile and nothing else. Edge Dev is the
# user's development browser, kept for its debug profile (EDGE_DEBUG_PROFILE,
# else ~/.edge-debug-profile, the one `edge-debug` opens with the DevTools port
# on). An `open location` to the app cannot pick a profile: with no Edge Dev
# running, macOS starts it on its everyday profile, where agents cannot see
# the tab; with both running, the URL can land in either. So every open runs
# `edge-debug` first: it starts the debug instance when the port does not
# answer (and waits for it), does nothing when its own instance is up, and
# fails when another browser holds the port, so a page never goes to a stray
# browser under the debug profile's name. A tab already found on the port is
# brought forward only after the same check. Only then does the URL go in
# through that port as a new tab (PUT /json/new). The URL is
# percent-encoded whole, so its #herald or ?herald-group= marker arrives intact
# and the extension groups the tab as it would any other. An everyday-profile
# Edge Dev that is running is never quit and never opened into, and the open
# line says it is there: a windowed one with no --user-data-dir or Edge Dev's
# default one, never a headless one or one on any other folder (such as the
# household's browser under REEVE_HOME). If edge-debug is missing or fails,
# or the port refuses the tab, herald stops with the reason: no plain Edge Dev
# launch, no other browser. HERALD_BROWSER naming any app, including Edge Dev,
# skips all this.
EDGE_DEV = "Microsoft Edge Dev"
EDGE_DEBUG = "edge-debug"


def debug_edge_profile(raw):
    """A profile folder normalised: ~ expanded, absolute, no trailing slash.
    herald compares the debug profile and each --user-data-dir it reads in ps
    in this form, so /x/profile/ and /x/profile are the same folder. edge-debug
    is given the user's EDGE_DEBUG_PROFILE as written, never this form: its
    own ps match is literal. Symlinks are kept as written (abspath, not
    realpath), as a shell would pass them."""
    return os.path.abspath(os.path.expanduser(raw))


EDGE_DEBUG_PROFILE = debug_edge_profile(os.environ.get("EDGE_DEBUG_PROFILE")
                                        or "~/.edge-debug-profile")


class DebugEdgeError(Exception):
    """The debug Edge Dev could not be started or reached; the message says why."""


def uses_debug_edge(browser, why):
    """Whether this open goes to the debug Edge Dev: Edge Dev on macOS, not
    named by HERALD_BROWSER."""
    return MAC and browser == EDGE_DEV and why != "HERALD_BROWSER"


def edge_debug_command():
    """The edge-debug launcher: on PATH, else in ~/.local/bin (a shell that
    never read the user's profile may not have it on PATH). None when neither."""
    found = shutil.which(EDGE_DEBUG)
    if found:
        return found
    local = os.path.join(os.path.expanduser("~/.local/bin"), EDGE_DEBUG)
    return local if os.path.isfile(local) and os.access(local, os.X_OK) else None


def debug_port_up():
    """Whether a browser answers on the debug port. A browser busy opening
    tabs can take over half a second to answer, so it gets a few; a port
    nothing listens on refuses at once, so that costs nothing."""
    return devtools("/json/version", lambda value: isinstance(value, dict),
                    timeout=3) is not None


def user_data_dir(args):
    """The --user-data-dir of a ps args line as written, or None. Chromium
    takes the last one given, so this reads the last. The value runs to the
    next flag, so a folder with spaces in its name is read whole, and so is
    any positional argument after it (a URL to open): see on_profile."""
    _, found, rest = (" %s " % args.strip()).rpartition(" --user-data-dir=")
    value = rest.split(" --", 1)[0].strip()
    return value if found and value else None


def on_profile(value, folder, positional=False):
    """Whether a --user-data-dir value, as user_data_dir read it, is the
    folder (in debug_edge_profile form). The value is normalised the same
    way, so a trailing slash or ~ makes no difference. A relative value is
    never a match: the browser resolved it against its own working
    directory, which ps does not show, and herald's is not that one. With
    positional, the folder followed by a space and a URL also matches: ps
    joins the arguments with spaces, so a URL after the flag reads as part
    of the value. A URL is told by its scheme, one of http:, https:, file:,
    about:, edge:, chrome:, data:, view-source: and ftp:, in any case, so a
    sibling folder such as "Microsoft Edge Dev Beta" or "Microsoft Edge Dev
    Dev:x" is not the folder; a positional with no scheme (example.com) or
    another one after it is missed, which leaves the folder unnamed rather
    than naming another one."""
    if not os.path.isabs(os.path.expanduser(value)):
        return False
    if debug_edge_profile(value) == folder:
        return True
    return positional and any(
        debug_edge_profile(value[:i]) == folder and
        re.match(r"(?i)(https?|file|about|edge|chrome|data|view-source|ftp):",
                 value[i + 1:])
        for i, char in enumerate(value) if char == " ")


EDGE_DEV_EVERYDAY_PROFILE = debug_edge_profile("~/Library/Application Support/Microsoft Edge Dev")


def everyday_edge_dev():
    """The pids of running Edge Dev browsers on the everyday profile: main
    processes only (helpers carry --type=), windowed (never --headless), with
    no --user-data-dir or Edge Dev's own default one. Any other folder is not
    the everyday profile: the debug profile, the household's headless browser
    under REEVE_HOME, a profile started by hand, a relative folder. The last
    --user-data-dir counts, as it does for Chromium. The folder is compared
    normalised, so ~/Library/Application Support/Microsoft Edge Dev/ is the
    default and ~/.edge-debug-profile-old is not; the default followed by a
    space and a URL (by its scheme: http, https, file, about, edge, chrome,
    data, view-source or ftp) is still the default, and followed by a space
    and anything else (Microsoft Edge Dev Beta, Microsoft Edge Dev C:\\x) is
    not. The debug profile is compared whole."""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,args="], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    exe = "/%s.app/Contents/MacOS/%s" % (EDGE_DEV, EDGE_DEV)
    pids = []
    for line in out.splitlines():
        pid, _, args = line.strip().partition(" ")
        args = " %s " % args.strip()
        if not args.split(" --", 1)[0].rstrip().endswith(exe) or " --type=" in args:
            continue
        if " --headless " in args or " --headless=" in args:
            continue
        profile = user_data_dir(args)
        if profile is None or (not on_profile(profile, EDGE_DEBUG_PROFILE) and
                               on_profile(profile, EDGE_DEV_EVERYDAY_PROFILE, positional=True)):
            pids.append(pid)
    return pids


def start_debug_edge():
    """Run edge-debug so the debug Edge Dev listens on DEBUG_PORT, or raise
    DebugEdgeError saying why it did not. It is safe to run with the port up:
    it does nothing when its own instance is there, and fails when another
    browser holds the port."""
    cmd = edge_debug_command()
    if cmd is None:
        raise DebugEdgeError("%s is not on PATH or in ~/.local/bin" % EDGE_DEBUG)
    # The port herald looks on, whatever edge-debug's default. The profile is
    # the user's EDGE_DEBUG_PROFILE as written (unset stays unset, so
    # edge-debug's own default applies): edge-debug matches it against ps
    # literally, so a normalised copy would make it refuse its own instance
    # when it was started with a trailing slash.
    env = dict(os.environ, EDGE_DEBUG_PORT=DEBUG_PORT)
    try:
        res = subprocess.run([cmd], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise DebugEdgeError("%s did not finish within 30s" % cmd)
    except OSError as e:
        raise DebugEdgeError("could not run %s: %s" % (cmd, e))
    if res.returncode != 0:
        said = (res.stderr or res.stdout or "").strip().splitlines()
        raise DebugEdgeError("%s failed (exit %d): %s"
                             % (cmd, res.returncode, said[-1] if said else "no output"))
    if not debug_port_up():
        raise DebugEdgeError("%s finished, but nothing answers on port %s" % (cmd, DEBUG_PORT))


def debug_new_tab(url):
    """Open url as a new tab in the browser on the debug port: its target
    (a dict, maybe empty), or DebugEdgeError."""
    endpoint = "http://127.0.0.1:%s/json/new?%s" % (DEBUG_PORT, urllib.parse.quote(url, safe=""))
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # PUT: current Chromium refuses /json/new by GET.
        with direct.open(urllib.request.Request(endpoint, method="PUT"), timeout=5) as resp:
            tab = _decoded(resp.read().decode("utf-8"))
    except Exception as e:
        raise DebugEdgeError("the debug browser on port %s did not open the tab (%s)"
                             % (DEBUG_PORT, e))
    return tab if isinstance(tab, dict) else {}


def refuse_debug_edge(url, error):
    """Stop with why the debug Edge Dev could not take url: exit 1, nothing
    opened or brought forward anywhere."""
    sys.exit("herald: could not open %s in %s's debug profile: %s. Not opened anywhere "
             "else: never Edge Dev's everyday profile, never another browser."
             % (url, EDGE_DEV, error))


def open_in_debug_edge(url):
    """Open url in the debug Edge Dev. edge-debug runs first, every time: it
    starts the debug instance when the port does not answer and refuses a
    port another browser holds. Returns (opener, "debug"); exits with the
    reason when it cannot, never opening the URL anywhere else."""
    everyday = everyday_edge_dev()
    try:
        started = not debug_port_up()
        start_debug_edge()
        tab = debug_new_tab(url)
    except DebugEdgeError as e:
        refuse_debug_edge(url, e)
    activate(tab)
    said = "debug profile, port %s" % DEBUG_PORT
    if started:
        said += ", started with %s" % EDGE_DEBUG
    if everyday:
        said += ("; an everyday-profile %s is running too (pid %s): left alone, nothing "
                 "opened in it" % (EDGE_DEV, ", ".join(everyday)))
    return "%s (%s)" % (EDGE_DEV, said), "debug"


def takes_debug_profile(chrome):
    """Whether launch gives this browser command the debug profile. The debug
    profile is a Chrome user-data-dir: only chrome.exe gets it. Any other
    browser (msedge.exe, a Linux command) opens bare and the state records the
    profile as not debug."""
    return re.split(r"[\\/]", chrome)[-1].lower() == "chrome.exe"


def opens_in_debug_browser(route):
    """Whether launch, given this (browser, why) route, opens into the browser
    on the debug port: the debug Edge Dev on macOS, chrome.exe with the debug
    profile elsewhere. Only then are the port's tabs the ones it opens into."""
    browser, why = route
    if MAC:
        return uses_debug_edge(browser, why)
    chrome = browser or fallback_chrome(why)
    return bool(chrome) and takes_debug_profile(chrome)


def launch(url, target, seen, default=True, route=None):
    """Open url in the herald browser: the one resolve_browser picks, or
    `route`, its (browser, why) when the caller already has it.

    target is what the system default handler is given when no herald
    browser can open it, and seen() says whether the tab reached the debug
    browser. With default=False the system default is never used: a None
    opener instead. Returns (opener, profile) as open_in_browser does.
    """
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    browser, why = route or resolve_browser()

    if MAC:
        if uses_debug_edge(browser, why):
            return open_in_debug_edge(url)
        if browser:
            try:
                subprocess.run(mac_open_command(browser, url), check=True, timeout=15, **quiet)
                return browser, "debug" if seen() else "default"
            except (OSError, subprocess.SubprocessError):
                if not default:
                    warn("could not open %s" % browser)
                    return None, None
                warn("could not open %s; using the system default browser" % browser)
        if not default:
            return None, None
        # The system default browser, by the same `open location`, so the
        # marker survives: it is told by bundle id, the way LaunchServices
        # records it. Plain `open url` only when no default is recorded (an
        # untouched Mac, where it is Safari, which has no extension to group
        # with anyway) or the default refuses, and then a file URL loses
        # #herald and the tab opens ungrouped.
        bundle = default_browser_id()
        cmds = ([mac_open_command(bundle, url, by_id=True)] if bundle else []) + [["open", url]]
        for cmd in cmds:
            try:
                subprocess.run(cmd, check=True, timeout=15, **quiet)
                return "open", "debug" if seen() else "default"
            except (OSError, subprocess.SubprocessError):
                continue
        return None, None

    chrome = browser or fallback_chrome(why)
    if chrome:
        profile_args = debug_profile_args() if takes_debug_profile(chrome) else []
        try:
            subprocess.Popen([chrome] + profile_args + [url],
                             start_new_session=True, **quiet)
            return chrome, "debug" if profile_args else "default"
        except OSError:
            pass
    if not default:
        return None, None
    if why.endswith("skipped on WSL"):
        return open_through_windows(target, quiet)

    # No Chrome: fall back to the default handler, which will land as a tab.
    for cmd in ("wslview", "xdg-open", "open"):
        if shutil.which(cmd):
            try:
                subprocess.run([cmd, target], check=True, **quiet)
                print("herald: Chrome not found, opened with %s (likely a tab)" % cmd,
                      file=sys.stderr)
                return cmd, "default"
            except subprocess.CalledProcessError:
                continue
    return None, None


def open_through_windows(target, quiet):
    """Open target (a page path) after a Linux pick was skipped on WSL and no
    Windows browser could run: wslview, else Windows' own default browser by
    `cmd.exe /c start` given the page's Windows path, else nothing, saying how
    to fix it. Never xdg-open or open: under WSL either can start the skipped
    Linux browser. Both openers are handed a path, so the tab has no #herald
    marker and the extension leaves it ungrouped. cmd.exe, not explorer.exe:
    explorer.exe exits 1 even when it opened the page, so its failure cannot
    be told, and both live in the Windows folder, so where cmd.exe is missing
    explorer.exe is too."""
    if shutil.which("wslview"):
        try:
            subprocess.run(["wslview", target], check=True, **quiet)
            print("herald: no Windows browser found, opened with wslview (likely a tab)",
                  file=sys.stderr)
            return "wslview", "default"
        except (OSError, subprocess.CalledProcessError):
            pass
    if shutil.which("cmd.exe") and shutil.which("wslpath"):
        try:
            win = subprocess.run(["wslpath", "-w", target], check=True,
                                 capture_output=True, text=True).stdout.strip()
            if win:
                # cwd on the Windows side, or cmd.exe warns about a UNC
                # working directory; "" is start's window title.
                subprocess.run(["cmd.exe", "/c", "start", "", win], cwd="/mnt/c",
                               stdin=subprocess.DEVNULL, check=True, timeout=15, **quiet)
                print("herald: no Windows browser found, opened with the Windows default "
                      "browser (cmd.exe /c start)", file=sys.stderr)
                return "the Windows default browser (cmd.exe /c start)", "default"
        except (OSError, subprocess.SubprocessError):
            pass
    warn("opened nothing: reeve's pick is a Linux browser, skipped on WSL, no Windows browser "
         "was found, and neither wslview nor cmd.exe could open the page. Install wslu (for "
         "wslview), or pick a Windows browser with `reeve-browser choose \"<path to a Windows "
         ".exe, e.g. /mnt/c/Program Files/Google/Chrome/Application/chrome.exe>\"`")
    return None, None


# ---- a dev server, in a tab group --------------------------------------------
# `--open-url URL --group NAME` opens a local dev server's page in the herald
# browser, never the system default, and the extension moves it into a tab
# group titled NAME (one per name: an existing one wherever it is, a new one
# in the user's most recent work window, never the herald pages window).
#
# The marker is a query parameter, herald-group=NAME, put before the hash, not
# a hash like #herald: dev apps route on the hash (`#/ledger`), so a hash
# marker would break the route. The browser hands the parameter to the
# extension in the tab's URL, and it survives the app's own hash navigation.
# It stays in the URL: an unknown query parameter is ignored by the app and its
# dev server, and taking it out would need a navigation or a script in the page.
# Only local hosts get it (the extension's rule matches the same list), so a
# project name is never sent to a server on the open web.
GROUP_PARAM = "herald-group"
DEV_HOSTS = ("localhost", "127.0.0.1", "::1")
DEV_SUFFIXES = (".localhost", ".test")
HERALD_GROUP = "Herald Artifacts"


def is_dev_host(host):
    """Whether a URL host is a local dev server the extension groups."""
    host = (host or "").lower()
    return host in DEV_HOSTS or any(host.endswith(s) and len(host) > len(s)
                                    for s in DEV_SUFFIXES)


def group_url(url, group):
    """url with herald-group=group added to its query, before its hash. Any
    herald-group already there is replaced; everything else is kept as is."""
    parts = urllib.parse.urlsplit(url)
    kept = [p for p in parts.query.split("&")
            if p and urllib.parse.unquote_plus(p.split("=", 1)[0]) != GROUP_PARAM]
    kept.append(GROUP_PARAM + "=" + urllib.parse.quote(group, safe=""))
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path or "/",
                                    "&".join(kept), parts.fragment))


def extension_version(folder):
    """The version in folder's manifest.json as a tuple of four numbers
    (Chrome's "1.3" is 1.3.0.0), or None when there is no readable one."""
    try:
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
            parts = str(json.load(fh)["version"]).split(".")
        if not 1 <= len(parts) <= 4:
            return None
        return tuple(int(p) for p in parts) + (0,) * (4 - len(parts))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def extension_current():
    """Whether the installed copy of the extension is this version or newer:
    the best sign there is that the browser has the rules herald relies on.
    Versions compare as numbers, so a newer copy another checkout installed
    counts. Loading or reloading it is the user's step, so a current copy can
    still be one the browser has not picked up."""
    home = default_extension_home()
    installed, ours = (extension_version(home) if home else None), extension_version(EXTENSION_DIR)
    return installed is not None and ours is not None and installed >= ours


def extensions_page(browser=None):
    """The page where an unpacked extension is loaded and reloaded, in the
    given browser (an app name or a command), else the one resolve_browser
    picks: edge:// for Edge, brave:// for Brave, chrome:// otherwise, which
    Chrome and Chromium open."""
    if browser is None:
        browser = resolve_browser()[0] or ("" if MAC else find_chrome()) or ""
    name = os.path.basename(browser).lower()
    for word, page in (("edge", "edge://extensions"), ("brave", "brave://extensions")):
        if word in name:
            return page
    return "chrome://extensions"


# One tab per dev server. Before opening a local dev server's URL (the hosts
# is_dev_host names; with or without --group), a debug browser is asked for
# its tabs, and one already on the server's origin (scheme, host and port: any
# path, query or hash, with or without the herald-group marker) is brought
# forward and, when it shows another URL, sent to the one asked for, marker
# included, so the extension groups it as it would a new tab. localhost and
# 127.0.0.1 are different origins, as the browser sees them. Only the debug
# browser can be asked; anywhere else, and when its port does not answer, a
# new tab opens as before, and the extension closes it when its group already
# holds a tab on that origin.
DEFAULT_PORTS = {"http": 80, "https": 443}


def url_origin(url):
    """(scheme, host, port) of an http(s) URL, the port explicit or the
    scheme's default, or None for any other URL."""
    try:
        parts = urllib.parse.urlsplit(url or "")
        scheme, host, port = parts.scheme.lower(), parts.hostname, parts.port
    except ValueError:
        return None
    if scheme not in DEFAULT_PORTS or not host:
        return None
    return scheme, host, port or DEFAULT_PORTS[scheme]


def same_url(a, b):
    """Whether two http(s) URLs name the same page: same origin, path (an
    empty one is /), query and hash."""
    pa, pb = urllib.parse.urlsplit(a or ""), urllib.parse.urlsplit(b or "")
    return (url_origin(a) is not None and url_origin(a) == url_origin(b)
            and (pa.path or "/", pa.query, pa.fragment) == (pb.path or "/", pb.query, pb.fragment))


def url_group(url):
    """The herald-group value on url's query, or None when it carries none."""
    try:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url or "").query)
    except ValueError:
        return None
    return (query.get(GROUP_PARAM) or [None])[0]


def find_dev_tab(targets, url):
    """The debug browser's tab on url's origin, or None. Among several, one
    already showing url first, then one carrying url's herald-group marker
    (the grouped tab, not a bare one the user opened beside it), then the
    first listed: the list's order is the browser's, not documented."""
    origin = url_origin(url)
    tabs = [t for t in targets if isinstance(t, dict) and t.get("type") == "page"
            and origin is not None and url_origin(t.get("url", "")) == origin]
    group = url_group(url)
    return (next((t for t in tabs if same_url(t.get("url"), url)), None)
            or next((t for t in tabs if group and url_group(t.get("url")) == group), None)
            or (tabs[0] if tabs else None))


def cdp_call(tab, method, params, timeout=3):
    """Send one DevTools protocol command to a debug browser tab over its
    websocket and return its result, or raise OSError. Standard library
    only: a minimal client (one masked text frame out, frames read until the
    reply), enough for one command. No Origin header is sent, so a browser
    that checks --remote-allow-origins lets it in."""
    path = "/devtools/page/" + urllib.parse.quote(str(tab.get("id") or ""), safe="")
    if path.endswith("/"):
        raise OSError("the tab has no id")
    with socket.create_connection(("127.0.0.1", int(DEBUG_PORT)), timeout=timeout) as sock:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%s\r\nUpgrade: websocket\r\n"
                      "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                      "Sec-WebSocket-Version: 13\r\n\r\n" % (path, DEBUG_PORT, key)).encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(4096)
            if not chunk:
                raise OSError("the debug port closed the connection")
            head += chunk
        head, rest = head.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise OSError("the debug port refused the websocket: %s"
                          % head.split(b"\r\n", 1)[0].decode("latin-1"))
        data = json.dumps({"id": 1, "method": method, "params": params}).encode("utf-8")
        mask = os.urandom(4)
        size = len(data)
        frame = bytearray([0x81])
        if size < 126:
            frame.append(0x80 | size)
        elif size < 65536:
            frame += bytes([0x80 | 126]) + struct.pack("!H", size)
        else:
            frame += bytes([0x80 | 127]) + struct.pack("!Q", size)
        frame += mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        sock.sendall(bytes(frame))

        buf = bytearray(rest)

        def take(n):
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise OSError("the debug port closed the connection")
                buf.extend(chunk)
            out = bytes(buf[:n])
            del buf[:n]
            return out

        while True:
            first, second = take(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack("!H", take(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", take(8))[0]
            payload = take(size)
            if first & 0x0F == 0x8:
                raise OSError("the debug port closed the websocket")
            if first & 0x0F != 0x1:
                continue
            try:
                reply = json.loads(payload.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("id") == 1:
                if "error" in reply:
                    raise OSError("%s failed: %s" % (method, reply["error"]))
                return reply.get("result") or {}


def reuse_dev_tab(url, route):
    """A tab already open on url's origin in the debug browser, brought
    forward and sent to url when it shows another page: the line to print,
    or None when there is none to reuse (the port does not answer, no tab is
    on that origin, or it could not be sent to url) and a new tab should
    open as before."""
    if not opens_in_debug_browser(route):
        return None
    targets = debug_targets()
    tab = find_dev_tab(targets, url) if targets is not None else None
    if tab is None:
        return None
    if uses_debug_edge(*route):
        # As for herald pages: a browser listing the tab on the port is not
        # yet known to be the debug Edge Dev until edge-debug says so.
        try:
            start_debug_edge()
        except DebugEdgeError as e:
            refuse_debug_edge(url, e)
    before = tab.get("url", "")
    if same_url(before, url):
        activate(tab)
        return ("herald: reused the tab already open on %s (found in the debug browser on port "
                "%s); brought it forward. No second tab opened." % (url, DEBUG_PORT))
    # A page holding a "Leave site?" dialog (a beforeunload guard, in a headed
    # browser) may not answer the navigation before the timeout: then this
    # falls back to a new tab, as any failed navigation does. Under WSL NAT
    # networking the port is not reachable here at all, so this always fails
    # there and a new tab opens.
    try:
        cdp_call(tab, "Page.navigate", {"url": url})
    except (OSError, ValueError) as e:
        warn("found a tab on %s in the debug browser but could not send it to %s (%s); "
             "opening a new tab" % (before, url, e))
        return None
    activate(tab)
    return ("herald: reused the tab already open on this dev server (found in the debug browser "
            "on port %s, was %s); sent it here and brought it forward. No second tab opened."
            % (DEBUG_PORT, before))


def open_url(url, group=None):
    """--open-url: a dev server's page in the herald browser, in a tab group
    named `group` when the extension is loaded. A tab already open on the
    same origin in the debug browser is reused: see reuse_dev_tab."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        sys.exit("herald: --open-url takes an http(s) URL, e.g. http://localhost:5173/#/")
    if group is not None:
        group = group.strip()
        if not group:
            sys.exit("herald: --group needs a name, e.g. the project's")
        if group == HERALD_GROUP:
            sys.exit("herald: '%s' is the group for herald pages; name the project" % HERALD_GROUP)
        if is_dev_host(parts.hostname):
            url = group_url(url, group)
        else:
            warn("%s is not a local dev server (localhost, 127.0.0.1, [::1], *.localhost, "
                 "*.test); opening it ungrouped" % parts.hostname)
            group = None
    # Resolved once and passed on: a bad pick or config.json warns once.
    route = resolve_browser()
    # Only a local dev server's tab is reused, with or without a group: a tab
    # on any other host (a review half written on a code host) is the user's
    # and is never sent elsewhere, so such a URL opens a new tab as before.
    reused = reuse_dev_tab(url, route) if is_dev_host(parts.hostname) else None
    if reused is not None:
        print(url)
        print(reused)
        if group:
            # Reuse happens only in the debug browser: Edge Dev on macOS,
            # chrome.exe elsewhere.
            report_grouping("reused the tab", group, route[0] or "chrome.exe")
        return
    opener, _ = launch(url, url, lambda: False, default=False, route=route)
    if opener is None:
        browser, why = route
        if why == "HERALD_BROWSER":
            sys.exit("herald: could not open %s in the herald browser: the one-off override "
                     "HERALD_BROWSER=%s failed; unset it or change it. Never the system default."
                     % (url, browser))
        if why.endswith("skipped on WSL"):
            windows = browser or fallback_chrome(why)
            tried = ("herald tried the Windows browser %s instead" % windows if windows
                     else "no Windows browser was found")
            sys.exit("herald: could not open %s in the herald browser (%s): %s; never the "
                     "system default. Change the household browser pick to a Windows .exe with "
                     "`reeve-browser choose \"<path to a Windows .exe, e.g. /mnt/c/Program Files/"
                     "Google/Chrome/Application/chrome.exe>\"` (a name would resolve to a Linux "
                     "path on WSL); HERALD_BROWSER=<name> overrides it for one run."
                     % (url, why, tried))
        if why.startswith("the reeve browser pick"):
            fix = "Change the household browser pick with `reeve-browser choose <name>`"
        else:
            fix = ("Pick a household browser with `reeve-browser choose <name>` (on a machine "
                   "without a reeve pick, \"browser\" in %s)" % CONFIG_FILE)
        sys.exit("herald: could not open %s in the herald browser (%s: %s); never the system "
                 "default. %s; HERALD_BROWSER=<name> overrides it for one run."
                 % (url, browser or "none found", why, fix))
    print(url)
    if not group:
        print("herald: opened in %s" % opener)
        return
    report_grouping("opened in %s" % opener, group, opener)


def report_grouping(done, group, browser):
    """The line or two after a dev server's tab was opened or reused in
    `browser` with a group asked for: whether the extension that groups it
    is installed, and if not, how to get it. `done` says what happened to the
    tab ("opened in Microsoft Edge Dev ...")."""
    ours = extension_version(EXTENSION_DIR) or (0, 0, 0)
    page = extensions_page(browser)
    if extension_current():
        # A current copy on disk is not proof the browser runs it: nothing
        # here can read the version the browser has loaded (the debug port
        # lists the extension's worker, not its version), and a copy installed
        # but not yet reloaded looks the same. So the group is requested, never
        # claimed, and the reload step rides along on the same line. No
        # version number either: ours is this checkout's source, and the copy
        # installed can be a newer one another checkout put there.
        print("herald: %s, tab group '%s' requested (a current copy of the extension "
              "installed, loaded copy unconfirmed: if not reloaded since installing, press its "
              "reload icon on %s)" % (done, group, page))
        return
    # The installed copy is missing or older: the tab is there, ungrouped,
    # and one line says both ways to get the rule: install it, or reload a
    # stale copy.
    print("herald: %s; grouping into '%s' not confirmed" % (done, group))
    print("herald: grouping needs the tab group extension %d.%d.%d or newer: run `python3 %s "
          "--install-extension`, then in %s Load unpacked the folder it prints (first "
          "time), or press the extension's reload icon there (already loaded)."
          % (ours[:3] + (os.path.abspath(__file__), page)))


def default_extension_home():
    """Where the browser loads the extension from.

    On WSL, %LOCALAPPDATA%\\herald\\extension: a copy on the Windows disk
    rather than a \\\\wsl.localhost path, because the browser reads an
    unpacked extension at every start, and a path into WSL is only there
    while the distro is running. Elsewhere, extension/ under HERALD_HOME.
    """
    if not WSL:
        return os.path.join(HERALD_HOME, "extension")
    win = windows_env("LOCALAPPDATA")
    if not win:
        return None
    try:
        local = subprocess.run(["wslpath", "-u", win], check=True,
                               capture_output=True, text=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return None
    return os.path.join(local, "herald", "extension") if local else None


def install_extension(dest=None):
    """Copy the tab group extension to where the browser can load it. Loading
    it is the user's step: this never drives their browser."""
    dest = dest or default_extension_home()
    if not dest:
        sys.exit("herald: cannot find %LOCALAPPDATA%; pass a destination: "
                 "--install-extension PATH")
    os.makedirs(dest, exist_ok=True)
    for name in sorted(os.listdir(EXTENSION_DIR)):
        shutil.copy2(os.path.join(EXTENSION_DIR, name), os.path.join(dest, name))
    shown = dest
    if shutil.which("wslpath"):
        try:
            shown = subprocess.run(["wslpath", "-w", dest], check=True,
                                   capture_output=True, text=True).stdout.strip() or dest
        except (subprocess.CalledProcessError, OSError):
            pass
    page = extensions_page()
    print(shown)
    print("herald: extension copied. First time: open %s, turn on Developer mode, "
          "Load unpacked, pick the folder above, then in its Details turn on Allow "
          "access to file URLs. After an update: press its reload icon." % page)


def which_browser():
    browser, why = resolve_browser()
    if browser is None and not MAC:
        browser = fallback_chrome(why)
    print("browser: %s (%s)" % (browser or "the system default", why))
    if uses_debug_edge(browser, why):
        print("profile: the debug profile only (%s); %s runs before every open, starts it "
              "when the debug port does not answer and refuses a port another browser holds"
              % (EDGE_DEBUG_PROFILE, edge_debug_command() or "%s (not installed)" % EDGE_DEBUG))
    reachable = debug_targets() is not None
    print("debug port: %s, %s" % (DEBUG_PORT, "answering" if reachable else "not answering"))


def order_problems_either_way(sections):
    """Dated sections may run oldest first or newest first, as long as they
    keep to one direction: the oldest-first problems, or none when the
    sections are in clean newest-first order."""
    problems = order_problems(sections)
    if problems and not order_problems(list(reversed(sections))):
        return []
    return problems


def main():
    args = list(sys.argv[1:])

    if "--install-extension" in args:
        i = args.index("--install-extension")
        rest = args[i + 1:]
        install_extension(rest[0] if rest and not rest[0].startswith("--") else None)
        return

    if "--which-browser" in args:
        which_browser()
        return

    if "--open-url" in args:
        values = {}
        rest = list(args)
        for flag in ("--open-url", "--group"):
            if flag in rest:
                i = rest.index(flag)
                if i + 1 >= len(rest) or rest[i + 1].startswith("--"):
                    sys.exit("herald: %s needs a value" % flag)
                values[flag] = rest[i + 1]
                rest = rest[:i] + rest[i + 2:]
        if rest:
            sys.exit("herald: --open-url takes only --group, not %s" % " ".join(rest))
        open_url(values["--open-url"], values.get("--group"))
        return
    if "--group" in args:
        sys.exit("herald: --group goes with --open-url URL")

    if "--extract" in args:
        i = args.index("--extract")
        if i + 1 >= len(args):
            sys.exit("herald: --extract needs a page path")
        with open(args[i + 1], encoding="utf-8") as fh:
            sys.stdout.write(extract.page_to_markdown(fh.read()))
        return

    # Opening a browser is opt-in: never launch a window the user did not ask
    # for. --force-open is the escape hatch for a window they closed behind us.
    force_open = "--force-open" in args
    do_open = "--open" in args or force_open
    force = "--force" in args
    recursive = "--recursive" in args
    args = [a for a in args
            if a not in ("--open", "--no-open", "--force-open", "--force", "--recursive")]

    channel = out = notes = title = None
    for flag in ("--channel", "--out", "--from", "--title"):
        if flag in args:
            i = args.index(flag)
            if i + 1 >= len(args):
                sys.exit("herald: %s needs a value" % flag)
            value = args[i + 1]
            if flag == "--channel":
                channel = value
            elif flag == "--from":
                notes = value
            elif flag == "--title":
                title = value
            else:
                out = value
            args = args[:i] + args[i + 2:]

    if channel is not None and (os.path.sep in channel or channel in ("", ".", "..")):
        sys.exit("herald: --channel must be a plain name, not a path")
    named = channel is not None or out is not None

    # Several files, or a folder: a booklet. One file stays one page.
    if len(args) > 1 or (args and os.path.isdir(args[0])):
        if out is not None or notes is not None:
            sys.exit("herald: --out and --from take one file, not a booklet")
        os.makedirs(CACHE_DIR, exist_ok=True)
        page_path, state_path, version, existed, members = write_booklet(
            args, title, recursive, channel, force)
        prune()
        show(page_path, state_path, version, existed, "booklet '%s'" % os.path.basename(
            page_path)[:-5], do_open, force_open, members, booklet=True)
        return
    if title is not None or recursive:
        sys.exit("herald: --title and --recursive are for a booklet: several files or a folder")

    src = args[0] if args else "-"
    if notes is None and src.lower().endswith((".md", ".markdown")):
        notes = src

    if notes is not None:
        notes_md = read_notes(notes, force)
        # One Markdown file is one page, so one tab, unless told otherwise.
        channel = channel or md_channel(notes)
        base = os.path.dirname(os.path.abspath(notes))
    else:
        try:
            raw = sys.stdin.read() if src == "-" else open(src, encoding="utf-8").read()
        except OSError as e:
            sys.exit("herald: cannot read %s: %s" % (src, e.strerror or e))

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as e:
            sys.exit("herald: payload is not valid JSON: %s" % e)

        if isinstance(payload, list):
            payload = {"blocks": payload}
        if not isinstance(payload, dict):
            sys.exit("herald: payload must be a JSON object or a list of blocks")
        channel = channel or default_channel()
        base = os.getcwd() if src == "-" else os.path.dirname(os.path.abspath(src))

    os.makedirs(CACHE_DIR, exist_ok=True)
    page_path, ver_path, state_path = channel_paths(channel)
    label = "channel '%s'" % channel
    if out is not None:
        page_path, ver_path, state_path = out_paths(out)
        os.makedirs(os.path.dirname(ver_path), exist_ok=True)
        label = page_path

    # The page loads its marker and its assets by paths relative to itself,
    # quoted as URLs: a # or ? in a folder name would otherwise cut them.
    here = os.path.dirname(page_path)
    ver_url = urllib.parse.quote(os.path.relpath(ver_path, here).replace(os.sep, "/"))
    folder = assets_folder(ver_path)
    assets = Assets(base, folder,
                    urllib.parse.quote(os.path.relpath(folder, here).replace(os.sep, "/")) + "/")
    if notes is not None:
        name = os.path.splitext(os.path.basename(notes))[0]
        page, version = build_notes(notes_md, name=name, ver_url=ver_url, poll_ms=POLL_MS,
                                    assets=assets)
    else:
        page, version = build(payload, ver_url=ver_url, poll_ms=POLL_MS, assets=assets)
    assets.prune()

    existed = write_page(page_path, ver_path, page, version)
    # A file that is also in a booklet: that booklet's page of it and its
    # entry in the sidebars follow, so a booklet tab never goes stale.
    books = refresh_booklets(notes, notes_md) if notes is not None else []
    prune()
    # A render that names its own page (--out, --channel) opens that page; only
    # a plain one lets a booklet tab on the file's page stand in for it.
    show(page_path, state_path, version, existed, label, do_open, force_open,
         elsewhere=[] if named else [(page, book) for book, pages in books for page in pages])
    for book, _ in books:
        print("herald: also refreshed its page in booklet '%s'" % book)


def write_page(page_path, ver_path, page, version, shows=None, holds=None):
    """Write a page and then its version marker; whether the page existed.
    `shows`, for a booklet's own page, is the href of the page of the file it
    shows now, and `holds` the hrefs of the pages of every file it holds,
    said in the marker so an open tab showing another file can tell, and
    tell whether that file is still in it."""
    existed = os.path.exists(page_path)
    with open(page_path, "w", encoding="utf-8") as fh:
        fh.write(page)
    # Written after the page, so a poller can never see a version the page
    # itself has not been rewritten to yet.
    with open(ver_path, "w", encoding="utf-8") as fh:
        fh.write("heraldVersion(%s);\n" % ", ".join(
            json.dumps(v) for v in (version, shows, holds) if v is not None))
    return existed


def order_refusal(path, notes_md):
    """Why a Markdown file's text is refused for its dated sections being
    out of order, or None when they are in order."""
    # build_notes warns of its own parse problems; this parse stays quiet so
    # they are not said twice.
    with contextlib.redirect_stderr(io.StringIO()):
        problems = order_problems_either_way(parse_notes(notes_md)[2])
    if not problems:
        return None
    return ("dated sections in %s are out of order:\n  %s\nMove whole dated sections "
            "so they run in one direction, oldest first, newest last (or newest "
            "first throughout), then re-render." % (path, "\n  ".join(problems)))


def read_notes(path, force, skip_undecodable=False):
    """A Markdown file's text, refused (unless `force`) when its dated
    sections are out of order. A file that is not UTF-8 is refused too, or,
    with `skip_undecodable`, said so and skipped: None."""
    try:
        with open(path, encoding="utf-8") as fh:
            notes_md = fh.read()
    except OSError as e:
        sys.exit("herald: cannot read %s: %s" % (path, e.strerror or e))
    except UnicodeDecodeError:
        if skip_undecodable:
            warn("skipped %s: not UTF-8" % path)
            return None
        sys.exit("herald: cannot read %s: not UTF-8" % path)
    # A section added in the wrong place renders in the wrong place, so
    # say so here rather than on the page.
    msg = order_refusal(path, notes_md)
    if msg:
        if not force:
            sys.exit("herald: %s Page not written." % msg)
        warn(msg + " Rendered anyway (--force).")
    return notes_md


def page_href(target):
    """A page's href from another page, both under CACHE_DIR."""
    return urllib.parse.quote(os.path.relpath(target, CACHE_DIR).replace(os.sep, "/"))


def book_record_path(channel):
    """Where a booklet's membership is kept: beside its own page, under
    HERALD_HOME, never beside the sources."""
    return os.path.join(CACHE_DIR, channel + ".book.json")


def book_paths(record_path):
    """The files a booklet's record says it holds, or [] when unreadable."""
    paths = read_state(record_path).get("paths")
    if not isinstance(paths, list):
        return []
    return [p for p in paths if isinstance(p, str)]


def book_entry(channel, path, notes_md):
    """A file's entry in the sidebar of the booklet `channel`, linking to
    this booklet's page of it."""
    entry = booklet_entry(path, notes_md)
    entry["href"] = page_href(channel_paths(member_channel(channel, path))[0])
    return entry


def write_book_page(channel, title, path, notes_md, paths, entries, front=False):
    """Render one file's page in the booklet `channel` (of the files
    `paths`, its sidebar listing `entries`, this file marked): its lone page
    plus the sidebar, and links to the other files in it pointing at this
    booklet's pages of them. `front` writes it as the booklet's own page
    rather than the file's. Returns (its version, whether it existed)."""
    pages = {p: channel_paths(member_channel(channel, p))[0] for p in paths}
    page_path, ver_path, _ = channel_paths(channel if front else member_channel(channel, path))
    base = os.path.dirname(path)

    def resolve(link):
        target, sep, frag = link.partition("#")
        target = target.partition("?")[0]
        if not target.lower().endswith(MD_EXTS):
            return None
        try:
            full = os.path.realpath(os.path.join(
                base, os.path.expanduser(urllib.parse.unquote(target))))
        except ValueError:
            return None
        return page_href(pages[full]) + sep + frag if full in pages else None

    # The booklet's own page says which file's page it stands for, on the
    # page and in its marker, so an open tab on it follows that file rather
    # than turn into another one when another file becomes the newest.
    shows = (page_href(pages[path]), page_href(channel_paths(member_channel(channel, path))[1])
             ) if front else None
    folder_assets = assets_folder(ver_path)
    assets = Assets(base, folder_assets, page_href(folder_assets) + "/")
    page, version = build_notes(notes_md, name=os.path.splitext(os.path.basename(path))[0],
                                ver_url=page_href(ver_path), poll_ms=POLL_MS, assets=assets,
                                nav=book_nav(title, entries, path, shows), links=resolve)
    assets.prune()
    return version, write_page(page_path, ver_path, page, version, shows and shows[0],
                               [page_href(pages[p]) for p in paths] if front else None)


def write_front(channel, title, paths, entries, texts):
    """Write the booklet's own page, its newest file's page (the first of
    `entries`, read from `texts`), and the record of what it holds. Its
    file's own warnings were said already. Returns (its version, whether it
    existed), or (None, None) when that file's text is not at hand."""
    version = existed = None
    newest = entries[0]["path"] if entries else None
    if newest in texts:
        with contextlib.redirect_stderr(io.StringIO()):
            version, existed = write_book_page(channel, title, newest, texts[newest], paths,
                                               entries, front=True)
    write_state(book_record_path(channel), {"title": title, "paths": paths, "entries": entries})
    return version, existed


DEPARTED_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<script>location.replace(%(js)s + location.hash);</script>
</head>
<body>
<p>This file is no longer in the booklet. <a href="%(href)s">Go to %(title)s</a>.</p>
</body>
</html>
"""


def write_departed(channel, title, path):
    """A file that has left the booklet `channel`: its page there, if any,
    becomes a step to the booklet's own page, its marker rewritten, so a tab
    on it goes there rather than keep a sidebar that is no longer true. It
    ages out on its own; its copied images go now."""
    page_path, ver_path, _ = channel_paths(member_channel(channel, path))
    if not os.path.exists(page_path):
        return
    href = page_href(channel_paths(channel)[0])
    page = DEPARTED_PAGE % {"title": esc(title), "js": json.dumps(href), "href": esc(href)}
    write_page(page_path, ver_path, page, hashlib.sha1(page.encode("utf-8")).hexdigest()[:16])
    shutil.rmtree(assets_folder(ver_path), ignore_errors=True)


def write_booklet(args, title, recursive, channel, force):
    """Render a booklet: each file to its own page in this booklet, its lone
    page plus the sidebar listing them all, then the booklet's own page,
    showing the newest. Returns (the booklet's page path, its state path, its
    version, existed, the lines naming its member pages)."""
    folder = args[0] if len(args) == 1 else None
    paths, from_folder = booklet_files(args, recursive)
    # Every file is read and checked before anything is written, so a refusal
    # leaves no booklet half rewritten. A file a folder brought in that is
    # not UTF-8 is skipped; one named outright is refused.
    texts = [read_notes(path, force, skip_undecodable=path in from_folder) for path in paths]
    paths, texts = [p for p, t in zip(paths, texts) if t is not None], [
        t for t in texts if t is not None]
    if not paths:
        sys.exit("herald: no readable Markdown files in %s" % " ".join(args))

    channel = channel or book_channel(paths, folder, recursive)
    title = title or booklet_folder_name(paths, folder) or "Booklet"
    held = book_paths(book_record_path(channel))
    # The sidebar is the same on every page, so every entry comes first.
    entries = booklet_order([book_entry(channel, p, md) for p, md in zip(paths, texts)])
    for path, notes_md in zip(paths, texts):
        write_book_page(channel, title, path, notes_md, paths, entries)
    version, existed = write_front(channel, title, paths, entries, dict(zip(paths, texts)))
    for path in held:
        if path not in paths:
            write_departed(channel, title, path)
    members = ["  %s  <- %s" % (channel_paths(member_channel(channel, e["path"]))[0], e["path"])
               for e in entries]
    return channel_paths(channel)[0], channel_paths(channel)[2], version, existed, members


def nav_view(entries):
    """What a sidebar shows of `entries`: two lists alike draw one sidebar."""
    return [tuple(e.get(k) for k in ("href", "title", "date", "mtime", "summary"))
            for e in entries]


def read_quietly(path):
    """A booklet file's text as it is now, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def refresh_booklets(path, notes_md):
    """After a lone render of a file, refresh its page in every booklet that
    holds it, so an open booklet tab stays current. When that changes what
    the sidebar says (the file's title, date, summary or place), every page
    of the booklet is rendered again, the others from their files as they
    are now, so every sidebar agrees; the booklet's own page too whenever it
    shows this file, the newest. Which files a booklet holds is left as it
    is. Returns [(booklet channel, [this file's page in it])]."""
    path = os.path.realpath(path)
    try:
        names = sorted(os.listdir(CACHE_DIR))
    except OSError:
        return []
    done = []
    for name in names:
        if not name.endswith(".book.json"):
            continue
        channel = name[:-len(".book.json")]
        record = read_state(os.path.join(CACHE_DIR, name))
        paths, entries = record.get("paths"), record.get("entries")
        if (not isinstance(paths, list) or not isinstance(entries, list) or path not in paths
                or not os.path.exists(channel_paths(channel)[0])):
            continue
        title = record.get("title") or "Booklet"
        old = booklet_order([e for e in entries if isinstance(e, dict) and e.get("path") in paths])
        texts = {path: notes_md}
        new = booklet_order([e for e in old if e["path"] != path]
                            + [book_entry(channel, path, notes_md)])
        if nav_view(new) != nav_view(old):
            known = {e["path"]: e for e in new}
            for p in paths:
                md = read_quietly(p) if p != path else None
                if md is None:
                    continue
                msg = order_refusal(p, md)
                if msg:
                    # Its own render would refuse it, so this one does not
                    # write it either: its page, and its entry, stay as they were.
                    warn("%s Its page in booklet '%s' was left as it was." % (msg, channel))
                    continue
                texts[p] = md
            new = booklet_order([book_entry(channel, p, texts[p]) if p in texts else known[p]
                                 for p in paths if p in texts or p in known])
        for p, md in texts.items():
            # The others' warnings are not this render's to say.
            with (contextlib.redirect_stderr(io.StringIO()) if p != path
                  else contextlib.nullcontext()):
                write_book_page(channel, title, p, md, paths, new)
        write_front(channel, title, paths, new, texts)
        # Only this file's own page in the booklet counts as its tab there. A
        # tab on the booklet's own page may show another file (one it was
        # loaded with, or one an edited draft holds it on), so it never does.
        done.append((channel, [channel_paths(member_channel(channel, path))[0]]))
    return done


def show(page_path, state_path, version, existed, label, do_open, force_open, members=(),
         booklet=False, elsewhere=()):
    """Say where the page is, and open it when asked, unless a tab already
    shows it. `members` are a booklet's lines for its member pages; for a
    `booklet`, a tab showing any of them is its tab too. `elsewhere` are
    (page, booklet) pairs, each the same file's page in a booklet (never a
    booklet's own page): when no tab shows this page, a tab showing one of
    those is its tab."""
    state = read_state(state_path)
    believed_open = bool(state.get("window_open")) and existed

    print(page_path)
    for line in members:
        print(line)

    if not do_open:
        if believed_open:
            print("herald: updated in place; the open tab refreshes within ~2s")
        else:
            # Say the flag out loud. A long-running session can be acting on
            # cached instructions that predate --open, and this line is what
            # lets it correct itself instead of reporting a page as shown when
            # nothing was ever displayed.
            print("herald: written, not opened. Pass --open when the user asks to see it.")
        return

    # Resolved once and passed on: an invalid config.json warns once.
    route = resolve_browser()
    if not force_open:
        # Only the debug browser can be asked for its tabs. A tab opened
        # elsewhere is invisible to it, so asking would reopen a tab that is
        # still there, and the state is trusted as is. State files that do
        # not record the profile count as debug. Each skip says why on
        # stdout, so a piped command that drops stderr still shows it.
        if believed_open and state.get("profile", "debug") != "debug":
            print("herald: tab already open for %s, opened outside the debug browser, not "
                  "checked. Use --force-open if it was closed." % label)
            return
        targets = debug_targets()
        tab, book = None, None
        if targets is not None:
            tab = (find_book_tab if booklet else find_tab)(targets, page_path)
            for page, name in (elsewhere if tab is None else ()):
                tab = find_tab(targets, page)
                if tab is not None:
                    book = name
                    break
        if tab is not None and uses_debug_edge(*route):
            # A browser that lists the page on the debug port is not yet known
            # to be the debug Edge Dev: edge-debug says so (exit 0, nothing
            # started) or refuses the port, and then nothing is brought
            # forward and the state is left as it was.
            try:
                start_debug_edge()
            except DebugEdgeError as e:
                refuse_debug_edge(file_url(page_path) + HERALD_MARKER, e)
        if tab is not None and book is not None:
            # The reader has this file open in a booklet: that tab shows
            # the same file, just refreshed, so no second tab. This page's
            # own state is left alone: no tab shows it.
            activate(tab)
            print("herald: tab already open for %s as its page in booklet '%s' (found in "
                  "the debug browser on port %s); brought it forward, it refreshes itself. "
                  "No second tab opened." % (label, book, DEBUG_PORT))
            return
        if tab is not None:
            activate(tab)
            if find_tab([tab], page_path) is None:
                # The reader followed a sidebar link to one of the booklet's pages:
                # that tab is the booklet's, refreshed in place, not a
                # closed one to open again.
                print("herald: tab already open for %s, on one of its pages (found in the "
                      "debug browser on port %s); brought it forward, it refreshes itself "
                      "and its sidebar lists the booklet's files."
                      % (label, DEBUG_PORT))
            else:
                print("herald: tab already open for %s (found in the debug browser on port %s); "
                      "brought it forward, it refreshes itself." % (label, DEBUG_PORT))
            if not believed_open:
                write_state(state_path, {"window_open": True, "version": version,
                                         "profile": "debug",
                                         "opened": time.strftime("%Y-%m-%d %H:%M:%S")})
            return
        if believed_open and targets is None:
            # The debug Edge Dev is the only browser this route opens into, so
            # a port that does not answer means the tab went with it: start it
            # and open the page again rather than trust the state. A port that
            # answers but did not list its tabs in time is a busy browser:
            # the state is trusted, as on every other route.
            if not uses_debug_edge(*route) or debug_port_up():
                print("herald: tab already open for %s, not checked: cannot reach the debug "
                      "browser on port %s; trusting the saved tab state. Use --force-open "
                      "if it was closed." % (label, DEBUG_PORT))
                return
            print("herald: the tab for %s was saved as open, but nothing answers on the debug "
                  "port %s, so the debug %s is not running; starting it and opening the page again"
                  % (label, DEBUG_PORT, EDGE_DEV))
        elif believed_open:
            print("herald: the tab for %s was closed; reopening" % label)

    opener, profile = open_in_browser(page_path, route)
    if opener is None:
        print("herald: no browser opener found; open the file above manually", file=sys.stderr)
        return
    print("herald: opened in %s" % opener)
    write_state(state_path, {"window_open": True, "version": version, "profile": profile,
                             "opened": time.strftime("%Y-%m-%d %H:%M:%S")})


if __name__ == "__main__":
    main()
