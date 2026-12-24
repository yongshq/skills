"""Recover notes Markdown from an existing herald page.

A one-time migration aid for `herald.py --extract PAGE`: a page rendered from
a JSON payload is the only copy of what it says, and a Markdown file is the
better home for it, since a page rendered from Markdown gets the timeline.
The output is best effort and meant to be reviewed before it goes into the
notes: headings that name a day become
`## YYYY-MM-DD event` dated sections, facts become `**Key:** value` lines or
a list, and every draft box becomes a ```draft fence with its label (and its
gate).
"""

import re
from datetime import datetime
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
ISO = re.compile(r"(?<![\d-])(\d{4}-\d{2}-\d{2})(?![\d-])")
# A Markdown block that must start its own line: a fence, list, table, quote,
# heading, or anything spanning lines.
BLOCK_START = re.compile(r"(?s)^\s*(?:`{3}|~{3}|[-*+]\s|\d{1,9}[.)]\s|\||>|#|.*\n)")


class Node:
    __slots__ = ("tag", "attrs", "kids")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.kids = tag, attrs, []

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def elements(self):
        return [k for k in self.kids if isinstance(k, Node)]

    def find(self, pred):
        for kid in self.elements():
            if pred(kid):
                return kid
            hit = kid.find(pred)
            if hit is not None:
                return hit
        return None

    def text(self):
        # A button's label ("Copy") is page chrome, never the content it sits in.
        return "".join(k if isinstance(k, str) else k.text() for k in self.kids
                       if isinstance(k, str) or k.tag != "button")


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v or "") for k, v in attrs})
        self.stack[-1].kids.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].kids.append(Node(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].kids.append(data)


def parse(src):
    tree = _Tree()
    tree.feed(src)
    tree.close()
    return tree.root


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


def event_date(text):
    """The first ISO date a heading claims as its own.

    "What's new since 2026-09-25" was written later, about what happened
    after that day, so a date behind "since" is not the section's event.
    """
    for m in ISO.finditer(text):
        if re.search(r"\bsince\b", text[:m.start()], re.I):
            return None
        try:
            datetime.strptime(m.group(1), "%Y-%m-%d")
        except ValueError:
            continue
        return m.group(1)
    return None


_DASHES = "\\-\u2013\u2014"


def without_date(text, date):
    """The heading without its date, and without the separators that only
    joined the date in: "Round 3 - DATE: x" is "Round 3: x", "Sent, DATE
    (y)" is "Sent (y)", "Audit (DATE, z)" is "Audit (z)", "State as of DATE"
    is "State"."""
    # The separator before the date goes with it; one after it stays, unless
    # it only follows "(" or the start ("Sent DATE, kept" is "Sent, kept").
    t = re.sub(r"\s*[,%s]?\s*(?:\b(?:as of|as at|on|at|by|from|until)\s+)?(?<![\d-])%s(?![\d-])"
               % (_DASHES, re.escape(date)), " ", text, flags=re.I)
    t = squash(t)
    t = re.sub(r"\(\s*\)", "", t)
    t = re.sub(r"\(\s*,?\s*", "(", t)
    t = re.sub(r"\s*,?\s*\)", ")", t)
    t = re.sub(r"\s*[,%s]\s*:" % _DASHES, ":", t)
    t = re.sub(r"\s+([,:;.])", r"\1", t)
    return re.sub(r"^[\s,:;.%s]+|[\s,:;%s]+$" % (_DASHES, _DASHES), "", squash(t))


def dated_heading(text):
    """`2026-10-05 Follow-up` for "Follow-up 2026-10-05", else as is."""
    text = squash(text)
    date = event_date(text)
    if not date:
        return text, None
    rest = without_date(text, date)
    return ("%s %s" % (date, rest)).strip(), date


def inline(node):
    out = []
    for kid in node.kids:
        if isinstance(kid, str):
            out.append(re.sub(r"\s+", " ", kid))
            continue
        if kid.tag == "button":
            continue
        inner = inline(kid)
        tag = kid.tag
        if tag in ("strong", "b") and inner.strip():
            out.append("**%s**" % inner.strip())
        elif tag in ("em", "i") and inner.strip():
            out.append("*%s*" % inner.strip())
        elif tag in ("del", "s") and inner.strip():
            out.append("~~%s~~" % inner.strip())
        elif tag == "code":
            out.append("`%s`" % kid.text())
        elif tag == "a" and kid.attrs.get("href"):
            out.append("[%s](%s)" % (inner.strip(), kid.attrs["href"]))
        elif tag == "br":
            out.append(" ")
        else:
            out.append(inner)
    return "".join(out)


def fence_for(body, word=""):
    run = max([len(m) for m in re.findall(r"`{3,}", body)] + [2])
    return "`" * (run + 1) + word


def list_lines(node, depth=0):
    lines, n = [], 0
    ordered = node.tag == "ol"
    for li in node.elements():
        if li.tag != "li":
            continue
        n += 1
        head = Node("li", {})
        head.kids = [k for k in li.kids if not (isinstance(k, Node) and k.tag in ("ul", "ol"))]
        marker = "%d." % n if ordered else "-"
        lines.append("%s%s %s" % ("   " * depth, marker, squash(inline(head))))
        for sub in li.elements():
            if sub.tag in ("ul", "ol"):
                lines.extend(list_lines(sub, depth + 1))
    return lines


def table_md(node):
    rows = []
    for tr in _all(node, "tr"):
        cells = [squash(inline(c)).replace("|", "\\|") for c in tr.elements() if c.tag in ("td", "th")]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| %s |" % " | ".join(rows[0]), "|%s|" % "|".join(["---"] * width)]
    out += ["| %s |" % " | ".join(r) for r in rows[1:]]
    return "\n".join(out)


def _all(node, tag):
    found = []
    for kid in node.elements():
        if kid.tag == tag:
            found.append(kid)
        found.extend(_all(kid, tag))
    return found


def blocks(node, shift):
    """Markdown paragraphs for a block container. `shift(level)` maps an
    HTML heading level to the Markdown one."""
    out, loose = [], []

    def flush():
        text = squash("".join(loose))
        if text:
            out.append(text)
        del loose[:]

    for kid in node.kids:
        if isinstance(kid, str):
            loose.append(kid)
            continue
        tag = kid.tag
        if tag in ("strong", "b", "em", "i", "code", "a", "span", "del", "s", "br"):
            wrapper = Node("#", {})
            wrapper.kids = [kid]
            loose.append(inline(wrapper))
            continue
        flush()
        if re.match(r"^h[1-6]$", tag):
            text, _ = dated_heading(kid.text())
            out.append("%s %s" % ("#" * shift(int(tag[1])), text))
        elif tag == "p":
            text = squash(inline(kid))
            if text:
                out.append(text)
        elif tag in ("ul", "ol"):
            out.append("\n".join(list_lines(kid)))
        elif "is-sent" in kid.classes:
            out.append(draft_md(kid, *card_parts(kid), word="sent"))
        elif tag == "pre":
            body = kid.text().strip("\n")
            mark = fence_for(body)
            out.append("%s\n%s\n%s" % (mark, body, mark))
        elif tag == "blockquote":
            inner = "\n\n".join(blocks(kid, shift))
            out.append("\n".join("> " + line if line else ">" for line in inner.split("\n")))
        elif tag == "table":
            out.append(table_md(kid))
        elif tag == "hr":
            out.append("---")
        elif tag in ("script", "style", "textarea", "svg", "button"):
            continue
        else:
            out.extend(blocks(kid, shift))
    flush()
    return [b for b in out if b.strip()]


def draft_md(card, label, meta, word="draft"):
    """A draft card as its fence; with word "sent", a sent card as its own."""
    box = card.find(lambda n: n.tag == "textarea" or "sent-body" in n.classes)
    body = box.text().strip("\n") if box else ""
    note = card.find(lambda n: "note-inline" in n.classes)
    attrs = [("label", label)]
    if meta:
        attrs.append(("meta", meta))
    if note is not None and squash(note.text()):
        attrs.append(("note", squash(note.text())))
    if card.attrs.get("data-gate"):
        attrs.append(("gate", squash(card.attrs["data-gate"])))
    head = " ".join('%s="%s"' % (k, v.replace('"', "'")) for k, v in attrs if v)
    mark = fence_for(body)
    return "%s%s%s\n%s\n%s" % (mark, word, " " + head if head else "", body, mark)


def card_parts(card):
    head = card.find(lambda n: "card-head" in n.classes)
    label_el = head.find(lambda n: "label" in n.classes) if head is not None else None
    meta_el = head.find(lambda n: "meta" in n.classes) if head is not None else None
    label = squash(label_el.text()) if label_el is not None else ""
    meta = squash(meta_el.text()) if meta_el is not None else ""
    return label, meta


def facts_items(card):
    dl = card.find(lambda n: n.tag == "dl")
    items, key = [], None
    for kid in dl.elements() if dl is not None else []:
        if kid.tag == "dt":
            key = squash(kid.text())
        elif kid.tag == "dd" and key is not None:
            items.append((key, squash(inline(kid))))
            key = None
    return items


def page_to_markdown(src):
    root = parse(src)
    wrap = root.find(lambda n: n.tag == "div" and "wrap" in n.classes)
    if wrap is None:
        raise SystemExit('herald: no <div class="wrap">, so not a herald page')
    if wrap.find(lambda n: "note-sec" in n.classes) is not None:
        raise SystemExit("herald: this page was rendered from a Markdown file (--from); that "
                         "file is its source, so edit it instead of extracting")

    title, preamble, facts, body = "", [], [], []
    last = None  # (date, text) of the last ## heading, to fold a card that repeats it
    in_section = False

    def section(text, kind="card"):
        nonlocal last, in_section
        heading, date = dated_heading(text)
        if (kind == "card" and last and date and last[0] == date
                and squash(text).lower().startswith(last[1].lower())):
            body.append("### " + (without_date(text, date) or heading))
            return
        body.append("## " + heading)
        last = (date, squash(text)) if date else None
        in_section = True

    def promote(level):
        return 2 if level <= 3 else min(level - 1, 6)

    def nest(level):
        return 3 if level <= 3 else min(level, 6)

    for node in wrap.elements():
        cls = node.classes
        if node.tag == "header":
            h1 = node.find(lambda n: n.tag == "h1")
            title = squash(h1.text()) if h1 is not None else ""
            for p in node.elements():
                if p.tag == "p" and squash(p.text()):
                    preamble.append(squash(inline(p)))
            continue
        if node.tag in ("footer", "nav", "script", "style"):
            continue

        if "card" in cls:
            label, meta = card_parts(node)

            def card_section(fallback):
                section(label or fallback)
                if meta:
                    body.append("*%s*" % meta)

            if node.find(lambda n: n.tag == "textarea") is not None:
                if not in_section:
                    section("Drafts")
                body.append(draft_md(node, label, meta))
            elif node.find(lambda n: n.tag == "dl") is not None:
                items = facts_items(node)
                if not in_section and not body and not facts:
                    facts.extend("**%s:** %s" % kv for kv in items)
                    if meta:
                        preamble.append("*%s*" % meta)
                else:
                    card_section("Facts")
                    body.append("\n".join("- **%s:** %s" % kv for kv in items))
            elif node.find(lambda n: "steps" in n.classes) is not None:
                card_section("Steps")
                lines = []
                for li in _all(node, "li"):
                    t = li.find(lambda n: "step-title" in n.classes)
                    pill = li.find(lambda n: "pill" in n.classes)
                    detail = li.find(lambda n: "step-detail" in n.classes)
                    line = "- " + squash(t.text() if t is not None else li.text())
                    if pill is not None:
                        line += " (%s)" % squash(pill.text())
                    rest = []
                    if detail is not None:
                        parts = blocks(detail, nest)
                        # Leading one-line paragraphs join the step's line; a fence,
                        # list or table needs a line start, so it and what follows
                        # go after the step as blocks of their own.
                        lead = 0
                        while lead < len(parts) and not BLOCK_START.match(parts[lead]):
                            lead += 1
                        if lead:
                            line += ": " + " ".join(parts[:lead])
                        rest = parts[lead:]
                    lines.append(line)
                    if rest:
                        body.append("\n".join(lines))
                        body.extend(rest)
                        lines = []
                if lines:
                    body.append("\n".join(lines))
            elif node.find(lambda n: n.attrs.get("data-graph") is not None) is not None:
                card_section("Diagram")
                body.append("*(diagram not converted; it is on the original page)*")
            else:
                card_section("Notes")
                doc = node.find(lambda n: "doc" in n.classes) or node
                body.extend(blocks(doc, nest))
        elif re.match(r"^h[1-6]$", node.tag):
            section(node.text(), kind="heading")
        elif "note" in cls:
            body.append(squash(inline(node)))
        else:
            for part in blocks(node, promote):
                if part.startswith("## "):
                    section(part[3:], kind="heading")
                else:
                    body.append(part)

    out = ["# %s" % (title or "Untitled"), ""]
    if facts:
        out += ["\n".join(facts), ""]
    if preamble:
        out += ["\n".join(preamble), ""]
    out.append("\n\n".join(body))
    return "\n".join(out).rstrip() + "\n"
