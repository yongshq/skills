"""A small, dependency-free Markdown subset renderer for herald pages.

Supported: ATX headings, fenced code, unordered/ordered lists (nested),
GFM pipe tables, blockquotes, horizontal rules, paragraphs, the inline
set `code`, **bold**, *italic*, _italic_, ~~strike~~, [text](url), and
![alt](path) for an image or a video. Two fences are components rather than
code: ```stats (tiles, one `value | label | note` per line) and ```compare
(two `path | caption` lines, side by side).

Deliberately not supported: raw HTML passthrough, reference links, footnotes,
setext headings. Input is escaped first, so anything unrecognised renders as
literal text rather than markup.
"""

import contextlib
import html
import re

# A closing run of hashes is dropped only after whitespace: "C#" keeps its own.
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+|(?<=\s)#+)?\s*$")
# An opening fence may carry text after the language ("```bash title=x"); the
# closing one is a bare run of the same character, at least as long. After
# backticks that text may not hold a backtick (CommonMark), so a line that
# opens with inline code ("```npm i``` then run") stays a paragraph.
_FENCE = re.compile(r"^\s*(`{3,}(?!.*`)|~{3,})\s*([\w+-]*)(.*)$")
# A sent fence is our own syntax, a message already sent kept as a record. Its
# attributes are free text that may quote inline code, as a draft fence's
# are, so it is matched before the CommonMark no-backtick rule. "sent" must end
# in whitespace or the line, so "```sent``` is new" stays inline code.
SENT_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*(sent)(?=\s|$)(.*)$")
FENCE_ATTR = re.compile(r'(\w+)="([^"]*)"')
# Fences that hold prose rather than code wrap, as a draft's box does.
PROSE_LANGS = ("", "text", "txt", "plain")
_HR = re.compile(r"^\s*([-*_])\s*(?:\1\s*){2,}$")
_LI = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")

_CODE_SPAN = re.compile(r"`([^`]+)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(\S.*?)\*\*", re.S)
_STRIKE = re.compile(r"~~(\S.*?)~~", re.S)
_ITALIC_STAR = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", re.S)
_ITALIC_UNDER = re.compile(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", re.S)

_SAFE_SCHEME = re.compile(r"^(https?:|mailto:|#|/|\./|\.\./)", re.I)
# An image or video may also name a plain relative path; any other scheme
# (data:, file:, javascript:) is shown as text.
_ANY_SCHEME = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
_WEB = re.compile(r"^https?:", re.I)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg")
VIDEO_EXTS = (".mp4", ".webm", ".mov")

# Where a local image or video goes: herald.py sets a resolver for each page
# it builds, which copies the file beside the page. It is handed the path as
# written and returns None for a missing file, {"note": text} for one it will
# not copy, or {"src", "width", "height"}. Without one, a path is used as is.
_MEDIA = [None]

# Where a link to another page goes: a booklet sets a resolver for each member
# page, handed the path as written (unescaped, no scheme). It returns the
# href of the rendered page for a file in the booklet, else None, and the link
# then renders as it always does.
_LINKS = [None]


@contextlib.contextmanager
def media(resolver):
    saved, _MEDIA[0] = _MEDIA[0], resolver
    try:
        yield
    finally:
        _MEDIA[0] = saved


@contextlib.contextmanager
def links(resolver):
    saved, _LINKS[0] = _LINKS[0], resolver
    try:
        yield
    finally:
        _LINKS[0] = saved


def media_kind(path):
    """"image", "video" or None, by the extension of a path or URL."""
    path = re.sub(r"[?#].*$", "", path).lower()
    if path.endswith(IMAGE_EXTS):
        return "image"
    if path.endswith(VIDEO_EXTS):
        return "video"
    return None


def media_tag(href, alt=""):
    """An <img> or <video> for a path as written (not escaped); a web URL
    becomes a link, never loaded."""
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    if _ANY_SCHEME.match(href) and not _WEB.match(href):
        return esc(alt or href)
    kind = media_kind(href)
    if _WEB.match(href):
        # The page never touches the network, so a web image is a link to
        # it: the alt text, then the URL.
        return '<span class="media-missing">%s, not loaded: %s%s</span>' % (
            {"image": "Web image", "video": "Web video"}.get(kind, "Web link"),
            '%s ' % esc(alt) if alt else "",
            '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
                esc(href), esc(href)))
    if _MEDIA[0] is not None:
        asset = _MEDIA[0](href)
    else:
        asset = {"src": href} if kind else {"note": "Not an image or video"}
    if asset is None:
        return '<span class="media-missing">%s not found: %s</span>' % (
            {"image": "Image", "video": "Video"}.get(kind, "File"), esc(href))
    if asset.get("note"):
        return '<span class="media-missing">%s: %s</span>' % (esc(asset["note"]), esc(href))
    size = ""
    if asset.get("width") and asset.get("height"):
        size = ' width="%d" height="%d"' % (asset["width"], asset["height"])
    if kind == "video":
        label = ' aria-label="%s"' % esc(alt) if alt else ""
        return '<video class="media" src="%s"%s%s controls preload="metadata"></video>' % (
            esc(asset["src"]), label, size)
    return '<img class="media" src="%s" alt="%s"%s>' % (esc(asset["src"]), esc(alt), size)


def _pipes(line):
    return [part.strip() for part in line.split("|")]


def stats_html(items):
    """Stat tiles: items are (value, label, note), label and note optional."""
    tiles = []
    for value, label, note in items:
        tiles.append('<div class="stat"><div class="stat-value">%s</div>%s%s</div>' % (
            inline(value),
            '<div class="stat-label">%s</div>' % inline(label) if label else "",
            '<div class="stat-note">%s</div>' % inline(note) if note else ""))
    return '<div class="stats">%s</div>' % "".join(tiles)


def compare_html(items):
    """Before and after: items are (path, caption), side by side."""
    panes = []
    for n, (path, caption) in enumerate(items):
        if not caption and n < 2:
            caption = ("Before", "After")[n]
        panes.append('<figure class="compare-pane">%s%s</figure>' % (
            media_tag(path, plain(caption)),
            "<figcaption>%s</figcaption>" % inline(caption) if caption else ""))
    return '<div class="compare">%s</div>' % "".join(panes)


def _fence_lines(body, width):
    out = []
    for line in body:
        if line.strip():
            out.append((_pipes(line) + [""] * width)[:width])
    return out


def inline(text):
    """Render inline markup in an already-untrusted string."""
    text = html.escape(text, quote=False)

    stash = []

    def keep(match):
        stash.append(match.group(1))
        return "\x00%d\x00" % (len(stash) - 1)

    text = _CODE_SPAN.sub(keep, text)

    # An image goes in whole, so emphasis never reaches into its path.
    pics = []

    def picture(match):
        pics.append(media_tag(html.unescape(match.group(2)), html.unescape(match.group(1))))
        return "\x02%d\x02" % (len(pics) - 1)

    text = _IMAGE.sub(picture, text)

    def link(match):
        label, href = match.group(1), match.group(2)
        # A page in the same booklet opens in this tab, as the rendered page.
        page = (_LINKS[0](html.unescape(href))
                if _LINKS[0] is not None and not _ANY_SCHEME.match(href) else None)
        if page:
            return '<a href="%s">%s</a>' % (html.escape(page, quote=True),
                                             label or html.escape(href, quote=False))
        if not _SAFE_SCHEME.match(href):
            return match.group(0)
        return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
            html.escape(href, quote=True),
            label or html.escape(href, quote=False),
        )

    text = _LINK.sub(link, text)
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    text = _STRIKE.sub(r"<del>\1</del>", text)
    text = _ITALIC_STAR.sub(r"<em>\1</em>", text)
    text = _ITALIC_UNDER.sub(r"<em>\1</em>", text)

    for i, code in enumerate(stash):
        text = text.replace("\x00%d\x00" % i, "<code>%s</code>" % code)
    for i, pic in enumerate(pics):
        text = text.replace("\x02%d\x02" % i, pic)
    return text


def plain(text):
    """The words a reader sees once inline markup renders: `code`, **bold**,
    _italic_ and [text](url) lose their markers, for places that hold only
    text. The result is not escaped."""
    stash = []

    def keep(match):
        stash.append(match.group(1))
        return "\x00%d\x00" % (len(stash) - 1)

    text = _CODE_SPAN.sub(keep, text)
    text = _IMAGE.sub(lambda m: m.group(1), text)
    text = _LINK.sub(lambda m: m.group(1) or m.group(2)
                     if _SAFE_SCHEME.match(m.group(2)) else m.group(0), text)
    for pattern in (_BOLD, _STRIKE, _ITALIC_STAR, _ITALIC_UNDER):
        text = pattern.sub(r"\1", text)
    for i, code in enumerate(stash):
        text = text.replace("\x00%d\x00" % i, code)
    return text


def _closes(line, mark):
    run = line.strip()
    return bool(run) and set(run) == {mark[0]} and len(run) >= len(mark)


def _cells(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def _alignments(sep):
    out = []
    for cell in _cells(sep):
        left, right = cell.startswith(":"), cell.endswith(":")
        out.append("center" if left and right else "right" if right else "left" if left else None)
    return out


def _collect_list(lines, i):
    items = []
    while i < len(lines):
        line = lines[i]
        match = _LI.match(line)
        if not match or _HR.match(line):
            break
        indent = len(match.group(1).expandtabs(4))
        ordered = match.group(2) not in ("-", "*", "+")
        items.append([indent, ordered, [match.group(3)], match.group(2)[:-1]])
        i += 1
        while i < len(lines):
            nxt = lines[i]
            if not nxt.strip() or (_LI.match(nxt) and not _HR.match(nxt)):
                break
            if len(nxt) - len(nxt.lstrip()) > indent:
                items[-1][2].append(nxt.strip())
                i += 1
            else:
                break
        if i < len(lines) and not lines[i].strip():
            peek = i + 1
            nxt = _LI.match(lines[peek]) if peek < len(lines) else None
            # Only span a blank line when the next item continues the same list:
            # a switch between bulleted and numbered starts a new one.
            if nxt and not _HR.match(lines[peek]) \
                    and (nxt.group(2) not in ("-", "*", "+")) == ordered:
                i = peek
            else:
                break
    return items, i


def _render_list(items):
    out, stack = [], []
    for indent, ordered, text, number in items:
        while stack and indent < stack[-1][0]:
            out.append("</li></%s>" % ("ol" if stack[-1][1] else "ul"))
            stack.pop()
        if stack and indent == stack[-1][0] and ordered != stack[-1][1]:
            out.append("</li></%s>" % ("ol" if stack[-1][1] else "ul"))
            stack.pop()
        if not stack or indent > stack[-1][0]:
            # A numbered list cut off by a code block or paragraph resumes
            # from its written number, as CommonMark has it.
            start = int(number) if ordered else 1
            out.append('<ol start="%d">' % start if start != 1 else "<%s>" % ("ol" if ordered else "ul"))
            stack.append((indent, ordered))
        else:
            out.append("</li>")
        out.append("<li>" + inline(" ".join(text)))
    while stack:
        out.append("</li></%s>" % ("ol" if stack[-1][1] else "ul"))
        stack.pop()
    return "".join(out)


def sent_card(attrs, body):
    """A message already sent, as a draft card reads but not as one: its body
    is literal text that wraps, not a box to edit, and Copy takes it whole.
    Nothing counts it as a draft, so it gates, links and acts on nothing."""
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    head = ['<div class="card-head">']
    if attrs.get("label"):
        head.append('<span class="label">%s</span>' % esc(attrs["label"]))
    if attrs.get("meta"):
        head.append('<span class="meta">%s</span>' % esc(attrs["meta"]))
    head.append('<span class="sent-badge">Sent</span><span class="spacer"></span>'
                '<button data-copy data-raw="%s" type="button">Copy</button></div>' % esc(body))
    note = ('<p class="note-inline">%s</p>' % esc(attrs["note"])) if attrs.get("note") else ""
    return ('<section class="card is-sent">%s%s<div class="sent-body">%s</div></section>'
            % ("".join(head), note, html.escape(body, quote=False)))


def render(text):
    """Render a Markdown subset to HTML."""
    if not text:
        return ""

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, i = [], 0

    while i < len(lines):
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        fence = SENT_FENCE.match(line) or _FENCE.match(line)
        if fence:
            mark, lang = fence.group(1), fence.group(2)
            i += 1
            body = []
            while i < len(lines) and not _closes(lines[i], mark):
                body.append(lines[i])
                i += 1
            i += 1
            if fence.re is SENT_FENCE:
                out.append(sent_card(dict(FENCE_ATTR.findall(fence.group(3))), "\n".join(body)))
                continue
            if lang.lower() == "stats":
                out.append(stats_html(_fence_lines(body, 3)))
                continue
            if lang.lower() == "compare":
                out.append(compare_html(_fence_lines(body, 2)))
                continue
            cls = ' class="lang-%s"' % html.escape(lang, quote=True) if lang else ""
            prose = " is-prose" if lang.lower() in PROSE_LANGS else ""
            # The copy button sits beside the <pre>, not in it, so it stays put
            # while a long line scrolls and never lands in the copied text.
            out.append('<div class="code-block%s"><pre><code%s>%s</code></pre>'
                       '<button class="code-copy" data-copy="code" type="button" '
                       'aria-label="Copy code">Copy</button></div>'
                       % (prose, cls, html.escape("\n".join(body), quote=False)))
            continue

        if _HR.match(line):
            out.append("<hr>")
            i += 1
            continue

        heading = _HEADING.match(line)
        if heading:
            level = min(len(heading.group(1)) + 1, 6)
            out.append("<h%d>%s</h%d>" % (level, inline(heading.group(2)), level))
            i += 1
            continue

        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            header = _cells(line)
            aligns = _alignments(lines[i + 1])
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1

            def cell(tag, value, idx):
                align = aligns[idx] if idx < len(aligns) else None
                style = ' style="text-align:%s"' % align if align else ""
                return "<%s%s>%s</%s>" % (tag, style, inline(value), tag)

            out.append("<div class='table-scroll'><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>" % (
                "".join(cell("th", h, n) for n, h in enumerate(header)),
                "".join("<tr>%s</tr>" % "".join(cell("td", c, n) for n, c in enumerate(r))
                        for r in rows),
            ))
            continue

        if line.lstrip().startswith(">"):
            quoted = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                quoted.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>%s</blockquote>" % render("\n".join(quoted)))
            continue

        if _LI.match(line) and not _HR.match(line):
            items, i = _collect_list(lines, i)
            out.append(_render_list(items))
            continue

        para = []
        while i < len(lines) and lines[i].strip():
            stop = (_HEADING.match(lines[i]) or _FENCE.match(lines[i])
                    or SENT_FENCE.match(lines[i])
                    or _HR.match(lines[i]) or lines[i].lstrip().startswith(">")
                    or (_LI.match(lines[i]) and not _HR.match(lines[i])))
            if stop and para:
                break
            para.append(lines[i].strip())
            i += 1
        if para:
            out.append("<p>%s</p>" % inline("\n".join(para)).replace("\n", "<br>"))

    return "\n".join(out)
