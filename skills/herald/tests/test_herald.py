"""Tests for herald: pages rendered from Markdown and from JSON payloads, the
browser choice and tab check, and --extract.

Run: python3 -m unittest discover -s skills/herald/tests -v

Standard library only. The timeline itself is built in the browser: the
headless tests at the bottom run it in a Chromium browser when one is found
(HERALD_TEST_BROWSER, a reeve household's browser pick, a Chrome or Chromium
install, or Windows Chrome from WSL), and skip otherwise. The extension trace
needs node, and skips without.
"""

import base64
import contextlib
import datetime
import hashlib
import html
import http.client
import io
import itertools
import json
import math
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import struct
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)

# A test run never writes the real home: HOME and HERALD_HOME point into a
# scratch folder for the whole run. herald reads HERALD_HOME at import, so this
# comes first, and every subprocess inherits it.
# REEVE_HOME too, so no browser choice test ever sees the machine's own reeve
# browser pick. Only the headless tests read that pick, from where it really
# is, to choose the binary they run (headless_browser).
REAL_REEVE_PICK = os.path.join(os.path.abspath(os.path.expanduser(
    os.environ.get("REEVE_HOME") or "~/.reeve")), "config", "browser-chrome")
SCRATCH_HOME = tempfile.mkdtemp(prefix="herald-test-home-")
SAVED_ENV = {name: os.environ.get(name) for name in ("HOME", "HERALD_HOME", "REEVE_HOME")}
os.environ["HOME"] = SCRATCH_HOME
os.environ["HERALD_HOME"] = os.path.join(SCRATCH_HOME, ".herald")
os.environ["REEVE_HOME"] = os.path.join(SCRATCH_HOME, ".reeve")


def tearDownModule():
    for name, value in SAVED_ENV.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    shutil.rmtree(SCRATCH_HOME, ignore_errors=True)


sys.path.insert(0, SKILL)
import extract  # noqa: E402
import herald  # noqa: E402
import markdown  # noqa: E402

# No test starts the user's debug Edge or opens a tab in it: the two calls
# that would are refused for the whole run. DebugEdge puts the real ones back,
# against a stub port and a faked edge-debug.
REAL_DEBUG_EDGE = {name: getattr(herald, name) for name in ("start_debug_edge", "debug_new_tab")}


def _no_real_debug_edge(*args, **kw):
    raise AssertionError("a test reached the real debug Edge Dev")


for _name in REAL_DEBUG_EDGE:
    setattr(herald, _name, _no_real_debug_edge)

# A ticket link only when HERALD_TICKET_URL says where to; tests that want one
# set it, and nothing depends on the caller's environment.
TRACKER = "https://tracker.example.com/browse/"
herald.TICKET_URL = ""


def with_tracker(test):
    saved, herald.TICKET_URL = herald.TICKET_URL, TRACKER
    test.addCleanup(setattr, herald, "TICKET_URL", saved)


NOTES = """# ABC-1042 Shed roof photos

**Outcome:** Asked the supplier 2026-09-29 (roofing).
**Last updated:** 2026-10-05

<!-- Guidance for the writer, not for the page. -->

## Detail

What the job was. *Undated*, so not on the timeline.

## 2026-10-05 Follow-up drafted

Nothing new from the supplier.

```draft label="Follow-up to the supplier" meta="Email" note="Add the order number yourself."
Hello, do we have a delivery date for the ABC-1042 order?
```

## 2026-09-29 Asked the supplier (roofing)

- Out of stock, so ask.

```text
<!-- kept: comments inside code are content -->
```

## 2026-10-01: Relayed the answer, message 819692

```draft label="Reply to the client"
Hello,

**not bold**, <b>not html</b>
```

## Investigation 2026-09-28 (agent)

Date last, still a dated section.

## 2026-10-01 Relayed the answer, message 819692
"""


def quiet(fn, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = fn(*args, **kwargs)
    return result, out.getvalue(), err.getvalue()


def sections(page):
    return re.findall(r'<section class="note-sec"([^>]*)>', page)


COPY_CODE = ('<button class="code-copy" data-copy="code" type="button" '
             'aria-label="Copy code">Copy</button>')


def block(pre, prose=False):
    """A fenced code block as markdown.render emits it: the <pre> and its copy
    button. A prose fence (text or no language) carries is-prose."""
    return '<div class="code-block%s">%s%s</div>' % (" is-prose" if prose else "", pre, COPY_CODE)


unittest.TestCase.longMessage = False


class FromNotes(unittest.TestCase):
    def setUp(self):
        with_tracker(self)
        (self.page, _), _, self.err = quiet(herald.build_notes, NOTES)

    def test_dated_headings_become_anchored_timeline_sections(self):
        self.assertEqual(sections(self.page), [
            ' id="detail"',
            ' id="2026-10-05-follow-up-drafted" data-date="2026-10-05"'
            ' data-event="Follow-up drafted"',
            ' id="2026-09-29-asked-the-supplier-roofing" data-date="2026-09-29"'
            ' data-event="Asked the supplier (roofing)"',
            ' id="2026-10-01-relayed-the-answer-message-819692" data-date="2026-10-01"'
            ' data-event="Relayed the answer, message 819692"',
            ' id="2026-09-28-investigation" data-date="2026-09-28" data-event="Investigation"',
            ' id="2026-10-01-relayed-the-answer-message-819692-2" data-date="2026-10-01"'
            ' data-event="Relayed the answer, message 819692"',
        ])

    def test_the_page_header_is_pinned_on_ticket_pages_only(self):
        sticky = re.compile(r"header\.page \{\s*position: sticky; top: 0;")
        self.assertRegex(self.page, sticky)
        self.assertIn('<header class="page">', self.page)
        self.assertIn("top: var(--herald-head, 0px)", self.page)
        self.assertIn("setProperty('--herald-head'", self.page)
        page, _ = herald.build({"title": "Plan", "blocks": [{"type": "doc", "body": "x"}]})
        self.assertNotRegex(page, sticky)

    def test_section_heading_and_body_render_as_markdown(self):
        self.assertIn("<h3>2026-10-05 Follow-up drafted</h3>", self.page)
        self.assertIn("<em>Undated</em>", self.page)
        self.assertIn("<li>Out of stock, so ask.</li>", self.page)

    def test_draft_fences_become_draft_cards(self):
        self.assertIn('<span class="label">Follow-up to the supplier</span>'
                      '<span class="meta">Email</span>', self.page)
        self.assertIn('<p class="note-inline">Add the order number yourself.</p>', self.page)
        self.assertIn(">Hello, do we have a delivery date for the "
                      "ABC-1042 order?</textarea>", self.page)
        # Draft bodies are literal: no Markdown, and HTML stays escaped text.
        self.assertIn("**not bold**, &lt;b&gt;not html&lt;/b&gt;</textarea>", self.page)
        self.assertEqual(self.page.count("<textarea"), 2)
        self.assertIn("<kbd>Ctrl</kbd>+<kbd>Enter</kbd>", self.page)

    def test_other_fences_stay_code_and_keep_their_comments(self):
        self.assertIn('<pre><code class="lang-text">&lt;!-- kept: comments inside code are '
                      "content --&gt;</code></pre>", self.page)
        self.assertNotIn("Guidance for the writer", self.page)

    def test_a_draft_fence_inside_a_longer_code_fence_is_code(self):
        _, _, secs = herald.parse_notes('# ABC-1\n\n## x\n\n````text\n```draft label="no"\n'
                                       "body\n```\n````\n")
        self.assertEqual([p[0] for p in secs[1]["parts"]], ["md"])
        self.assertIn('```draft label="no"', secs[1]["parts"][0][1])

    def test_a_draft_body_may_hold_a_shorter_fence(self):
        _, _, secs = herald.parse_notes("# ABC-1\n\n````draft label=\"d\"\nsee ```x```\n```\n"
                                       "still body\n````\n")
        self.assertEqual(secs[0]["parts"], [("draft", {"label": "d"},
                                             "see ```x```\n```\nstill body")])

    def test_a_draft_fence_may_carry_backticks_in_its_attributes(self):
        md = ('# ABC-1\n\n## 2026-10-01 Reply\n\n```draft label="x" note="Type the `@team` mention"\n'
              "Hello\n```\n\n## 2026-10-03 Later\n\ntext\n")
        (page, _), _, err = quiet(herald.build_notes, md)
        self.assertEqual(err, "")
        self.assertEqual(page.count("<textarea"), 1)
        self.assertIn('<p class="note-inline">Type the `@team` mention</p>', page)
        self.assertEqual(re.findall(r'data-event="([^"]*)"', page), ["Reply", "Later"])
        self.assertNotIn("<pre>", page)

    def test_leading_bold_keys_become_a_facts_card(self):
        self.assertIn("<dt>Outcome</dt><dd>Asked the supplier 2026-09-29 (roofing).</dd>",
                      self.page)
        self.assertIn("<dt>Last updated</dt>", self.page)

    def test_header_links_the_ticket(self):
        self.assertIn('<h1>ABC-1042 Shed roof <span class="head-last">photos<button', self.page)
        self.assertIn('<a href="https://tracker.example.com/browse/ABC-1042"', self.page)
        self.assertEqual(self.err, "")

    def test_header_copies_the_title_and_the_ticket_link(self):
        self.assertEqual(re.findall(r'<button class="head-copy" data-copy data-raw="([^"]*)"', self.page),
                         ["ABC-1042 Shed roof photos",
                          "https://tracker.example.com/browse/ABC-1042"])
        # The link's button sits between the key and the time stamp.
        self.assertRegex(self.page, r'>ABC-1042</a><button class="head-copy"[^>]*>'
                                    r'<svg class="icon-copy".*?</svg></button>, ')
        # An icon each, no word: the label and tooltip say what it copies.
        self.assertNotRegex(self.page, r'class="head-copy"[^>]*>Copy</button>')
        # Each says what it copies, not just "Copy", to a screen reader.
        self.assertEqual(re.findall(r'class="head-copy"[^>]*aria-label="([^"]*)"', self.page),
                         ["Copy title", "Copy ticket link"])
        # The tab title stays the bare title.
        self.assertIn("<title>ABC-1042 Shed roof photos</title>", self.page)
        page, _ = herald.build({"title": "ABC-1 Plan", "blocks": [{"type": "doc", "body": "x"}]})
        self.assertNotIn("head-copy", page)

    def test_header_copy_raw_is_the_title_as_written(self):
        (page, _), _, _ = quiet(herald.build_notes, '# ABC-7 "Q&A" <fix>\n')
        self.assertIn('data-raw="ABC-7 &quot;Q&amp;A&quot; &lt;fix&gt;"', page)

    def test_no_ticket_key_no_link_copy(self):
        (page, _), _, _ = quiet(herald.build_notes, "# Notes\n\n## 2026-10-05 x\n")
        self.assertEqual(re.findall(r'class="head-copy" data-copy data-raw="([^"]*)"', page), ["Notes"])
        self.assertNotIn("tracker.example.com", page)

    def test_without_a_ticket_url_a_key_is_not_linked(self):
        herald.TICKET_URL = ""
        (page, _), _, err = quiet(herald.build_notes, NOTES)
        self.assertEqual(err, "")
        self.assertNotIn("<a href=", page.split("</header>")[0])
        self.assertEqual(re.findall(r'class="head-copy" data-copy data-raw="([^"]*)"', page),
                         ["ABC-1042 Shed roof photos"])

    def test_timeline_runtime_is_on_the_page(self):
        self.assertIn('id = \'herald-timeline\'', self.page)
        self.assertIn("document.querySelectorAll('.wrap [data-date][id]')", self.page)
        self.assertIn(".tl-flash", self.page)
        # The hash is the tab group extension's marker; the timeline must not move it.
        self.assertNotIn("location.hash", self.page)

    def test_a_title_with_no_ticket_key_is_quiet(self):
        _, _, err = quiet(herald.build_notes, "# Notes\n\n## 2026-10-05 x\n")
        self.assertEqual(err, "")

    def test_impossible_date_is_an_ordinary_section(self):
        (page, _), _, _ = quiet(herald.build_notes, "# ABC-1\n\n## 2026-02-30 Nope\n")
        self.assertEqual(sections(page), [' id="2026-02-30-nope"'])

    def test_a_comment_or_blank_line_before_the_title_keeps_title_and_facts(self):
        for lead in ("<!-- guidance -->\n", "\n"):
            title, facts, secs = herald.parse_notes(lead + "# ABC-1 Title\n\n**Summary:** x\n")
            self.assertEqual((title, facts, secs[0]["parts"]), ("ABC-1 Title", [["Summary", "x"]], []))

    def test_an_empty_fact_keeps_the_facts_after_it(self):
        _, facts, secs = herald.parse_notes("# ABC-1\n\n**Summary:** x\n**Assignee:** \n"
                                           "**Status:** open\n")
        self.assertEqual(facts, [["Summary", "x"], ["Assignee", ""], ["Status", "open"]])
        self.assertEqual(secs[0]["parts"], [])

    def test_a_bold_line_without_a_colon_or_value_is_not_a_fact(self):
        _, facts, secs = herald.parse_notes("# ABC-1\n\n**Heads up**\n")
        self.assertEqual((facts, secs[0]["parts"]), ([], [("md", "**Heads up**")]))

    def test_a_fence_with_an_info_string_closes_where_it_renders(self):
        md = "# ABC-1\n\n## D\n\n```bash title=x\n## not a heading\n```\n\nafter\n"
        _, _, secs = herald.parse_notes(md)
        self.assertEqual([s["heading"] for s in secs[1:]], ["D"])
        (page, _), _, _ = quiet(herald.build_notes, md)
        self.assertIn('<pre><code class="lang-bash">## not a heading</code></pre>', page)
        self.assertIn("<p>after</p>", page)

    def test_section_ids_never_take_the_pages_own(self):
        (page, _), _, _ = quiet(herald.build_notes, "# ABC-2\n\n## Herald timeline\n\nx\n\n"
                                                   "## Herald banner\n\n## Graph overlay\n")
        self.assertEqual(sections(page), [' id="herald-timeline-2"', ' id="herald-banner-2"',
                                          ' id="graph-overlay-2"'])

    def test_timeline_labels_are_plain_text(self):
        (page, _), _, _ = quiet(herald.build_notes,
                                "# ABC-1\n\n## 2026-10-01 Fixed `foo` and **bar** [link](https://x)\n\n"
                                "## 2026-10-02 done ##\n\n## 2026-10-03 C#\n")
        self.assertEqual(re.findall(r'data-event="([^"]*)"', page),
                         ["Fixed foo and bar link", "done", "C#"])
        self.assertIn("<code>foo</code>", page)
        # The section heading agrees with the rail: a hash run closes a heading
        # only after a space.
        self.assertIn("<h3>2026-10-02 done</h3>", page)
        self.assertIn("<h3>2026-10-03 C#</h3>", page)

    def test_a_dated_label_loses_the_separators_that_joined_its_date(self):
        # Every one is a heading shape seen in real notes.
        cases = [
            ("Round 3 - 2026-09-29: the reconnect did save the session",
             "Round 3: the reconnect did save the session"),
            ("Round 2 - 2026-09-28 (agent re-investigation)", "Round 2 (agent re-investigation)"),
            ("Round 3 (2026-10-05, re-investigation)", "Round 3 (re-investigation)"),
            ("Confidence audit (2026-09-17, after being challenged)",
             "Confidence audit (after being challenged)"),
            ("Incident during the write, 2026-09-18: modules set to NULL, restored",
             "Incident during the write: modules set to NULL, restored"),
            ("RESOLVED via the vendor, 2026-09-21: ask 2 needs nobody",
             "RESOLVED via the vendor: ask 2 needs nobody"),
            ("Sent, 2026-09-21 (second round)", "Sent (second round)"),
            ("Code check (web @ 92fad7e, main, 2026-09-11)",
             "Code check (web @ 92fad7e, main)"),
            ("State as of 2026-09-28", "State"),
            ("2026-09-25 \u2014 Deadline missed, chased", "Deadline missed, chased"),
            ("2026-09-25 \u2013 Deadline missed", "Deadline missed"),
            ("2026-09-25 - Deadline missed", "Deadline missed"),
            ("Round 2 - 2026-09-29 (reopened 2026-09-28)", "Round 2 (reopened 2026-09-28)"),
            # A comma after the date still parts what it parted.
            ("Sent 2026-09-22, kept as the record", "Sent, kept as the record"),
            ("What happened (corrected 2026-10-02, second round)",
             "What happened (corrected, second round)"),
        ]
        for heading, label in cases:
            self.assertEqual(herald.heading_date(heading)[1], label, heading)

    def test_a_time_after_the_heading_date_is_carried_as_written(self):
        for heading, time in [("2026-09-30 18:19 Escalated", "18:19"),
                              ("2026-09-30 6:19 PM Replied", "18:19"),
                              ("2026-09-30, at 12:05 am Paged", "00:05"),
                              ("Call 2026-09-30 9:05", "09:05"),
                              ("2026-09-30 Escalated", None),
                              ("2026-09-30 Round 3: 10:30 retry", None),
                              ("2026-09-30 25:00 x", None),
                              ("2026-09-30 13:00 PM x", None)]:
            self.assertEqual(herald.heading_time(heading, "2026-09-30"), time, heading)
        (page, _), _, _ = quiet(herald.build_notes, "# ABC-1\n\n## 2026-09-30 18:19 Escalated\n\n"
                                                   "## 2026-09-29 Investigation\n")
        self.assertEqual(sections(page), [
            ' id="2026-09-30-18-19-escalated" data-date="2026-09-30" data-event="18:19 Escalated"'
            ' data-time="18:19"',
            ' id="2026-09-29-investigation" data-date="2026-09-29" data-event="Investigation"',
        ])

    def test_a_tab_after_the_hashes_is_a_heading(self):
        _, _, secs = herald.parse_notes("# ABC-1\n\n##\t2026-10-01 tab\n\nx\n")
        self.assertEqual([(s["heading"], s["date"], s["event"]) for s in secs[1:]],
                         [("2026-10-01 tab", "2026-10-01", "tab")])

    def test_a_trailing_date_is_a_dated_section(self):
        _, _, secs = herald.parse_notes("# ABC-1\n\n## Investigation 2026-09-29 (agent)\n\n"
                                       "## Supplier reply 2026-09-29\n\n## 2026-09-30 Re-check (agent)\n\n"
                                       "## What's new since 2026-09-25\n")
        self.assertEqual([(s["date"], s["event"]) for s in secs[1:]], [
            ("2026-09-29", "Investigation"), ("2026-09-29", "Supplier reply"),
            ("2026-09-30", "Re-check"), (None, None)])

    def test_same_notes_same_page(self):
        (again, _), _, _ = quiet(herald.build_notes, NOTES)
        strip = lambda p: re.sub(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d \w+ \d{4}, \d\d:\d\d", "",
                                 re.sub(r'version: "[0-9a-f]+"', "", p))
        self.assertEqual(strip(again), strip(self.page))


ACTIONS = """# ABC-1051 Landing pages not created

**Status:** BLOCKED: your two live writes, then the reply goes out.
**Client:** Example Homes Ltd

## Waiting on you

1. [done] Investigated, root cause found.
2. [you] Site settings: re-select the theme `CLASSIC` on the home page, save.
3. [you] Run the two backfill calls (detail in 09:12 section).
   ```bash
   curl -X POST backfill
   ```
4. Check both landing pages load on the live site.

Nothing is posted until step 2 lands.

## 2026-10-15 09:12 Investigation

Found it.

```draft label="To the client" meta="Email" gate="After steps 1-2: CMS save + backfill"
Hello, both pages exist now.
```

```draft label="Score reply"
Score 2.
```
"""


def unstamped(page):
    """A page without its version and stamp, which change on every build."""
    return re.sub(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d \w+ \d{4}, \d\d:\d\d", "",
                  re.sub(r'version: "[0-9a-f]+"', "", page))


def next_rows(page):
    return re.findall(r'<li class="(ns[^"]*)" data-tag="([^"]*)"><span class="ns-num">(\d+)</span>',
                      page)


class WaitingOnYou(unittest.TestCase):
    def setUp(self):
        (self.page, _), _, self.err = quiet(herald.build_notes, ACTIONS)

    def test_the_card_sits_right_under_the_facts_and_off_the_timeline(self):
        facts = self.page.index('<dl class="facts">')
        card = self.page.index('<section class="card next-steps"')
        first_section = self.page.index('<section class="note-sec"')
        self.assertLess(facts, card)
        self.assertLess(card, first_section)
        self.assertIn('<section class="card next-steps" id="waiting-on-you"'
                      ' aria-label="Waiting on you">', self.page)
        self.assertIn('<span class="label">Waiting on you</span>', self.page)
        self.assertNotIn('class="note-sec" id="waiting-on-you"', self.page)
        self.assertEqual(len(sections(self.page)), 1)
        self.assertEqual(self.err, "")

    def test_steps_are_numbered_with_a_pill_per_tag_and_the_first_open_one_is_now(self):
        self.assertEqual(next_rows(self.page), [
            ("ns ns-done", "done", "1"),
            ("ns ns-you is-now", "you", "2"),
            ("ns ns-you", "you", "3"),
            ("ns ns-you", "you", "4"),
        ])
        self.assertEqual(self.page.count('<span class="ns-now">now</span>'), 1)
        self.assertIn("re-select the theme <code>CLASSIC</code>", self.page)
        self.assertIn('<span class="count">1 of 4 done</span>', self.page)

    def test_an_indented_block_stays_with_its_step_and_loose_text_follows_the_list(self):
        self.assertIn('<div class="step-detail"><div class="code-block"><pre><code class="lang-bash">'
                      "curl -X POST backfill</code></pre>", self.page)
        self.assertIn('<div class="ns-extra"><p>Nothing is posted until step 2 lands.</p></div>',
                      self.page)

    def test_the_old_next_steps_heading_renders_identically(self):
        for heading in ("## Next steps", "## next steps:", "## WAITING ON YOU:"):
            md = ACTIONS.replace("## Waiting on you", heading)
            (page, _), _, err = quiet(herald.build_notes, md)
            self.assertEqual(unstamped(page), unstamped(self.page), heading)
            self.assertEqual(err, "")

    def test_send_and_wait_steps_are_left_out(self):
        steps = ('4. [wait: client] confirms the pages exist.\n'
                 '5. [send] email "To the client" (only after 1-2).\n'
                 '6. [WAIT] supplier answers.\n7. Check both')
        for heading in ("## Waiting on you", "## Next steps"):
            md = ACTIONS.replace("4. Check both", steps).replace("## Waiting on you", heading)
            (page, _), _, err = quiet(herald.build_notes, md)
            self.assertEqual(unstamped(page), unstamped(self.page), heading)
            for absent in ('class="ns ns-send', 'class="ns ns-wait', 'class="ns-draft"',
                           "confirms the pages exist"):
                self.assertNotIn(absent, page)
            self.assertEqual(err, "")

    def test_with_no_step_of_yours_there_is_no_card_and_no_back_link(self):
        steps = ('1. [send] email "To the client".\n2. [wait: supplier] answers.\n\n'
                 'Nothing is posted yet.\n')
        for heading in ("## Waiting on you", "## Next steps"):
            md = re.sub(r"## Waiting on you\n\n.*?(?=\n## 2026)", heading + "\n\n" + steps,
                        ACTIONS, flags=re.S)
            (page, _), _, err = quiet(herald.build_notes, md)
            for absent in ('class="card next-steps"', "waiting-on-you", 'class="gate-back"',
                           'class="ns-list"', "Nothing is posted yet", "data-tag="):
                self.assertNotIn(absent, page, heading)
            self.assertIn('<span class="gate-text">After steps 1-2: CMS save + backfill</span></div>',
                          page)
            self.assertEqual(len(sections(page)), 1)
            self.assertEqual(err, "")

    def test_an_untagged_step_is_yours(self):
        self.assertIn('<li class="ns ns-you" data-tag="you"><span class="ns-num">4</span>'
                      '<span class="ns-pill">you</span>', self.page)

    def test_an_indented_sub_list_stays_with_its_step(self):
        md = ("# ABC-1 x\n\n## Next steps\n\n1. [you] CMS save\n   - open the site settings\n"
              "   - pick CLASSIC\n2. [send] email \"To the client\"\n")
        items, extra = herald.next_steps_items(md.split("## Next steps\n\n")[1])
        self.assertEqual([(it["tag"], it["title"]) for it in items],
                         [("you", "CMS save"), ("send", 'email "To the client"')])
        self.assertEqual(items[0]["detail"], "- open the site settings\n- pick CLASSIC")
        self.assertEqual(extra, "")
        (page, _), _, _ = quiet(herald.build_notes, md)
        self.assertEqual(next_rows(page), [("ns ns-you is-now", "you", "1")])
        self.assertIn('<span class="count">0 of 1 done</span>', page)
        self.assertIn("<li>pick CLASSIC</li>", page)

    def test_an_indented_list_keeps_its_own_indent_as_the_top(self):
        items, _ = herald.next_steps_items(" 1. [you] a\n    - sub\n 2. [done] b\n")
        self.assertEqual([it["tag"] for it in items], ["you", "done"])
        self.assertEqual(items[0]["detail"], "- sub")

    def test_all_done_marks_nothing_now(self):
        md = "# ABC-1 x\n\n## Next steps\n\n1. [done] a\n2. [DONE] b\n"
        (page, _), _, _ = quiet(herald.build_notes, md)
        self.assertNotIn(" is-now", page)
        self.assertEqual([r[1] for r in next_rows(page)], ["done", "done"])

    def test_both_themes_define_the_pill_colours(self):
        light, dark = herald.ACTION_CSS.split("@media (prefers-color-scheme: dark)", 1)
        for token in ("--warn:", "--warn-soft:", "--info:", "--info-soft:"):
            self.assertIn(token, light)
            self.assertIn(token, dark)

    def test_a_page_with_no_waiting_on_you_has_none_of_it(self):
        (page, _), _, _ = quiet(herald.build_notes, NOTES)
        for absent in ("next-steps", "waiting-on-you", "Waiting on you", "ns-list", "--warn",
                       'class="state', "data-gate"):
            self.assertNotIn(absent, page)


class GateLinks(unittest.TestCase):
    """A gated draft's "Do first" banner links back up to Waiting on you."""

    def setUp(self):
        (self.page, _), _, self.err = quiet(herald.build_notes, ACTIONS)

    def test_the_gate_banner_links_back_to_waiting_on_you(self):
        self.assertIn('<span class="gate-text">After steps 1-2: CMS save + backfill</span>'
                      '<a class="gate-back" href="#waiting-on-you">Waiting on you</a></div>',
                      self.page)

    def test_a_gated_payload_draft_has_no_back_link(self):
        page, _ = herald.build({"blocks": [{"label": "To the client", "gate": "After x", "body": "Hi"}]})
        self.assertNotIn('class="gate-back"', page)
        self.assertNotIn(' id="draft-', page)

    def test_a_gated_head_keeps_copy_on_its_line(self):
        self.assertIn(".card.is-gated .card-head { flex-wrap: nowrap; }", herald.ACTION_CSS)
        wide = herald.ACTION_CSS.split("@media (max-width: 600px)", 1)[0]
        self.assertIn(".card.is-gated .card-head .label { flex-shrink: 0; }", wide)
        self.assertIn('<span class="meta" title="Email">Email</span>', self.page)

    def test_a_narrow_gated_head_gives_the_label_its_own_line(self):
        narrow = herald.ACTION_CSS.split("@media (max-width: 600px)", 1)[1]
        self.assertIn(".card.is-gated .card-head { flex-wrap: wrap; }", narrow)
        self.assertIn(".card.is-gated .card-head .label { flex-basis: 100%; white-space: normal; }",
                      narrow)
        self.assertIn(".card.is-gated .card-head .meta { display: none; }", narrow)

    def test_a_narrow_step_keeps_its_pill_a_tag_not_a_bar(self):
        narrow = herald.ACTION_CSS.split("@media (max-width: 600px)", 1)[1]
        self.assertIn(".ns-pill { justify-self: start; }", narrow)

    def test_send_target_picks_the_earliest_of_equal_length_labels(self):
        # set order changes with the hash seed; the pick must not
        script = ("import sys; sys.path.insert(0, %r); import herald; "
                  "print(herald.send_target('Reply A then Reply B', {'reply b', 'reply a'}))"
                  % os.path.dirname(os.path.abspath(herald.__file__)))
        picks = {subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                env=dict(os.environ, PYTHONHASHSEED=str(seed))).stdout
                 for seed in range(1, 7)}
        self.assertEqual(picks, {"(0, 7, 'reply a')\n"})

    def test_jumps_leave_the_location_hash_alone(self):
        self.assertIn(herald.ACTION_JS, self.page)
        self.assertIn("closest('a.ns-draft, a.gate-back')", herald.ACTION_JS)
        self.assertIn("e.preventDefault();", herald.ACTION_JS)
        self.assertIn("scrollIntoView({ behavior: 'smooth', block: 'start' })", herald.ACTION_JS)
        self.assertNotIn("location", herald.ACTION_JS.split("*/", 1)[1])
        (plain, _), _, _ = quiet(herald.build_notes, NOTES)
        self.assertNotIn(herald.ACTION_JS, plain)


class StatusBanner(unittest.TestCase):
    def render(self, status):
        (page, _), _, _ = quiet(herald.build_notes, "# ABC-1 x\n\n**Status:** %s\n**Client:** C\n" % status)
        return page

    def test_each_state_gets_its_banner(self):
        for status, cls, rest in (("READY", "st-ready", ""),
                                  ("BLOCKED: your two writes", "st-blocked", "your two writes"),
                                  ("WAITING: on the supplier", "st-waiting", "on the supplier"),
                                  ("waiting - reporter", "st-waiting", "reporter")):
            page = self.render(status)
            self.assertIn('<div class="state %s" data-key="Status" data-value="%s">'
                          '<span class="state-word">%s</span><span class="state-text">%s</span></div>'
                          % (cls, html.escape(status), cls[3:].upper(), rest), page)
            self.assertIn("<dt>Client</dt>", page)
            self.assertNotIn("<dt>Status</dt>", page)

    def test_any_other_status_stays_an_ordinary_fact(self):
        page = self.render("Posted, comment `817950`")
        self.assertIn("<dt>Status</dt>", page)
        self.assertNotIn('class="state', page)
        self.assertNotIn("--warn", page)

    def test_payload_facts_are_left_alone(self):
        page, _ = herald.build({"blocks": [{"type": "facts", "items": [["Status", "BLOCKED: x"]]}]})
        self.assertIn("<dt>Status</dt>", page)
        self.assertNotIn('class="state', page)


class DraftGate(unittest.TestCase):
    def setUp(self):
        (self.page, _), _, _ = quiet(herald.build_notes, ACTIONS)

    def test_a_gated_draft_says_what_comes_first_above_its_card(self):
        card = re.search(r'<section class="card is-gated"[^>]*>(.*?)</section>', self.page, re.S)
        self.assertIsNotNone(card)
        self.assertIn('data-gate="After steps 1-2: CMS save + backfill"', card.group(0))
        inner = card.group(1)
        self.assertLess(inner.index('<div class="gate" role="note"><span class="gate-word">Do first'
                                    '</span><span class="gate-text">After steps 1-2: CMS save + backfill'),
                        inner.index('<div class="card-head">'))
        self.assertIn('<button data-copy data-gated title="Do first: After steps 1-2: CMS save + '
                      'backfill" type="button">Copy</button>', inner)

    def test_an_ungated_draft_is_unchanged(self):
        self.assertEqual(self.page.count('class="card is-gated"'), 1)
        self.assertIn('<section class="card">\n<div class="card-head"><span class="label">'
                      'Score reply</span>', self.page)

    def test_a_payload_draft_takes_a_gate_key(self):
        page, _ = herald.build({"blocks": [
            {"label": "To the client", "meta": "Email", "gate": "After the `CMS` save", "body": "Hi"},
            {"label": "Plain", "body": "Hi"}]})
        self.assertIn('data-gate="After the `CMS` save"', page)
        self.assertIn('<span class="gate-text">After the <code>CMS</code> save</span>', page)
        self.assertIn("button[data-gated]::after", page)
        self.assertEqual(page.count("data-gated "), 1)

    def test_a_payload_without_gates_carries_no_gate_css(self):
        page, _ = herald.build({"blocks": [{"label": "Plain", "body": "Hi"}]})
        for absent in ("data-gated", "is-gated", "--warn"):
            self.assertNotIn(absent, page)


class ActionsRoundTrip(unittest.TestCase):
    """--extract gives back the gate attribute. Waiting on you and the Status banner exist
    only on --from pages, which --extract refuses: their notes are the source."""

    def test_gate_survives_extract_from_a_payload_page(self):
        page, _ = herald.build({"title": "ABC-1 x", "blocks": [
            {"label": "To the client", "meta": "Email", "gate": "After steps 1-2", "body": "Hello client"}]})
        md = extract.page_to_markdown(page)
        self.assertIn('```draft label="To the client" meta="Email" gate="After steps 1-2"\nHello client\n```', md)
        (back, _), _, _ = quiet(herald.build_notes, md)
        self.assertIn('data-gate="After steps 1-2"', back)


class OtherPagesUnchanged(unittest.TestCase):
    """Only --from pages get the timeline; a payload page renders as before."""

    def test_payload_page_has_no_timeline_or_anchors(self):
        page, _ = herald.build({"title": "Plan", "blocks": [
            {"type": "doc", "label": "Findings 2026-10-05", "body": "## 2026-10-05 x"},
            {"label": "To the supplier", "body": "hi"},
        ]})
        for absent in ("herald-timeline", "data-date", "tl-flash", "note-sec", 'id="'):
            self.assertNotIn(absent, page)


class Fences(unittest.TestCase):
    """markdown.render, which payload pages share: a fence closes on a bare run
    of its own character, at least as long, as CommonMark has it."""

    def test_inline_triple_backticks_open_no_fence(self):
        self.assertEqual(markdown.render("```npm i``` then run\n\n## Next\n\nmore"),
                         "<p>``<code>npm i</code>`` then run</p>\n<h3>Next</h3>\n<p>more</p>")

    def test_a_longer_fence_holds_a_shorter_one(self):
        self.assertEqual(markdown.render("````md\n```js\nx\n```\n````\nafter"),
                         block('<pre><code class="lang-md">```js\nx\n```</code></pre>') + "\n<p>after</p>")

    def test_backticks_do_not_close_a_tilde_fence(self):
        self.assertEqual(markdown.render("~~~\na\n```\nb\n~~~\nafter"),
                         block("<pre><code>a\n```\nb</code></pre>", prose=True) + "\n<p>after</p>")

    def test_a_closer_with_a_language_does_not_close(self):
        self.assertEqual(markdown.render("```py\na\n```js\nb\n```\nafter"),
                         block('<pre><code class="lang-py">a\n```js\nb</code></pre>') + "\n<p>after</p>")

    def test_an_info_string_after_the_language(self):
        self.assertEqual(markdown.render("```bash title=x\n## h\n```\nafter"),
                         block('<pre><code class="lang-bash">## h</code></pre>') + "\n<p>after</p>")

    def test_a_payload_doc_renders_the_same_fences(self):
        page, _ = herald.build({"title": "Plan", "blocks": [{"type": "doc", "label": "d", "body":
            "```npm i``` then run\n\n## Next\n\n````md\n```js\nx\n```\n````\n\n"
            "~~~\na\n```\n~~~\n\n```py\nb\n```js\n```\n\nend"}]})
        self.assertIn("<h3>Next</h3>", page)
        self.assertIn('<pre><code class="lang-md">```js\nx\n```</code></pre>', page)
        self.assertIn("<pre><code>a\n```</code></pre>", page)
        self.assertIn('<pre><code class="lang-py">b\n```js</code></pre>', page)
        self.assertIn("<p>end</p>", page)

    def test_notes_keep_their_sections_after_inline_triple_backticks(self):
        md = "# ABC-1\n\n## A\n\n```npm i``` then run\n\n## 2026-10-01 B\n"
        (page, _), _, err = quiet(herald.build_notes, md)
        self.assertEqual(err, "")
        self.assertIn('data-event="B"', page)


class CodeCopy(unittest.TestCase):
    """Every rendered code block carries its own copy button; a draft keeps
    the one in its card head and gets no second."""

    def copy_buttons(self, page):
        return re.findall(r"<button[^>]*data-copy[^>]*>", page)

    def test_a_notes_page_gives_each_code_block_a_button(self):
        with_tracker(self)
        (page, _), _, _ = quiet(herald.build_notes, NOTES)
        self.assertIn(block('<pre><code class="lang-text">&lt;!-- kept: comments inside code are '
                            "content --&gt;</code></pre>", prose=True), page)
        # One code block and two drafts: three buttons, one per container,
        # beside the header's two for the title and the ticket link.
        self.assertEqual(page.count(COPY_CODE), 1)
        self.assertEqual(len(self.copy_buttons(page)), 5)

    def test_a_payload_page_gives_each_code_block_a_button(self):
        page, _ = herald.build({"title": "Plan", "blocks": [
            {"type": "doc", "label": "d", "body": "```sql\nSELECT 1;\n```\n\n~~~\nb\n~~~"},
            {"type": "doc", "body": "```\nc\n```"},
            {"type": "steps", "items": [{"title": "t", "detail": "```\nd\n```"}]},
            {"label": "To the supplier", "body": "```\nnot code, a draft\n```"},
        ]})
        self.assertIn(block('<pre><code class="lang-sql">SELECT 1;</code></pre>'), page)
        self.assertEqual(page.count(COPY_CODE), 4)
        # The draft's body stays text in its textarea, with its one head button.
        self.assertIn("```\nnot code, a draft\n```</textarea>", page)
        self.assertEqual(len(self.copy_buttons(page)), 5)

    def test_the_button_never_lands_in_the_code(self):
        out = markdown.render("```\n<b>&amp;</b>\n```")
        self.assertIn("<pre><code>&lt;b&gt;&amp;amp;&lt;/b&gt;</code></pre><button", out)


LONG = ("Hello, following up on the settings change: " * 8).strip()

SENT_NOTES = """# ABC-1060 Sent record

## Waiting on you
1. [you] Save the CMS change.
2. [send] Send "Follow-up to the builder"

## 2026-10-16 00:14 Follow-up posted

Before.

```sent label="Follow-up to the builder" meta="Email" note="Sent as message 820001"
%s
```

After.

```draft label="Follow-up to the builder" meta="Email" gate="After step 1"
Hello, done.
```
""" % LONG


class ProseFences(unittest.TestCase):
    """A text or bare fence holds prose: it wraps in a draft's font. Code
    fences stay as they were."""

    def test_text_and_bare_fences_wrap_and_code_does_not(self):
        for fence in ("text", "txt", "plain", "TEXT", ""):
            out = markdown.render("```%s\n%s\n```" % (fence, LONG))
            self.assertTrue(out.startswith('<div class="code-block is-prose"><pre>'), fence)
        for fence in ("sql", "bash", "json", "py"):
            out = markdown.render("```%s\nSELECT 1;\n```" % fence)
            self.assertEqual(out, block('<pre><code class="lang-%s">SELECT 1;</code></pre>' % fence))

    def test_a_prose_fence_brings_the_wrap_css(self):
        (page, _), _, _ = quiet(herald.build_notes, "# ABC-1\n\n## x\n\n```text\n%s\n```\n" % LONG)
        css = re.search(r"\.code-block\.is-prose pre \{([^}]*)\}", page)
        self.assertIsNotNone(css)
        for rule in ("white-space: pre-wrap", "overflow-wrap: anywhere", "overflow-x: visible"):
            self.assertIn(rule, css.group(1))
        # The draft's box font: the body stack at 15px, not the monospace one.
        font = re.search(r"\.code-block\.is-prose pre code, \.sent-body \{([^}]*)\}", page).group(1)
        self.assertIn("font-family: ui-sans-serif", font)
        self.assertIn("font-size: 15px", font)

    def test_a_page_without_prose_or_sent_fences_is_unchanged(self):
        for page in (herald.build({"blocks": [{"type": "doc", "body": "```sql\nSELECT 1;\n```"},
                                             {"label": "To M", "body": "hi"}]})[0],
                     quiet(herald.build_notes, "# ABC-1\n\n## x\n\n```bash\nls\n```\n")[0][0]):
            for absent in ("is-prose", "is-sent", "sent-badge", "sent-body"):
                self.assertNotIn(absent, page)


class SentFences(unittest.TestCase):
    """A sent fence is a record of a message already sent: it reads as a
    draft card does, with a Sent badge, and counts as no draft."""

    def setUp(self):
        (self.page, _), _, self.err = quiet(herald.build_notes, SENT_NOTES)

    def test_it_renders_as_a_read_only_card_with_a_sent_badge(self):
        self.assertEqual(self.err, "")
        card = re.search(r'<section class="card is-sent">(.*?)</section>', self.page, re.S).group(1)
        self.assertIn('<span class="label">Follow-up to the builder</span><span class="meta">Email</span>'
                      '<span class="sent-badge">Sent</span>', card)
        self.assertIn('<p class="note-inline">Sent as message 820001</p>', card)
        self.assertIn('<button data-copy data-raw="%s" type="button">Copy</button>' % LONG, card)
        self.assertIn('<div class="sent-body">%s</div>' % LONG, card)
        self.assertNotIn("<textarea", card)
        css = re.search(r"\n  \.sent-body \{([^}]*)\}", self.page).group(1)
        self.assertIn("white-space: pre-wrap", css)

    def test_it_stays_in_source_order_in_its_section(self):
        sec = re.search(r'<section class="note-sec" id="2026-10-16[^"]*"[^>]*>(.*?)\n</section>',
                        self.page, re.S).group(1)
        order = [sec.index(s) for s in ("<p>Before.</p>", "is-sent", "<p>After.</p>", "<textarea")]
        self.assertEqual(order, sorted(order))

    def test_it_is_not_a_draft_and_no_send_link_targets_it(self):
        self.assertEqual(self.page.count("<textarea"), 1)
        _, _, secs = herald.parse_notes(SENT_NOTES)
        self.assertEqual([p[0] for p in secs[2]["parts"]], ["md", "draft"])
        # The [send] step is left out of the card; the anchor goes to the draft only.
        self.assertNotIn('<section class="card is-sent" id=', self.page)

    def test_alone_it_makes_no_draft_footer_gate_or_action_css(self):
        md = '# ABC-1\n\n## 2026-10-16 Sent\n\n```sent label="To the supplier"\nHi\n```\n'
        (page, _), _, _ = quiet(herald.build_notes, md)
        for absent in ("<textarea", "<kbd>Ctrl</kbd>", "data-gated", "--warn", "ns-draft"):
            self.assertNotIn(absent, page)
        self.assertIn("sent-badge", page)

    def test_a_label_only_a_sent_card_has_gets_no_anchor_or_link(self):
        md = SENT_NOTES.replace("```draft", "```sent")
        (page, _), _, _ = quiet(herald.build_notes, md)
        self.assertEqual(page.count('<section class="card is-sent">'), 2)
        self.assertNotIn('<a class="ns-draft"', page)
        self.assertNotIn('id="draft-', page)
        self.assertNotIn("<textarea", page)

    def test_it_may_carry_backticks_in_its_attributes(self):
        md = ('# ABC-1\n\n## 2026-10-01 Reply\n\n```sent label="x" note="Typed the `@team` mention"\n'
              "Hello\n```\n\n## 2026-10-03 Later\n\ntext\n")
        (page, _), _, err = quiet(herald.build_notes, md)
        self.assertEqual(err, "")
        self.assertIn('<p class="note-inline">Typed the `@team` mention</p>', page)
        self.assertEqual(re.findall(r'data-event="([^"]*)"', page), ["Reply", "Later"])
        self.assertNotIn("<pre>", page)

    def test_inline_triple_backticks_open_no_sent_or_draft_card(self):
        for word in ("sent", "draft"):
            self.assertEqual(markdown.render("```%s``` is the new fence.\n\nNext para." % word),
                             "<p>``<code>%s</code>`` is the new fence.</p>\n<p>Next para.</p>" % word)
            md = "# ABC-1\n\n## A\n\n```%s``` is the new fence.\n\n## 2026-10-01 B\n" % word
            (page, _), _, err = quiet(herald.build_notes, md)
            self.assertEqual(err, "")
            self.assertIn('data-event="B"', page)
            for absent in ("is-sent", "<textarea"):
                self.assertNotIn(absent, page)
        self.assertIn('<section class="card is-sent">',
                      markdown.render('```sent label="x"\nHi\n```\n\nNext para.'))

    def test_a_payload_doc_renders_it_and_counts_no_draft(self):
        page, _ = herald.build({"title": "ABC-1 x", "blocks": [
            {"type": "doc", "body": '## Sent\n\n```sent label="To the supplier" meta="Chat"\nHi\n```'}]})
        self.assertIn('<section class="card is-sent">', page)
        self.assertNotIn("<textarea", page)
        self.assertNotIn("<kbd>Ctrl</kbd>", page)

    def test_extract_gives_it_back_as_a_sent_fence_not_a_draft(self):
        page, _ = herald.build({"title": "ABC-1 x", "blocks": [
            {"type": "doc", "body": '```sent label="To the supplier" meta="Chat"\nHello supplier\n```'},
            {"label": "To the client", "body": "Hello client"}]})
        md = extract.page_to_markdown(page)
        self.assertIn('```sent label="To the supplier" meta="Chat"\nHello supplier\n```', md)
        self.assertEqual(re.findall(r"^```draft label=\"([^\"]*)\"", md, re.M), ["To the client"])
        (back, _), _, _ = quiet(herald.build_notes, md)
        self.assertEqual(back.count("<textarea"), 1)
        self.assertEqual(back.count('class="card is-sent"'), 1)


class ListNumbers(unittest.TestCase):
    """An ordered list keeps its written start number, so steps split up by
    code blocks still read 1, 2, 3."""

    def numbers(self, out):
        shown = []
        for start, items in re.findall(r'<ol(?: start="(\d+)")?>(.*?)</ol>', out, re.S):
            first = int(start or 1)
            shown += range(first, first + items.count("<li>"))
        return shown

    def test_steps_split_by_code_blocks_count_on(self):
        out = markdown.render("1. Confirm the row\n\n```sql\nSELECT 1;\n```\n\nResult: one row.\n\n"
                              "2. Backup\n\n```sql\nSELECT 2;\n```\n\n3. Write\n\n```sql\nSELECT 3;\n```")
        self.assertEqual(self.numbers(out), [1, 2, 3])
        self.assertIn('<ol start="2"><li>Backup</li></ol>', out)

    def test_a_contiguous_list_counts_from_one(self):
        out = markdown.render("1. a\n2. b\n3. c")
        self.assertEqual(out, "<ol><li>a</li><li>b</li><li>c</li></ol>")
        self.assertEqual(self.numbers(out), [1, 2, 3])

    def test_a_list_written_from_five_starts_at_five(self):
        out = markdown.render("5. e\n6. f")
        self.assertEqual(out, '<ol start="5"><li>e</li><li>f</li></ol>')
        self.assertEqual(self.numbers(out), [5, 6])


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-cli-")
        self.notes = os.path.join(self.dir, "ABC-1042.md")
        with open(self.notes, "w", encoding="utf-8") as fh:
            fh.write(NOTES)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_herald(self, *args):
        env = dict(os.environ, HOME=self.dir, HERALD_HOME=os.path.join(self.dir, "home"),
                   CLAUDE_CODE_SESSION_ID="test")
        for name in ("HERALD_TICKET_URL", "HERALD_BROWSER", "HERALD_DEBUG_PORT"):
            env.pop(name, None)
        return subprocess.run([sys.executable, os.path.join(SKILL, "herald.py")] + list(args),
                              capture_output=True, text=True, env=env)

    def test_a_markdown_file_is_one_channel_keyed_by_its_path(self):
        # NOTES is out of order on purpose, for the timeline sort.
        res = self.run_herald(self.notes, "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        page_path, said = res.stdout.splitlines()
        self.assertEqual(os.path.dirname(page_path), os.path.join(self.dir, "home", "pages"))
        self.assertRegex(os.path.basename(page_path), r"^md-abc-1042-[0-9a-f]{8}\.html$")
        self.assertIn("written, not opened", said)
        with open(page_path, encoding="utf-8") as fh:
            page = fh.read()
        self.assertEqual(len(sections(page)), 6)
        self.assertIn("id = 'herald-timeline'", page)
        # --from names the same file, so the same page; the same name in
        # another folder is another page.
        self.assertEqual(self.run_herald("--from", self.notes, "--force").stdout.splitlines()[0],
                         page_path)
        other = os.path.join(self.dir, "elsewhere", "ABC-1042.md")
        os.makedirs(os.path.dirname(other))
        shutil.copy(self.notes, other)
        self.assertNotEqual(self.run_herald(other, "--force").stdout.splitlines()[0], page_path)

    def test_a_json_payload_goes_to_the_session_channel(self):
        payload = os.path.join(self.dir, "plan.json")
        with open(payload, "w", encoding="utf-8") as fh:
            json.dump({"title": "Plan", "blocks": [{"type": "doc", "body": "x"}]}, fh)
        res = self.run_herald(payload)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines()[0],
                         os.path.join(self.dir, "home", "pages", "s-test.html"))

    def test_a_missing_file_says_so(self):
        res = self.run_herald(os.path.join(self.dir, "nope.md"))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot read", res.stderr)

    def test_from_writes_the_page_and_its_reload_marker(self):
        out = os.path.join(self.dir, "herald", "2026-09-29-abc-1042.html")
        os.makedirs(os.path.dirname(out))
        # NOTES is out of order on purpose, for the timeline sort.
        res = self.run_herald("--from", self.notes, "--out", out, "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(out, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn('verUrl: ".herald/2026-09-29-abc-1042.ver.js", pollMs: 1500', page)
        version = re.search(r'version: "([0-9a-f]{16})"', page).group(1)
        with open(os.path.join(self.dir, "herald", ".herald", "2026-09-29-abc-1042.ver.js")) as fh:
            self.assertEqual(fh.read(), 'heraldVersion("%s");\n' % version)
        self.assertEqual(len(sections(page)), 6)

    def test_a_hash_or_query_in_the_out_path_is_quoted_in_the_page(self):
        png(os.path.join(self.dir, "shot.png"), 2, 2)
        with open(self.notes, "a", encoding="utf-8") as fh:
            fh.write("\n![s](shot.png)\n")
        out = os.path.join(self.dir, "o#1", "page#2?x.html")
        os.makedirs(os.path.dirname(out))
        res = self.run_herald(self.notes, "--out", out, "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(out, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn('verUrl: ".herald/page%232%3Fx.ver.js"', page)
        src = re.search(r'src="(\.herald/page%232%3Fx\.assets/[^"?]+)\?v=', page).group(1)
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(out),
                                                    urllib.parse.unquote(src))))

    def test_a_quote_in_the_channel_cannot_break_the_page_script(self):
        res = self.run_herald(self.notes, "--channel", 'a"b<i>', "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(res.stdout.splitlines()[0], encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn('verUrl: "a%22b%3Ci%3E.ver.js"', page)
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "home", "pages", 'a"b<i>.ver.js')))

    def test_every_render_prunes_old_pages_not_only_open(self):
        pages = os.path.join(self.dir, "home", "pages")
        os.makedirs(os.path.join(pages, "old.assets"))
        for name in ("old.html", "old.ver.js", "fresh.html"):
            with open(os.path.join(pages, name), "w") as fh:
                fh.write("x")
        os.utime(os.path.join(pages, "old.html"), (1, 1))
        res = self.run_herald(self.notes, "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("written, not opened", res.stdout)
        left = sorted(os.listdir(pages))
        self.assertNotIn("old.html", left)
        self.assertNotIn("old.ver.js", left)
        self.assertNotIn("old.assets", left)
        self.assertIn("fresh.html", left)
        self.assertIn(os.path.basename(res.stdout.splitlines()[0]), left)


ORDERED = """# ABC-1 Order

## Waiting on you

- [ ] Nothing yet.

## 2026-10-01 First look

Findings.

## Detail

Undated, anywhere.

## 2026-10-03 09:15 Re-check

```sent label="To the builder"
Hello builder
```

## 2026-10-03 14:40 Second re-check

```draft label="To the builder again"
Hi again
```
"""


class Booklet(unittest.TestCase):
    """Several files, or a folder: each file's own page with a sidebar
    listing them all newest first, links between them, and the booklet's own
    page showing the newest."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-book-")
        self.home = os.path.join(self.dir, "home")
        self.src = os.path.join(self.dir, "reports")
        os.makedirs(os.path.join(self.src, "older"))
        self.write("latest.md", "# Weekly report, 2026-12-20\n\n**Status:** READY\n\n"
                   "Ledger reconciled. See [last week](./week.md), the [audit](older/audit.md#findings),\n"
                   "[the same by path](%s) and [one outside](../outside.md).\n\n"
                   "## 2026-12-20 Reconciled\n\nDone.\n"
                   % os.path.join(self.src, "older", "audit.md"))
        self.write("week.md", "# Weekly report\n\n```text\nnot a summary\n```\n\n"
                   "Quiet week.\nSecond line of it.\n\n## 2026-12-13 10:30 Refund\n\n"
                   "Back to [the newer one](latest.md).\n")
        self.write("same-day.md", "# Same day, earlier\n\nEarlier.\n\n## 2026-12-13 09:00 Morning\n\nx\n")
        self.write("older/audit.md", "---\ntitle: Year-end audit\ndate: 2026-11-30\n---\n\n"
                   "- a list is not a summary\n\n### A heading is not either\n\n"
                   "The audit found **drift** in [three](../week.md) places.\n\n## Findings\n\n"
                   "Up to [the latest](../latest.md).\n")
        self.write("loose.md", "No heading and no date, just notes.\n")
        stamp = datetime.datetime(2026, 12, 22, 9, 0).timestamp()
        os.utime(os.path.join(self.src, "loose.md"), (stamp, stamp))
        with open(os.path.join(self.dir, "outside.md"), "w", encoding="utf-8") as fh:
            fh.write("# Outside\n")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, text):
        with open(os.path.join(self.src, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def path(self, name):
        return os.path.realpath(os.path.join(self.src, name))

    def run_herald(self, *args):
        env = dict(os.environ, HOME=self.dir, HERALD_HOME=self.home, CLAUDE_CODE_SESSION_ID="test")
        for name in ("HERALD_TICKET_URL", "HERALD_BROWSER", "HERALD_DEBUG_PORT"):
            env.pop(name, None)
        res = subprocess.run([sys.executable, os.path.join(SKILL, "herald.py")] + list(args),
                             capture_output=True, text=True, env=env)
        if any(line.startswith("  ") and "  <- " in line for line in res.stdout.splitlines()):
            self.book = res.stdout.splitlines()[0]
        return res

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def member(self, name, book=None):
        """A file's page in a booklet: the last one rendered, else `book`."""
        channel = os.path.basename(book or self.book)[:-len(".html")]
        return os.path.join(self.home, "pages",
                            herald.member_channel(channel, self.path(name)) + ".html")

    def lone(self, name):
        return os.path.join(self.home, "pages", herald.md_channel(self.path(name)) + ".html")

    def sidebar(self, page):
        """The sidebar's links, in order: (href, summary tooltip, current,
        title, date class, date)."""
        return re.findall(r'<a class="book-link" href="([^"]+)"(?: title="([^"]*)")?'
                          r'( aria-current="page")?><span class="book-title">([^<]*)</span>'
                          r'<span class="book-date([^"]*)" title="[^"]*">([^<]*)</span></a>', page)

    def rows(self, page, book=None):
        """The sidebar's links, each led by the file its page shows."""
        names = {os.path.basename(self.member(n, book)): self.path(n) for n in (
            "loose.md", "latest.md", "week.md", "same-day.md", "older/audit.md", "inline.md",
            "log.md")}
        return [(names.get(urllib.parse.unquote(r[0])),) + r for r in self.sidebar(page)]

    def test_a_folder_lists_its_files_newest_first(self):
        res = self.run_herald(self.src, "--recursive")
        self.assertEqual(res.returncode, 0, res.stderr)
        book = res.stdout.splitlines()[0]
        self.assertRegex(os.path.basename(book), r"^book-reports-[0-9a-f]{8}\.html$")
        names = ("loose.md", "latest.md", "week.md", "same-day.md", "older/audit.md")
        # Every page carries the same sidebar: the booklet's title, then each
        # file newest first, linking to its page in this booklet.
        for page_path in [book] + [self.member(n) for n in names]:
            page = self.read(page_path)
            self.assertIn('<div class="book-name">reports</div>'
                          '<div class="book-count">5 files</div>', page)
            rows = self.sidebar(page)
            self.assertEqual([r[0] for r in rows], [os.path.basename(self.member(n)) for n in names])
            # A time on the same day breaks the tie: 10:30 before 09:00.
            self.assertEqual([r[5] for r in rows],
                             ["2026-12-22", "2026-12-20", "2026-12-13", "2026-12-13", "2026-11-30"])
        for name in names:
            self.assertTrue(os.path.isfile(self.member(name)), name)
            self.assertIn(self.member(name), res.stdout)

    def test_titles_summaries_and_dates(self):
        rows = {r[0]: r[1:] for r in self.rows(self.read(
            self.run_herald(self.src, "--recursive").stdout.splitlines()[0]))}
        # (title, summary, date, from mtime)
        want = {
            "latest.md": ("Weekly report, 2026-12-20",
                          "Ledger reconciled. See last week, the audit,", "2026-12-20", False),
            "week.md": ("Weekly report", "Quiet week.", "2026-12-13", False),
            "older/audit.md": ("Year-end audit", "The audit found drift in three places.",
                               "2026-11-30", False),
            "loose.md": ("loose", "No heading and no date, just notes.", "2026-12-22", True),
        }
        for name, (title, summary, date, mtime) in want.items():
            row = rows[self.path(name)]
            # (href, summary tooltip, current, title, date class, date)
            self.assertEqual((html.unescape(row[3]), html.unescape(row[1]), row[5],
                              "from-mtime" in row[4]), (title, summary, date, mtime), name)

    def test_entry_dates_prefer_a_dated_heading_then_frontmatter_then_mtime(self):
        path = self.path("week.md")
        entry = herald.booklet_entry(path, "---\ndate: 2026-01-02 08:15\n---\n# T\n\n"
                                           "## Undated\n\n## 2026-03-04 Dated\n")
        self.assertEqual((entry["date"], entry["time"], entry["mtime"]), ("2026-03-04", None, False))
        entry = herald.booklet_entry(path, "---\ndate: 2026-01-02 08:15\n---\n# T\n\nx\n")
        self.assertEqual((entry["date"], entry["time"], entry["mtime"]), ("2026-01-02", "08:15", False))
        entry = herald.booklet_entry(path, "# Title 2026-05-06\n\n## 2026-03-04 Later\n")
        self.assertEqual(entry["date"], "2026-05-06")
        entry = herald.booklet_entry(path, "plain\n")
        self.assertTrue(entry["mtime"])
        self.assertEqual(entry["title"], "week")

    def test_links_inside_the_booklet_go_to_pages_others_stay(self):
        self.run_herald(self.src, "--recursive")
        latest = self.read(self.member("latest.md"))
        audit = os.path.basename(self.member("older/audit.md"))
        self.assertIn('<a href="%s">last week</a>' % os.path.basename(self.member("week.md")), latest)
        self.assertIn('<a href="%s#findings">audit</a>' % audit, latest)
        self.assertIn('<a href="%s">the same by path</a>' % audit, latest)
        # Outside the booklet: as a lone page renders it.
        self.assertIn('<a href="../outside.md" target="_blank" rel="noopener noreferrer">'
                      'one outside</a>', latest)
        self.assertNotIn('href="./week.md"', latest)
        self.assertIn('<a href="%s">the latest</a>' % os.path.basename(self.member("latest.md")),
                      self.read(self.member("older/audit.md")))
        self.assertIn('<a href="%s">the newer one</a>' % os.path.basename(self.member("latest.md")),
                      self.read(self.member("week.md")))

    def test_a_file_left_out_of_the_set_is_linked_as_before(self):
        res = self.run_herald(self.path("latest.md"), self.path("week.md"))
        self.assertEqual(res.returncode, 0, res.stderr)
        latest = self.read(self.member("latest.md"))
        self.assertIn('<a href="%s">last week</a>' % os.path.basename(self.member("week.md")), latest)
        # audit.md is not in this set: its bare relative link stays text and
        # its absolute one stays a link to the raw file, as on a lone page.
        self.assertIn("[audit](older/audit.md#findings)", latest)
        self.assertIn('<a href="%s" target="_blank" rel="noopener noreferrer">the same by path</a>'
                      % os.path.join(self.src, "older", "audit.md"), latest)
        self.assertFalse(os.path.exists(self.member("older/audit.md")))

    def test_each_page_marks_its_own_file_and_has_no_way_back(self):
        book = self.run_herald(self.src).stdout.splitlines()[0]
        for name in ("latest.md", "week.md", "same-day.md", "loose.md"):
            page = self.read(self.member(name))
            current = [r[0] for r in self.sidebar(page) if r[2]]
            self.assertEqual(current, [os.path.basename(self.member(name))], name)
            nav = re.search(r'<nav class="book-nav".*?</nav>', page).group(0)
            self.assertEqual(nav.count('aria-current="page"'), 1, name)
            # The toggle a narrow window shows names the file on the page.
            title = {r[0]: r[3] for r in self.sidebar(page)}[current[0]]
            self.assertIn('<span class="book-toggle-cur">%s</span>' % title, page)
        # The sidebar is the way between files: no contents page, no link back.
        for page in [book] + glob_pages(self.home, "book-*.html"):
            text = self.read(os.path.join(self.home, "pages", os.path.basename(page)))
            self.assertNotIn("Back to contents", text)
            self.assertNotIn("book-back", text)
        # Not recursive: the subfolder's file is not in it.
        self.assertFalse(os.path.exists(self.member("older/audit.md")))
        self.assertIn('<div class="book-count">4 files</div>', self.read(book))

    def test_the_booklets_own_page_shows_its_newest_file(self):
        book = self.run_herald(self.path("latest.md"), self.path("week.md"),
                               self.path("older/audit.md")).stdout.splitlines()[0]
        front, newest = self.read(book), self.read(self.member("latest.md"))
        self.assertIn("<title>Weekly report, 2026-12-20</title>", front)
        self.assertIn("Ledger reconciled.", front)
        self.assertEqual([r[0] for r in self.sidebar(front) if r[2]],
                         [os.path.basename(self.member("latest.md"))])
        # The newest file's page, at the booklet's own path: its own marker,
        # nothing else.
        member, channel = os.path.basename(self.member("latest.md"))[:-5], os.path.basename(book)[:-5]
        # It says which file's page it stands for, on the page and in its
        # marker, so an open tab on it can tell when the newest changes.
        shows = ' data-shows="%s.html" data-shows-ver="%s.ver.js"' % (member, member)
        self.assertEqual(front.count(shows), 1)
        self.assertNotIn(' data-shows="', newest)
        self.assertEqual(unstamped(front.replace(shows, "")), unstamped(newest.replace(
            member + ".ver.js", channel + ".ver.js")))
        # It lists the pages of the files it holds, so a tab on it can tell
        # whether the file it shows is still in it.
        holds = sorted(os.path.basename(self.member(n, book)) for n in (
            "latest.md", "week.md", "older/audit.md"))
        marker = self.read(book[:-5] + ".ver.js")
        self.assertTrue(marker.startswith('heraldVersion("%s", "%s.html", [' % (
            version_of(front), member)), marker)
        self.assertEqual(sorted(json.loads(marker[marker.index("["):-len(");\n")])), holds)
        self.assertEqual(self.read(self.member("latest.md")[:-5] + ".ver.js"),
                         'heraldVersion("%s");\n' % version_of(newest))
        # Once another file is newer, the booklet's page shows that one.
        with open(self.path("week.md"), "a", encoding="utf-8") as fh:
            fh.write("\n## 2026-12-23 Later still\n\nNewer.\n")
        self.run_herald(self.path("latest.md"), self.path("week.md"), self.path("older/audit.md"))
        self.assertIn("<title>Weekly report</title>", self.read(book))
        self.assertIn("Later still", self.read(book))
        week = os.path.basename(self.member("week.md"))
        self.assertIn(' data-shows="%s"' % week, self.read(book))
        self.assertIn(', "%s", [' % week, self.read(book[:-5] + ".ver.js"))
        # A lone render that makes another file the newest says so the same way.
        with open(self.path("older/audit.md"), "a", encoding="utf-8") as fh:
            fh.write("\n## 2026-12-24 Signed off\n\nDone.\n")
        self.assertEqual(self.run_herald(self.path("older/audit.md")).returncode, 0)
        self.assertIn(', "%s", [' % os.path.basename(self.member("older/audit.md", book)),
                      self.read(book[:-5] + ".ver.js"))
        self.assertIn("Signed off", self.read(book))

    def test_the_booklets_own_page_follows_its_file_in_an_open_tab(self):
        # The page itself: a tab on the booklet's own page goes to the page
        # of the file it shows once its marker names another file, keeping its
        # place; the same file, or an old two-part-less marker, just reloads.
        book = self.run_herald(self.path("latest.md"), self.path("week.md")).stdout.splitlines()[0]
        front = self.read(book)
        self.assertIn("window.heraldVersion = function (v, now, holds)", front)
        # A file that has left the booklet has no page to go to: it reloads.
        self.assertIn("(holds && holds.indexOf(shows) < 0)) { reload(v); return; }", front)
        self.assertIn("location.replace(shows + location.hash)", front)
        self.assertIn("sessionStorage.setItem(FOLLOW + nav.getAttribute('data-shows-ver')", front)
        # The page it goes to takes that place once laid out.
        self.assertIn("sessionStorage.getItem(FOLLOW + HERALD.verUrl)",
                      self.read(self.member("latest.md", book)))
        # The lone page's reload is left exactly as it was.
        lone = self.read(self.run_herald(self.path("week.md")).stdout.splitlines()[0])
        self.assertNotIn("data-shows", lone)
        self.assertNotIn(' data-shows="', self.read(self.member("week.md", book)))
        self.assertNotIn("function (v, now)", lone)

    def test_a_file_that_leaves_the_booklet_leaves_a_step_to_its_own_page(self):
        png(os.path.join(self.src, "shot.png"), 2, 2)
        stamp = os.path.getmtime(self.path("loose.md"))
        with open(self.path("loose.md"), "a", encoding="utf-8") as fh:
            fh.write("\n![s](shot.png)\n")
        os.utime(self.path("loose.md"), (stamp, stamp))
        book = self.run_herald(self.src).stdout.splitlines()[0]
        gone = self.member("loose.md")
        self.assertIn(' data-shows="%s"' % os.path.basename(gone), self.read(book))
        self.assertTrue(os.path.isdir(gone[:-5] + ".assets"))
        before = self.read(gone[:-5] + ".ver.js")
        # The front's file leaves the folder; the folder is rendered again.
        os.rename(self.path("loose.md"), os.path.join(self.dir, "loose.md"))
        self.assertEqual(self.run_herald(self.src).returncode, 0)
        front_marker = self.read(book[:-5] + ".ver.js")
        holds = json.loads(front_marker[front_marker.index("["):-len(");\n")])
        self.assertNotIn(os.path.basename(gone), holds)
        self.assertIn(os.path.basename(self.member("week.md")), holds)
        # Its page there is a step to the booklet's own page, with a new
        # marker so an open tab on it reloads into that step.
        page = self.read(gone)
        self.assertNotIn("book-nav", page)
        self.assertIn('<script>location.replace("%s" + location.hash);</script>'
                      % os.path.basename(book), page)
        self.assertIn('<a href="%s">Go to reports</a>' % os.path.basename(book), page)
        marker = self.read(gone[:-5] + ".ver.js")
        self.assertNotEqual(marker, before)
        self.assertEqual(marker, 'heraldVersion("%s");\n'
                         % hashlib.sha1(page.encode("utf-8")).hexdigest()[:16])
        self.assertFalse(os.path.exists(gone[:-5] + ".assets"))
        # No page of the booklet links to it any more.
        for name in ("week.md", "same-day.md", "latest.md"):
            self.assertNotIn(os.path.basename(gone), self.read(self.member(name)))
        # A file that never was in it gets no page.
        self.assertFalse(os.path.exists(self.member("older/audit.md")))

    def test_a_booklet_page_moves_the_rail_aside_for_the_sidebar(self):
        self.run_herald(self.path("latest.md"), self.path("week.md"))
        booked = self.read(self.member("week.md"))
        self.assertNotIn(herald.RAIL_QUERY, booked)
        # The stylesheet and the script switch to the rail at one width.
        self.assertEqual(booked.count(herald.BOOK_RAIL_QUERY), 3)
        self.assertIn("window.matchMedia('%s')" % herald.BOOK_RAIL_QUERY, booked)
        self.assertNotIn("book-nav", self.read(self.run_herald(
            self.path("week.md")).stdout.splitlines()[0]))

    def test_a_member_page_is_its_lone_page_plus_the_sidebar(self):
        alone = self.run_herald(self.path("same-day.md"))
        self.assertEqual(alone.returncode, 0, alone.stderr)
        page_path = alone.stdout.splitlines()[0]
        self.assertEqual(page_path, self.lone("same-day.md"))
        lone = self.read(page_path)
        self.assertNotIn("book-nav", lone)
        self.run_herald(self.path("same-day.md"), self.path("loose.md"))
        # The booklet has a page of its own for the file; the lone page is
        # left exactly as it was.
        self.assertEqual(self.read(page_path), lone)
        booked = self.read(self.member("same-day.md"))
        self.assertIn('<nav class="book-nav"', booked)
        stripped = re.sub(r'<nav class="book-nav".*?</nav>\n?', "", booked).replace(
            herald.BOOK_NAV_CSS, "").replace(herald.BOOK_NAV_JS, "").replace(
            herald.BOOK_RAIL_QUERY, herald.RAIL_QUERY).replace(
            os.path.basename(self.member("same-day.md"))[:-5],
            herald.md_channel(self.path("same-day.md")))
        self.assertEqual(unstamped(stripped), unstamped(lone))

    def test_one_file_keeps_its_page_and_takes_no_booklet_flags(self):
        res = self.run_herald(self.path("week.md"), "--title", "X")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("for a booklet", res.stderr)
        res = self.run_herald(self.path("week.md"))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines()[0], self.lone("week.md"))
        self.assertEqual(len(res.stdout.splitlines()), 2)
        self.assertFalse(glob_pages(self.home, "book-*"))

    def test_the_same_set_is_the_same_booklet_page_and_it_reloads(self):
        a = self.run_herald(self.path("week.md"), self.path("loose.md"), "--title", "Two")
        b = self.run_herald(os.path.relpath(self.path("loose.md")), self.path("week.md"))
        self.assertEqual(a.stdout.splitlines()[0], b.stdout.splitlines()[0])
        self.assertNotEqual(a.stdout.splitlines()[0],
                            self.run_herald(self.src).stdout.splitlines()[0])
        self.assertNotEqual(self.run_herald(self.src).stdout.splitlines()[0],
                            self.run_herald(self.src, "--recursive").stdout.splitlines()[0])
        book = a.stdout.splitlines()[0]
        page = self.read(book)
        self.assertIn('<div class="book-name">reports</div>', page)  # b had no --title
        ver = re.search(r'verUrl: "([^"]+)", pollMs: 1500', page).group(1)
        self.assertEqual(ver, os.path.basename(book)[:-5] + ".ver.js")
        version = re.search(r'version: "([0-9a-f]{16})"', page).group(1)
        # Its marker also names the page of the file it shows.
        self.assertTrue(self.read(os.path.join(os.path.dirname(book), ver)).startswith(
            'heraldVersion("%s", "%s", [' % (version, re.search(
                r' data-shows="([^"]+)"', page).group(1))))
        self.assertIn('<div class="book-name">Two</div>', self.read(self.run_herald(
            self.path("week.md"), self.path("loose.md"), "--title", "Two").stdout.splitlines()[0]))

    def test_nothing_is_written_beside_the_sources(self):
        def listing():
            # The sources' folder, not HOME: Python on macOS keeps its own
            # cache under HOME/Library.
            return sorted(os.path.relpath(os.path.join(d, f), self.src)
                          for d, dirs, files in os.walk(self.src) for f in dirs + files)
        png(os.path.join(self.src, "shot.png"), 2, 2)
        before = listing()
        with open(os.path.join(self.src, "week.md"), "a", encoding="utf-8") as fh:
            fh.write("\n![s](shot.png)\n")
        res = self.run_herald(self.src, "--recursive")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(listing(), before)
        self.assertRegex(self.read(self.member("week.md")),
                         r'src="book-reports-[0-9a-f]{8}--week-[0-9a-f]{8}\.assets/[^"]+shot\.png\?v=')

    def test_refusals_write_nothing(self):
        self.write("bad.md", "# Bad\n\n## 2026-12-20 New\n\n## 2026-12-01 Old\n\n## 2026-12-10 Mid\n")
        res = self.run_herald(self.src)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("out of order", res.stderr)
        self.assertFalse(glob_pages(self.home, "*"))
        self.assertEqual(self.run_herald(self.src, "--force").returncode, 0)
        res = self.run_herald(self.path("week.md"), os.path.join(self.dir, "plan.json"))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("takes Markdown files", res.stderr)
        empty = os.path.join(self.dir, "empty")
        os.makedirs(empty)
        res = self.run_herald(empty)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("no Markdown files", res.stderr)
        res = self.run_herald(self.src, "--out", os.path.join(self.dir, "x.html"))
        self.assertIn("take one file", res.stderr)

    def test_a_file_in_two_booklets_has_a_page_in_each(self):
        os.makedirs(os.path.join(self.src, "sub"))
        self.write("sub/same.md", "# Same\n\nx\n")
        self.write("a.md", "# A\n\nSee [same](sub/same.md) and [b](b.md).\n")
        self.write("b.md", "# B\n\nb\n")
        first = self.run_herald(self.src, "--recursive").stdout.splitlines()[0]
        second = self.run_herald(self.path("a.md"), self.path("b.md")).stdout.splitlines()[0]
        self.assertNotEqual(first, second)
        in_first, in_second = self.read(self.member("a.md", first)), self.read(self.member("a.md", second))
        self.assertNotEqual(self.member("a.md", first), self.member("a.md", second))
        # Each page's sidebar, and its links, belong to its own booklet.
        for page, book, count in ((in_first, first, 5 + 3), (in_second, second, 2)):
            rows = self.sidebar(page)
            self.assertEqual(len(rows), count)
            self.assertIn(os.path.basename(self.member("b.md", book)), [r[0] for r in rows])
            self.assertEqual([r[0] for r in rows if r[2]], [os.path.basename(self.member("a.md", book))])
        self.assertIn('<a href="%s">same</a>' % os.path.basename(self.member("sub/same.md", first)),
                      in_first)
        self.assertIn("[same](sub/same.md)", in_second)
        self.assertIn('<a href="%s">b</a>' % os.path.basename(self.member("b.md", second)), in_second)
        self.assertIn('<a href="%s">b</a>' % os.path.basename(self.member("b.md", first)), in_first)

    def test_a_lone_render_refreshes_the_booklets_that_hold_the_file(self):
        front = self.run_herald(self.src, "--recursive").stdout.splitlines()[0]
        pair = self.run_herald(self.path("week.md"), self.path("loose.md")).stdout.splitlines()[0]
        audit_before = self.read(self.member("older/audit.md", front))
        apart = self.run_herald(self.path("latest.md"), self.path("loose.md")).stdout.splitlines()[0]
        apart_page = self.read(apart)
        with open(self.path("week.md"), "a", encoding="utf-8") as fh:
            fh.write("\n## 2026-12-23 Amended\n\nSee [the latest](latest.md) again.\n")
        res = self.run_herald(self.path("week.md"))
        self.assertEqual(res.returncode, 0, res.stderr)
        # The lone page is the lone page, as it always was.
        self.assertEqual(res.stdout.splitlines()[0], self.lone("week.md"))
        lone = self.read(self.lone("week.md"))
        self.assertNotIn("book-nav", lone)
        self.assertIn("[the latest](latest.md) again", lone)
        for book in (front, pair):
            self.assertIn("herald: also refreshed its page in booklet '%s'"
                          % os.path.basename(book)[:-5], res.stdout)
        # A booklet without the file is not touched.
        self.assertNotIn(os.path.basename(apart)[:-5], res.stdout)
        self.assertEqual(self.read(apart), apart_page)
        # The booklet's page of it is current and keeps its sidebar and links.
        booked = self.read(self.member("week.md", front))
        self.assertIn("Amended", booked)
        self.assertEqual(len(self.sidebar(booked)), 5)
        self.assertIn('<a href="%s">the latest</a>' % os.path.basename(
            self.member("latest.md", front)), booked)
        self.assertIn("[the latest](latest.md) again", self.read(self.member("week.md", pair)))
        # Its entry moved to its new date, on top, in every page's sidebar,
        # and the booklet's own page shows it now that it is the newest.
        for page in (front, self.member("week.md", front),
                     self.member("older/audit.md", front)):
            rows = self.rows(self.read(page), front)
            self.assertEqual((rows[0][0], rows[0][6]), (self.path("week.md"), "2026-12-23"), page)
        self.assertNotEqual(self.read(self.member("older/audit.md", front)), audit_before)
        self.assertIn("Amended", self.read(front))
        self.assertIn('<div class="book-count">5 files</div>', self.read(front))
        # What the booklet holds is kept under HERALD_HOME, not beside the files.
        self.assertTrue(glob_pages(self.home, "book-reports-*.book.json"))

    def test_a_lone_render_outside_any_booklet_is_unchanged(self):
        self.run_herald(self.path("week.md"), self.path("loose.md"))
        res = self.run_herald(self.path("latest.md"))
        self.assertEqual(len(res.stdout.splitlines()), 2)
        self.assertNotIn("also refreshed", res.stdout)

    def test_a_living_file_is_dated_by_its_newest_entry(self):
        self.write("log.md", "# Log\n\n## 2026-11-01 Start\n\nx\n\n## 2026-12-23 Latest\n\ny\n")
        rows = self.rows(self.read(self.run_herald(self.src).stdout.splitlines()[0]))
        self.assertEqual((rows[0][0], rows[0][6]), (self.path("log.md"), "2026-12-23"))
        # Newest first in the file, the same answer; the time counts on the day.
        entry = herald.booklet_entry(self.path("log.md"), "# Log\n\n## 2026-12-23 10:00 B\n\n"
                                                          "## 2026-12-23 09:00 A\n\n## 2026-11-01 Old\n")
        self.assertEqual((entry["date"], entry["time"]), ("2026-12-23", "10:00"))

    def test_a_raw_html_line_is_not_the_summary(self):
        self.assertEqual(herald.booklet_entry(self.path("week.md"), "# T\n\n<details>\n"
                                              "<summary>More</summary>\n\nReal text.\n")["summary"],
                         "Real text.")
        for block in ("<div class=\"x\">", "</div>", "<!-- a note -->", "<p>Para</p>",
                      "<TABLE>", "</b>"):
            self.assertEqual(herald.booklet_entry(self.path("week.md"), "# T\n\n%s\n\nReal text.\n"
                                                  % block)["summary"], "Real text.", block)

    def test_a_prose_line_opening_with_an_inline_tag_is_the_summary(self):
        def summary(md):
            return herald.booklet_entry(self.path("week.md"), md)["summary"]
        self.assertEqual(summary("# Inline\n\n<b>Status:</b> shipped today.\n"),
                         "Status: shipped today.")
        self.assertEqual(summary("# T\n\n<span title=\"x\">A</span> and <br/>**b** <!-- c -->d\n"),
                         "A and b d")
        # A tag inside `code` is the text itself.
        self.assertEqual(summary("# T\n\n<i>Use</i> `<b>` for bold.\n"), "Use <b> for bold.")
        # A line that is only inline tags says nothing: the next one does.
        self.assertEqual(summary("# T\n\n<br>\n\nReal text.\n"), "Real text.")
        self.assertEqual(summary("# T\n\n<kbd>Ctrl</kbd>+<kbd>C</kbd> copies.\n"), "Ctrl+C copies.")
        self.assertEqual(summary("# T\n\n<A HREF=\"x\">Link</A> then <EM>words</EM>\n"),
                         "Link then words")
        self.assertEqual(summary("# T\n\n<video src=\"a.mp4\"></video>\n\nReal text.\n"),
                         "Real text.")
        # A word in angle brackets that is no HTML tag is prose, kept as written.
        for prose in ("Press <Enter> to continue, use HashMap<String> here.",
                      "Returns Option<Vec<u8>> on success.",
                      # So is a tag name with no closing tag on the line.
                      "Return List<A> or Foo<S> or Bar<B> from it.",
                      "Wrap it in a <Button> or a <Select> and return Promise<Data>.",
                      "Press <b> to bold and <s> to strike.",
                      # A tag goes only with the later closing tag that closes it.
                      ("See <a href=\"x\">docs</a> for List<A>.", "See docs for List<A>."),
                      ("List<A> and <a>link</a>", "List<A> and link"),
                      ("<b>x</b> and Bar<B>", "x and Bar<B>"),
                      ("Return List<A>, see <a href=\"x\">docs</a>.", "Return List<A>, see docs."),
                      ("Map<K, V> and <s>gone</s> and List<S>", "Map<K, V> and gone and List<S>"),
                      ("Press <b> to bold and <s> to strike. <b>Status:</b> shipped",
                       "Press <b> to bold and <s> to strike. Status: shipped"),
                      ("<i>a <i>b</i> c</i> d", "a b c d"),
                      ("Close </b> before <b>bold</b>", "Close </b> before bold")):
            prose, want = prose if isinstance(prose, tuple) else (prose, prose)
            self.assertEqual(summary("# T\n\n%s\n" % prose), want, prose)
        # A line break is a space between the words either side of it.
        self.assertEqual(summary("# T\n\nLine one<br>line two\n"), "Line one line two")
        self.assertEqual(summary("# T\n\nLine one <wbr> line two\n"), "Line one line two")
        rows = self.rows(self.read(self.run_herald(
            self.path("week.md"), self.write_get("inline.md", "# Inline\n\n<b>Status:</b> shipped "
                                                 "today.\n")).stdout.splitlines()[0]))
        self.assertEqual(html.unescape({r[0]: r for r in rows}[self.path("inline.md")][2]),
                         "Status: shipped today.")

    def write_get(self, name, text):
        self.write(name, text)
        return self.path(name)

    def age(self, pattern, days):
        stamp = time.time() - days * 86400
        for name in glob_pages(self.home, pattern):
            os.utime(os.path.join(self.home, "pages", name), (stamp, stamp))

    def test_member_pages_live_as_long_as_their_booklets_page(self):
        a, b = self.path("latest.md"), self.path("week.md")
        front = self.run_herald(a, b).stdout.splitlines()[0]
        self.age("book-*", 19)
        # A lone render of the newest file refreshes the booklet's page and
        # that file's; the other page stays while the sidebar lists it.
        res = self.run_herald(a)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.isfile(front))
        for name in ("latest.md", "week.md"):
            self.assertTrue(os.path.isfile(self.member(name, front)), name)
        pages = os.path.join(self.home, "pages")
        rows = self.sidebar(self.read(front))
        self.assertEqual(len(rows), 2)
        for href, *_ in rows:
            self.assertTrue(os.path.isfile(os.path.join(pages, urllib.parse.unquote(href))), href)
        self.assertIn('href="%s"' % os.path.basename(self.member("week.md", front)),
                      self.read(self.member("latest.md", front)))

    def test_a_lone_render_of_an_older_file_keeps_the_whole_booklet(self):
        # A lone render of a file that is not the newest leaves the booklet's
        # own page as it was, but the booklet still lives: it ages on its
        # record, which every refresh rewrites.
        a, b = self.path("latest.md"), self.path("week.md")
        front = self.run_herald(a, b).stdout.splitlines()[0]
        before = self.read(front)
        self.age("*", 15)
        with open(b, "a", encoding="utf-8") as fh:
            fh.write("\nBody v2.\n")
        res = self.run_herald(b)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("also refreshed its page in booklet '%s'" % os.path.basename(front)[:-5],
                      res.stdout)
        self.assertEqual(self.read(front), before)
        for page in (front, self.member("latest.md", front), self.member("week.md", front),
                     front[:-5] + ".book.json", front[:-5] + ".ver.js"):
            self.assertTrue(os.path.isfile(page), page)
        self.assertIn("Body v2.", self.read(self.member("week.md", front)))

    def test_a_lone_render_keeps_the_old_page_of_a_file_its_own_render_refuses(self):
        a, b = self.path("latest.md"), self.path("week.md")
        front = self.run_herald(a, b).stdout.splitlines()[0]
        week_before = self.read(self.member("week.md", front))
        self.write("week.md", "# Weekly report\n\n## 2026-12-01 One\n\nx\n\n"
                   "## 2026-12-06 Two\n\ny\n\n## 2026-12-03 Three\n\nz\n")
        for args in ([b], [a, b]):
            res = self.run_herald(*args)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Page not written", res.stderr)
        # A new date for latest.md changes its sidebar entry, so the other
        # pages are rendered again: but not week.md's, which its own render
        # refuses. Its page and its entry stay as they were, said on stderr.
        self.write("latest.md", self.read(a).replace("# Weekly report, 2026-12-20",
                                                     "# Weekly report, 2026-12-21 Again"))
        res = self.run_herald(a)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("dated sections in %s are out of order" % b, res.stderr)
        self.assertIn("Its page in booklet '%s' was left as it was." % os.path.basename(front)[:-5],
                      res.stderr)
        self.assertEqual(self.read(self.member("week.md", front)), week_before)
        rows = self.rows(self.read(self.member("latest.md", front)), front)
        self.assertEqual([(r[0], r[6]) for r in rows],
                         [(a, "2026-12-21"), (b, "2026-12-13")])
        self.assertIn("2026-12-21 Again", self.read(front))

    def test_a_booklet_ages_out_whole(self):
        a, b = self.path("week.md"), self.path("loose.md")
        front = self.run_herald(a, b).stdout.splitlines()[0]
        kept = self.run_herald(self.path("latest.md"), b).stdout.splitlines()[0]
        # Its record is old but one member page was touched since: all
        # of it goes, record included, and nothing else does.
        self.age(os.path.basename(front)[:-5] + "*", 19)
        os.utime(self.member("week.md", front))
        self.run_herald(self.path("same-day.md"))
        self.assertFalse([n for n in glob_pages(self.home, "*")
                          if n.startswith(os.path.basename(front)[:-5])])
        self.assertTrue(os.path.isfile(kept))
        self.assertTrue(os.path.isfile(self.member("loose.md", kept)))
        self.assertTrue(os.path.isfile(self.lone("same-day.md")))

    def test_a_file_that_is_not_utf8(self):
        with open(os.path.join(self.src, "latin.md"), "wb") as fh:
            fh.write("# Caf\u00e9\n".encode("latin-1"))
        res = self.run_herald(self.src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("herald: skipped %s: not UTF-8" % self.path("latin.md"), res.stderr)
        self.assertIn('<div class="book-count">4 files</div>', self.read(res.stdout.splitlines()[0]))
        for args in ([self.path("latin.md"), self.path("week.md")], [self.path("latin.md")]):
            res = self.run_herald(*args)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("herald: cannot read %s: not UTF-8" % self.path("latin.md"), res.stderr)
            self.assertNotIn("Traceback", res.stderr)


def version_of(page):
    return re.search(r'version: "([0-9a-f]{16})"', page).group(1)


def glob_pages(home, pattern):
    return [n for n in os.listdir(os.path.join(home, "pages"))
            if re.fullmatch(pattern.replace("*", ".*"), n)] if os.path.isdir(
                os.path.join(home, "pages")) else []


class SectionOrder(unittest.TestCase):
    """--from refuses notes whose dated sections are not oldest first, unless
    --force; a wrong order shows at render time, not on the page."""

    run_herald = Cli.run_herald

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-order-")
        self.out = os.path.join(self.dir, "page.html")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def render(self, md, *args):
        notes = os.path.join(self.dir, "ABC-1.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write(md)
        return self.run_herald("--from", notes, "--out", self.out, *args)

    def test_in_order_renders_quietly(self):
        res = self.render(ORDERED)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, "")
        self.assertTrue(os.path.exists(self.out))

    def test_undated_sections_are_ignored(self):
        md = ORDERED.replace("## Detail", "## 2026-10-02 Detail").replace(
            "## Waiting on you", "## Background")
        self.assertEqual(herald.order_problems(herald.parse_notes(ORDERED)[2]), [])
        self.assertEqual(herald.order_problems(herald.parse_notes(md)[2]), [])

    def test_zero_or_one_dated_section_is_never_a_problem(self):
        for md in ("# ABC-1\n\n## Detail\n\ntext\n", "# ABC-1\n\n## 2026-10-01 Only\n\ntext\n"):
            self.assertEqual(herald.order_problems(herald.parse_notes(md)[2]), [])
            res = self.render(md)
            self.assertEqual((res.returncode, res.stderr), (0, ""))

    def test_out_of_order_refuses_and_leaves_the_page_alone(self):
        md = ORDERED.replace("## 2026-10-01 First look", "## 2026-10-04 First look")
        res = self.render(md)
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(os.path.exists(self.out))
        self.assertIn("## 2026-10-03 09:15 Re-check comes after ## 2026-10-04 First look", res.stderr)
        self.assertIn("oldest first, newest last", res.stderr)
        self.assertNotIn("--force", res.stderr)

    def test_an_untimed_same_day_section_does_not_hide_a_time_break(self):
        md = ("# ABC-1 Order\n\n## 2026-10-04 14:00 A\n\nx\n\n## 2026-10-04 Notes\n\nx\n\n"
              "## 2026-10-04 09:00 B\n\nx\n\n## 2026-10-05 C\n\nx\n")
        problems = herald.order_problems(herald.parse_notes(md)[2])
        self.assertEqual(problems, ["## 2026-10-04 09:00 B comes after ## 2026-10-04 14:00 A, "
                                    "which is newer"])
        res = self.render(md)
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(os.path.exists(self.out))

    def test_times_on_one_day_are_checked(self):
        md = ORDERED.replace("14:40 Second", "08:00 Second")
        problems = herald.order_problems(herald.parse_notes(md)[2])
        self.assertEqual(problems[0], "## 2026-10-03 08:00 Second re-check comes after "
                                      "## 2026-10-03 09:15 Re-check, which is newer")
        self.assertNotEqual(self.render(md).returncode, 0)

    def test_a_sent_fence_after_the_newest_draft_is_named(self):
        md = ORDERED + '\n## 2026-10-02 Old reply\n\n```sent label="Old"\nHi\n```\n'
        problems = herald.order_problems(herald.parse_notes(md)[2])
        self.assertIn("a sent fence in ## 2026-10-02 Old reply comes after the draft in "
                      "## 2026-10-03 14:40 Second re-check, the newest section", problems)

    def test_newest_first_throughout_is_in_order_too(self):
        md = ("# Log\n\n## 2026-10-05 Third\n\nx\n\n## Detail\n\nx\n\n## 2026-10-04 14:00 Second\n\n"
              "x\n\n## 2026-10-04 09:00 First\n\nx\n")
        self.assertNotEqual(herald.order_problems(herald.parse_notes(md)[2]), [])
        self.assertEqual(herald.order_problems_either_way(herald.parse_notes(md)[2]), [])
        res = self.render(md)
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        # A file that keeps to neither direction is still refused.
        mixed = md.replace("## 2026-10-04 09:00 First", "## 2026-10-06 Fourth")
        self.assertNotEqual(self.render(mixed).returncode, 0)

    def test_force_renders_with_a_warning(self):
        md = ORDERED.replace("## 2026-10-01 First look", "## 2026-10-04 First look")
        res = self.render(md, "--force")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.exists(self.out))
        self.assertIn("out of order", res.stderr)
        self.assertIn("Rendered anyway (--force)", res.stderr)


# --open asks the debug browser which tabs it has before opening another.
class TabCheck(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-tab-")
        self.page = os.path.join(self.dir, "2026-10-05-abc-1077.html")
        self.url = herald.file_url(self.page)
        # Any route but the debug Edge Dev, whatever this machine has
        # installed; the tests for that route say so.
        self.route, self.port_up = ("Google Chrome", "installed"), False

    def tearDown(self):
        shutil.rmtree(self.dir)

    def targets(self, url):
        return [{"id": "A", "type": "page", "url": "https://tracker.example.com/browse/ABC-1"},
                {"id": "B", "type": "iframe", "url": self.url + "#herald"},
                {"id": "C", "type": "page", "url": url}]

    def test_found_ignores_marker_and_query(self):
        self.assertTrue(herald.tab_is_open(self.targets(self.url + "#herald"), self.page))
        self.assertTrue(herald.tab_is_open(self.targets(self.url + "?v=2#herald"), self.page))
        self.assertTrue(herald.tab_is_open(self.targets(self.url), self.page))
        self.assertEqual(herald.find_tab(self.targets(self.url + "#herald"), self.page)["id"], "C")

    def test_not_found(self):
        other = self.url.replace("1077", "1078")
        self.assertFalse(herald.tab_is_open(self.targets(other + "#herald"), self.page))
        # Only a page target counts, not an iframe of the same file.
        self.assertFalse(herald.tab_is_open(self.targets("about:blank")[:2], self.page))
        self.assertFalse(herald.tab_is_open([], self.page))

    def run_main(self, targets, force=False, profile=None, believed=True):
        """Re-render a page; with `believed`, its state says its tab is open.
        profile None is a state file that does not record the profile."""
        state_path = os.path.join(self.dir, ".herald", "2026-10-05-abc-1077.state.json")
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        with open(self.page, "w", encoding="utf-8") as fh:
            fh.write("old")
        state = {"window_open": believed, "opened": "2026-10-08 06:29:00"}
        if profile is not None:
            state["profile"] = profile
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        notes = os.path.join(self.dir, "ABC-1077.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write(ORDERED)
        opened, asked, raised = [], [], []
        argv = ["herald.py", notes, "--out", self.page, "--force-open" if force else "--open"]
        out, err = io.StringIO(), io.StringIO()
        saved = (herald.debug_targets, herald.open_in_browser, herald.prune, herald.activate, sys.argv,
                 herald.resolve_browser, herald.debug_port_up, herald.MAC)
        herald.resolve_browser = lambda: self.route
        herald.debug_port_up = lambda: self.port_up
        herald.MAC = True
        herald.debug_targets = lambda: asked.append(True) or targets
        herald.open_in_browser = lambda path, route=None: (opened.append(path) or "browser",
                                                         "debug")
        herald.prune = lambda: None
        herald.activate = lambda tab: raised.append(tab["id"])
        sys.argv = argv
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                herald.main()
        finally:
            (herald.debug_targets, herald.open_in_browser, herald.prune, herald.activate,
             sys.argv, herald.resolve_browser, herald.debug_port_up, herald.MAC) = saved
        self.asked, self.raised = bool(asked), raised
        with open(state_path, encoding="utf-8") as fh:
            self.state = json.load(fh)
        return opened, out.getvalue(), err.getvalue()

    def test_open_tab_is_brought_forward_not_reopened(self):
        opened, out, err = self.run_main(self.targets(self.url + "#herald"), profile="debug")
        self.assertTrue(self.asked)
        self.assertEqual(opened, [])
        self.assertEqual(self.raised, ["C"])
        self.assertIn("tab already open for %s (found in the debug browser on port %s); "
                      "brought it forward, it refreshes itself." % (self.page, herald.DEBUG_PORT), out)
        self.assertNotIn("not checked", out)
        self.assertEqual(err, "")

    def test_a_tab_the_state_forgot_is_found_too(self):
        # No saved state says it is open, but the debug browser shows it.
        opened, out, _ = self.run_main(self.targets(self.url + "#herald"), believed=False)
        self.assertEqual(opened, [])
        self.assertEqual(self.raised, ["C"])
        self.assertIn("tab already open", out)
        self.assertEqual((self.state["window_open"], self.state["profile"]), (True, "debug"))

    def test_closed_tab_reopens(self):
        opened, out, _ = self.run_main(self.targets("about:blank"), profile="debug")
        self.assertEqual(opened, [self.page])
        self.assertIn("was closed; reopening", out)
        self.assertEqual(self.state["profile"], "debug")

    def test_first_open_opens(self):
        opened, out, _ = self.run_main(self.targets("about:blank"), believed=False)
        self.assertEqual(opened, [self.page])
        self.assertNotIn("closed", out)
        self.assertIn("opened in browser", out)

    def test_unreachable_trusts_state(self):
        opened, out, err = self.run_main(None, profile="debug")
        self.assertEqual(opened, [])
        # The reason is on stdout, once, so it survives a dropped stderr.
        self.assertIn("tab already open for %s, not checked: cannot reach the debug "
                      "browser on port %s; trusting the saved tab state. Use "
                      "--force-open if it was closed." % (self.page, herald.DEBUG_PORT), out)
        self.assertEqual(out.count("cannot reach"), 1)
        self.assertEqual(err, "")

    def test_unreachable_debug_edge_reopens_instead_of_trusting_state(self):
        # Only the debug Edge Dev is opened into on this route, so its port
        # refusing means the tab went with it: open again, state corrected.
        self.route = ("Microsoft Edge Dev", "installed")
        opened, out, _ = self.run_main(None, profile="debug")
        self.assertEqual(opened, [self.page])
        self.assertIn("the tab for %s was saved as open, but nothing answers on the debug port "
                      "%s, so the debug Microsoft Edge Dev is not running; starting it and "
                      "opening the page again" % (self.page, herald.DEBUG_PORT), out)
        self.assertNotIn("trusting", out)
        self.assertNotIn("was closed", out)
        self.assertEqual((self.state["window_open"], self.state["profile"]), (True, "debug"))
        # Its port answers but did not list its tabs in time (busy): trusted.
        self.port_up = True
        opened, out, _ = self.run_main(None, profile="debug")
        self.assertEqual(opened, [])
        self.assertIn("trusting the saved tab state", out)
        # HERALD_BROWSER naming Edge Dev is another route: trusted as before.
        self.route, self.port_up = ("Microsoft Edge Dev", "HERALD_BROWSER"), False
        opened, out, _ = self.run_main(None, profile="debug")
        self.assertEqual(opened, [])
        self.assertIn("trusting the saved tab state", out)

    def test_unreachable_and_not_open_opens(self):
        opened, _, _ = self.run_main(None, believed=False)
        self.assertEqual(opened, [self.page])

    def test_a_tab_outside_the_debug_browser_is_not_checked(self):
        # The debug browser is up but cannot see that tab, so asking it would
        # open a duplicate.
        opened, out, err = self.run_main(self.targets("about:blank"), profile="default")
        self.assertFalse(self.asked)
        self.assertEqual(opened, [])
        self.assertIn("tab already open for %s, opened outside the debug browser, not "
                      "checked. Use --force-open if it was closed." % self.page, out)
        self.assertEqual(err, "")

    def test_a_state_without_a_profile_counts_as_debug(self):
        opened, out, _ = self.run_main(self.targets("about:blank"))
        self.assertTrue(self.asked)
        self.assertEqual(opened, [self.page])
        self.assertIn("was closed; reopening", out)

    def test_force_open_skips_the_check(self):
        opened, out, err = self.run_main(self.targets(self.url + "#herald"), force=True,
                                         profile="debug")
        self.assertFalse(self.asked)
        self.assertEqual(opened, [self.page])
        self.assertNotIn("tab already open", out)
        self.assertEqual(err, "")

    def test_debug_targets_unreachable_is_none(self):
        saved = herald.DEBUG_PORT, herald.shutil.which
        herald.DEBUG_PORT = "1"
        herald.shutil.which = lambda name: None
        try:
            self.assertIsNone(herald.debug_targets())
        finally:
            herald.DEBUG_PORT, herald.shutil.which = saved

    def debug_targets_with(self, direct, curl):
        """debug_targets with the direct request and curl.exe both faked: direct
        raises or returns its JSON text, curl likewise for its stdout."""
        class Opener:
            def open(self, url, timeout):
                if isinstance(direct, Exception):
                    raise direct
                return contextlib.nullcontext(io.BytesIO(direct.encode("utf-8")))

        def run(cmd, **kw):
            calls.append(cmd)
            if isinstance(curl, Exception):
                raise curl
            return subprocess.CompletedProcess(cmd, 0, stdout=curl, stderr="")

        calls = []
        saved = herald.urllib.request.build_opener, herald.shutil.which, herald.subprocess.run
        herald.urllib.request.build_opener = lambda *handlers: Opener()
        herald.shutil.which = lambda name: "/mnt/c/Windows/System32/curl.exe"
        herald.subprocess.run = run
        try:
            return herald.debug_targets(), calls
        finally:
            (herald.urllib.request.build_opener, herald.shutil.which,
             herald.subprocess.run) = saved

    def test_debug_targets_direct(self):
        listing = json.dumps(self.targets(self.url))
        self.assertEqual(self.debug_targets_with(listing, None), (self.targets(self.url), []))
        # A non-HTTP listener and a non-list reply both fall through to curl.exe.
        for direct in (http.client.BadStatusLine("x"), '{"id": "A"}'):
            targets, calls = self.debug_targets_with(direct, listing)
            self.assertEqual(targets, self.targets(self.url))
            self.assertEqual(len(calls), 1)

    def test_debug_targets_curl_failures_are_none(self):
        refused = ConnectionRefusedError()
        for curl in (subprocess.TimeoutExpired("curl.exe", 3), "", '{"id": "A"}', "[oops"):
            targets, calls = self.debug_targets_with(refused, curl)
            self.assertIsNone(targets, curl)
            self.assertEqual(len(calls), 1)


class StubDevTools(BaseHTTPRequestHandler):
    """A DevTools HTTP endpoint: /json/list answers the server's targets, and
    /json/activate/<id> records the id, as a debug browser does."""

    def do_GET(self):
        if self.path == "/json/list":
            body = json.dumps(self.server.targets).encode("utf-8")
        elif self.path.startswith("/json/activate/"):
            self.server.activated.append(self.path.rsplit("/", 1)[1])
            body = b"Target activated"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DebugPortCheck(unittest.TestCase):
    """The tab check against a real HTTP server standing in for the debug
    browser's port (9222 for Edge Dev on macOS): a page already open there is
    brought forward, and a second --open adds no tab."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-port-")
        self.server = HTTPServer(("127.0.0.1", 0), StubDevTools)
        self.server.targets, self.server.activated = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.notes = os.path.join(self.dir, "plan.md")
        with open(self.notes, "w", encoding="utf-8") as fh:
            fh.write("# Plan\n\n## 2026-10-01 Start\n\nx\n")
        self.saved = (herald.DEBUG_PORT, herald.CACHE_DIR, herald.open_in_browser, herald.prune,
                      herald.shutil.which, sys.argv, herald.resolve_browser)
        herald.DEBUG_PORT = str(self.server.server_address[1])
        # Any route but the debug Edge Dev, whatever this machine has
        # installed: DebugEdge covers that route's tab check.
        herald.resolve_browser = lambda: ("Google Chrome", "installed")
        herald.CACHE_DIR = os.path.join(self.dir, "pages")
        herald.shutil.which = lambda name: None  # no curl.exe: this is not WSL
        herald.prune = lambda: None
        self.opened = []

        def opener(path, route=None):
            # Opening adds the tab to the browser, marker and all.
            self.opened.append(path)
            self.server.targets.append({"id": "T%d" % len(self.opened), "type": "page",
                                        "url": herald.file_url(path) + "#herald"})
            return "Microsoft Edge Dev", "debug"

        herald.open_in_browser = opener

    def tearDown(self):
        (herald.DEBUG_PORT, herald.CACHE_DIR, herald.open_in_browser, herald.prune,
         herald.shutil.which, sys.argv, herald.resolve_browser) = self.saved
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.dir)

    def open_page(self):
        sys.argv = ["herald.py", self.notes, "--open"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            herald.main()
        return out.getvalue()

    def test_a_second_open_adds_no_tab(self):
        first = self.open_page()
        self.assertEqual(len(self.opened), 1)
        self.assertIn("opened in Microsoft Edge Dev", first)
        second = self.open_page()
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.server.activated, ["T1"])
        self.assertIn("found in the debug browser on port %s" % herald.DEBUG_PORT, second)

    def test_a_tab_closed_in_the_browser_is_reopened(self):
        self.open_page()
        self.server.targets[:] = []
        self.assertIn("was closed; reopening", self.open_page())
        self.assertEqual(len(self.opened), 2)

    def open_booklet(self, *paths):
        sys.argv = ["herald.py"] + list(paths) + ["--open"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            herald.main()
        return out.getvalue()

    def test_a_booklet_tab_on_one_of_its_pages_is_its_tab(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        first = self.open_booklet(self.notes, other)
        self.assertEqual(len(self.opened), 1)
        front = first.splitlines()[0]
        # The reader follows a sidebar link: the same tab now shows a member page.
        book = os.path.basename(front)[:-len(".html")]
        member = os.path.join(herald.CACHE_DIR, herald.member_channel(book, other) + ".html")
        self.server.targets[0]["url"] = herald.file_url(member) + "#herald"
        second = self.open_booklet(self.notes, other)
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.server.activated, ["T1"])
        self.assertNotIn("was closed", second)
        self.assertIn("on one of its pages", second)

    def test_another_booklets_page_is_not_this_booklets_tab(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        front = self.open_booklet(self.notes, other).splitlines()[0]
        book = os.path.basename(front)[:-len(".html")]
        stranger = os.path.join(herald.CACHE_DIR, book + "x--other-00000000.html")
        self.server.targets[0]["url"] = herald.file_url(stranger) + "#herald"
        self.assertIn("was closed; reopening", self.open_booklet(self.notes, other))
        self.assertEqual(len(self.opened), 2)

    def test_a_channel_that_only_looks_like_a_member_is_not_the_booklets_tab(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        self.open_booklet(self.notes, other, "--channel", "notes")
        # A lone page the user named notes--draft: not one of the booklet's.
        draft = os.path.join(herald.CACHE_DIR, "notes--draft.html")
        self.server.targets[0]["url"] = herald.file_url(draft) + "#herald"
        second = self.open_booklet(self.notes, other, "--channel", "notes")
        self.assertIn("was closed; reopening", second)
        self.assertNotIn("on one of its pages", second)
        self.assertEqual((len(self.opened), self.server.activated), (2, []))
        # The booklet's real page of a file it holds is still its tab.
        member = os.path.join(herald.CACHE_DIR, herald.member_channel("notes", other) + ".html")
        self.server.targets[1]["url"] = herald.file_url(member) + "#herald"
        self.assertIn("on one of its pages", self.open_booklet(self.notes, other, "--channel", "notes"))
        self.assertEqual((len(self.opened), self.server.activated), (2, ["T2"]))

    def test_a_lone_open_takes_a_booklet_tab_on_that_files_page(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        front = self.open_booklet(self.notes, other).splitlines()[0]
        book = os.path.basename(front)[:-len(".html")]
        member = os.path.join(herald.CACHE_DIR, herald.member_channel(book, self.notes) + ".html")
        self.server.targets[0]["url"] = herald.file_url(member) + "#herald"
        out = self.open_page()
        self.assertEqual((len(self.opened), self.server.activated), (1, ["T1"]))
        self.assertIn("tab already open for channel '%s' as its page in booklet '%s'"
                      % (herald.md_channel(self.notes), book), out)
        self.assertIn("No second tab opened.", out)
        self.assertNotIn("opened in", out)
        # No tab shows the lone page, so its state does not say one does.
        state = herald.channel_paths(herald.md_channel(self.notes))[2]
        self.assertFalse(herald.read_state(state).get("window_open"))

    def test_a_lone_open_never_takes_the_booklets_own_page_even_of_its_newest_file(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n\n## 2026-09-01 Older\n\ny\n")
        book = self.open_booklet(self.notes, other).splitlines()[0]
        # The booklet's own page shows its newest file, this one, but a tab
        # there may be held on another file by an edited draft: not its tab.
        self.server.targets[0]["url"] = herald.file_url(book) + "#herald"
        out = self.open_page()
        self.assertIn("opened in", out)
        self.assertNotIn("as its page in booklet", out)
        self.assertEqual((len(self.opened), self.server.activated), (2, []))
        self.assertEqual(os.path.realpath(self.opened[-1]), os.path.realpath(
            os.path.join(herald.CACHE_DIR, herald.md_channel(self.notes) + ".html")))

    def test_a_lone_open_of_a_file_just_made_newest_does_not_take_the_booklets_own_page(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n\n## 2026-11-01 Newer\n\nz\n")
        book = self.open_booklet(self.notes, other).splitlines()[0]
        # The tab on the booklet's own page shows the other file, the newest.
        self.server.targets[0]["url"] = herald.file_url(book) + "#herald"
        # This file becomes the newest by its own render: that tab still
        # shows the other file and goes to its page, so this one opens.
        with open(self.notes, "a", encoding="utf-8") as fh:
            fh.write("\n## 2026-12-01 Newest\n\nw\n")
        out = self.open_page()
        self.assertIn("opened in", out)
        self.assertNotIn("as its page in booklet", out)
        self.assertEqual((len(self.opened), self.server.activated), (2, []))
        self.assertEqual(os.path.realpath(self.opened[-1]), os.path.realpath(
            os.path.join(herald.CACHE_DIR, herald.md_channel(self.notes) + ".html")))

    def test_a_lone_open_naming_its_page_opens_that_page(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        front = self.open_booklet(self.notes, other).splitlines()[0]
        book = os.path.basename(front)[:-len(".html")]
        member = os.path.join(herald.CACHE_DIR, herald.member_channel(book, self.notes) + ".html")
        self.server.targets[0]["url"] = herald.file_url(member) + "#herald"
        target = os.path.join(self.dir, "x.html")
        for named, page in ((["--out", target], target),
                            (["--channel", "mine"], os.path.join(herald.CACHE_DIR, "mine.html"))):
            opened = len(self.opened)
            sys.argv = ["herald.py", self.notes] + named + ["--open"]
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                herald.main()
            self.assertIn("opened in", out.getvalue(), named)
            self.assertNotIn("as its page in booklet", out.getvalue(), named)
            self.assertEqual(len(self.opened), opened + 1, named)
            self.assertEqual(os.path.realpath(self.opened[-1]), os.path.realpath(page), named)
            # Its booklet page still follows the file.
            self.assertIn("also refreshed its page in booklet '%s'" % book, out.getvalue(), named)
        self.assertEqual(self.server.activated, [])

    def test_a_lone_open_does_not_take_a_booklet_tab_on_another_file(self):
        other = os.path.join(self.dir, "other.md")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("# Other\n")
        front = self.open_booklet(self.notes, other).splitlines()[0]
        book = os.path.basename(front)[:-len(".html")]
        member = os.path.join(herald.CACHE_DIR, herald.member_channel(book, other) + ".html")
        self.server.targets[0]["url"] = herald.file_url(member) + "#herald"
        self.assertIn("opened in", self.open_page())
        self.assertEqual((len(self.opened), self.server.activated), (2, []))
        # Its own tab, once open, is the one it takes.
        self.assertIn("found in the debug browser", self.open_page())
        self.assertEqual((len(self.opened), self.server.activated), (2, ["T2"]))

    def test_the_page_open_before_any_state_is_still_found(self):
        page = os.path.join(herald.CACHE_DIR, herald.md_channel(self.notes) + ".html")
        self.server.targets.append({"id": "X", "type": "page", "url": herald.file_url(page) + "#herald"})
        self.assertIn("tab already open", self.open_page())
        self.assertEqual((self.opened, self.server.activated), ([], ["X"]))


class MacBrowser(unittest.TestCase):
    """macOS opens pages by `open location`, naming the app on every open, so
    the system default browser is never changed: HERALD_BROWSER, else the
    reeve pick, else the config file, else Microsoft Edge Dev (through its
    debug port, see DebugEdge), else Microsoft Edge, else the default."""

    def setUp(self):
        # Resolved, so a symlinked pick and the bundles here compare alike
        # (macOS temp folders sit behind the /var -> /private/var link).
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="herald-mac-"))
        self.apps = set()
        self.saved = (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, os.environ.get("HERALD_BROWSER"),
                      herald.LAUNCH_SERVICES, herald.REEVE_BROWSER_FILE, herald.WSL,
                      herald.find_chrome)
        isdir = os.path.isdir
        herald.MAC = True
        herald.CONFIG_FILE = os.path.join(self.dir, "config.json")
        herald.LAUNCH_SERVICES = os.path.join(self.dir, "launchservices.plist")  # none recorded
        herald.REEVE_BROWSER_FILE = os.path.join(self.dir, "reeve", "config", "browser-chrome")
        herald.os.path.isdir = lambda p: p in self.apps or (not p.endswith(".app") and isdir(p))
        os.environ.pop("HERALD_BROWSER", None)

    def tearDown(self):
        (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, browser, herald.LAUNCH_SERVICES,
         herald.REEVE_BROWSER_FILE, herald.WSL, herald.find_chrome) = self.saved
        if browser is None:
            os.environ.pop("HERALD_BROWSER", None)
        else:
            os.environ["HERALD_BROWSER"] = browser
        shutil.rmtree(self.dir)

    def config(self, text):
        with open(herald.CONFIG_FILE, "w", encoding="utf-8") as fh:
            fh.write(text)

    def reeve_pick(self, text):
        os.makedirs(os.path.dirname(herald.REEVE_BROWSER_FILE), exist_ok=True)
        with open(herald.REEVE_BROWSER_FILE, "w", encoding="utf-8") as fh:
            fh.write(text)

    def app(self, name):
        """A stand-in app bundle under the test folder: its executable's path,
        the .app counted as installed."""
        bundle = os.path.join(self.dir, "Apps", name + ".app")
        exe = os.path.join(bundle, "Contents", "MacOS", name)
        os.makedirs(os.path.dirname(exe))
        with open(exe, "w") as fh:
            fh.write("")
        self.apps.add(bundle)
        return exe

    def test_the_reeve_pick_beats_config_and_detection_and_loses_to_the_variable(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app", "/Applications/Microsoft Edge.app"}
        self.reeve_pick(self.app("Google Chrome") + "\n")
        why = "the reeve browser pick in %s" % herald.REEVE_BROWSER_FILE
        (browser, said), _, err = quiet(herald.resolve_browser)
        self.assertEqual((browser, said), ("Google Chrome", why))
        self.assertEqual(err, "")
        # config.json naming another browser: the pick wins, and one line
        # says config.json is ignored, naming both and how to change the pick.
        self.config('{"browser": "Firefox"}')
        (browser, said), _, err = quiet(herald.resolve_browser)
        self.assertEqual((browser, said), ("Google Chrome", why))
        self.assertEqual(err.count("\n"), 1, err)
        for part in ('ignoring "browser" (Firefox) in %s' % herald.CONFIG_FILE,
                     "Google Chrome", herald.REEVE_BROWSER_FILE, "`reeve-browser choose <name>`"):
            self.assertIn(part, err)
        # config.json naming the picked browser: nothing to say.
        self.config('{"browser": "google chrome"}')
        self.assertEqual(quiet(herald.resolve_browser)[::2], (("Google Chrome", why), ""))
        # The variable beats both, silently.
        self.config('{"browser": "Firefox"}')
        os.environ["HERALD_BROWSER"] = "Safari"
        self.assertEqual(quiet(herald.resolve_browser)[::2], (("Safari", "HERALD_BROWSER"), ""))

    def test_config_is_used_where_there_is_no_pick(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        self.config('{"browser": "Firefox"}')
        self.assertEqual(quiet(herald.resolve_browser)[::2], (("Firefox", herald.CONFIG_FILE), ""))
        # A pick that cannot be used counts as none: config.json, not detection.
        self.reeve_pick("/nowhere/Google Chrome.app/Contents/MacOS/Google Chrome")
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route, ("Firefox", herald.CONFIG_FILE))
        self.assertIn("does not exist", err)
        self.assertNotIn('ignoring "browser"', err)

    def test_a_symlinked_pick_follows_the_link_into_its_app(self):
        exe = self.app("Google Chrome")
        link = os.path.join(self.dir, "bin", "chrome")
        os.makedirs(os.path.dirname(link))
        os.symlink(exe, link)
        self.reeve_pick(link)
        self.assertEqual(quiet(herald.resolve_browser)[::2],
                         (("Google Chrome", "the reeve browser pick in %s"
                           % herald.REEVE_BROWSER_FILE), ""))

    def test_on_wsl_only_a_windows_pick_is_followed(self):
        herald.MAC, herald.WSL = False, True
        chrome = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
        herald.find_chrome = lambda: chrome
        why = "the reeve browser pick in %s" % herald.REEVE_BROWSER_FILE
        # A Linux-side pick: one warning, then Windows Chrome as before.
        linux = self.app("chrome")
        self.reeve_pick(linux)
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route[0], None)
        self.assertNotEqual(route[1], why)
        self.assertEqual(err, "herald: reeve's pick is a Linux browser (%s); herald opens pages "
                              "in Windows, using %s\n" % (linux, chrome))
        # ... or config.json, when it names one, and the warning says so.
        self.config('{"browser": "/mnt/c/Tools/chrome.exe"}')
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route[0], "/mnt/c/Tools/chrome.exe")
        self.assertTrue(route[1].startswith(herald.CONFIG_FILE), route)
        self.assertTrue(route[1].endswith("skipped on WSL"), route)
        self.assertIn("using /mnt/c/Tools/chrome.exe", err)
        self.assertEqual(err.count("\n"), 1, err)
        os.remove(herald.CONFIG_FILE)
        # A Windows .exe pick is followed as the command.
        exe = os.path.join(self.dir, "Windows", "chrome.exe")
        os.makedirs(os.path.dirname(exe))
        with open(exe, "w") as fh:
            fh.write("")
        self.reeve_pick(exe)
        self.assertEqual(quiet(herald.resolve_browser)[::2], ((exe, why), ""))

    def test_on_wsl_a_skipped_pick_never_opens_a_linux_browser(self):
        herald.MAC, herald.WSL = False, True
        linux = self.app("chrome")
        self.reeve_pick(linux)
        page = "/tmp/2026-12-30-abc-1077.html"
        # No Windows browser and no config.json: the warning says so, and
        # does not claim the system default as a browser.
        herald.find_chrome = lambda: None
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route[0], None)
        self.assertIn("no Windows browser was found", err)
        self.assertNotIn("using the system default", err)
        # Only Linux Chrome on PATH (find_chrome's Linux fallback): not
        # counted as Windows, and the warning names the fallback.
        herald.find_chrome = lambda: "/usr/bin/google-chrome"
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route[0], None)
        self.assertTrue(route[1].endswith("skipped on WSL"), route)
        self.assertNotIn("/usr/bin/google-chrome", err)
        for part in ("no Windows browser was found", "wslview", "--open-url opens nothing"):
            self.assertIn(part, err)
        calls = []
        saved = herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which
        herald.subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
        herald.subprocess.run = lambda cmd, **kw: calls.append(cmd)
        herald.shutil.which = lambda name: name if name == "wslview" else None
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                opened = herald.launch(page, page, lambda: False, route=route)
                refused = herald.launch(page, page, lambda: False, default=False, route=route)
        finally:
            herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which = saved
        self.assertEqual(opened, ("wslview", "default"))
        self.assertEqual(refused, (None, None))
        self.assertEqual(calls, [["wslview", page]])
        # No wslview: never xdg-open (it can start the skipped Linux
        # browser), but Windows' own default browser through cmd.exe, given
        # the page's Windows path; with no cmd.exe, nothing, and the fix.
        win = "\\\\wsl.localhost\\Ubuntu\\tmp\\2026-12-30-abc-1077.html"

        kws = []

        def run(cmd, **kw):
            calls.append(cmd)
            kws.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, 0, stdout=win + "\n")
        for found, expected in (
                ({"xdg-open", "open", "wslpath", "cmd.exe"},
                 [["wslpath", "-w", page], ["cmd.exe", "/c", "start", "", win]]),
                ({"xdg-open", "open", "wslpath"}, [])):
            calls = []
            saved = herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which
            herald.subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
            herald.subprocess.run = run
            herald.shutil.which = lambda name: name if name in found else None
            try:
                with contextlib.redirect_stderr(io.StringIO()) as said:
                    opened = herald.launch(page, page, lambda: False, route=route)
            finally:
                herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which = saved
            self.assertEqual(calls, expected)
            if expected:
                (_, kw), = [k for k in kws if k[0][0] == "cmd.exe"]
                self.assertEqual(kw.get("cwd"), "/mnt/c")
                self.assertEqual(kw.get("timeout"), 15)
                self.assertEqual(kw.get("stdin"), subprocess.DEVNULL)
                self.assertEqual(opened, ("the Windows default browser (cmd.exe /c start)",
                                          "default"))
            else:
                self.assertEqual(opened, (None, None))
                for part in ("opened nothing", "Install wslu", "reeve-browser choose",
                             "Windows .exe"):
                    self.assertIn(part, said.getvalue())
        # A failing opener: wslview exiting 1 falls on to cmd.exe; cmd.exe
        # exiting 1 opens nothing and prints the fix.
        def failing(bad):
            def run_bad(cmd, **kw):
                calls.append(cmd)
                if cmd[0] in bad:
                    how = bad[cmd[0]]
                    if how == "exit1":
                        # a real run: exit 1 only raises under check=True
                        if kw.get("check"):
                            raise subprocess.CalledProcessError(1, cmd)
                        return subprocess.CompletedProcess(cmd, 1, stdout="")
                    if how == "missing":
                        raise FileNotFoundError(cmd[0])
                    raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
                return subprocess.CompletedProcess(cmd, 0, stdout=win + "\n")
            return run_bad
        for found, bad, expected, want in (
                ({"wslview", "wslpath", "cmd.exe"}, {"wslview": "exit1"},
                 [["wslview", page], ["wslpath", "-w", page],
                  ["cmd.exe", "/c", "start", "", win]],
                 ("the Windows default browser (cmd.exe /c start)", "default")),
                ({"wslpath", "cmd.exe"}, {"cmd.exe": "exit1"},
                 [["wslpath", "-w", page], ["cmd.exe", "/c", "start", "", win]],
                 (None, None)),
                ({"wslpath", "cmd.exe"}, {"cmd.exe": "missing"},
                 [["wslpath", "-w", page], ["cmd.exe", "/c", "start", "", win]],
                 (None, None)),
                ({"wslpath", "cmd.exe"}, {"cmd.exe": "timeout"},
                 [["wslpath", "-w", page], ["cmd.exe", "/c", "start", "", win]],
                 (None, None))):
            calls = []
            saved = herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which
            herald.subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
            herald.subprocess.run = failing(bad)
            herald.shutil.which = lambda name: name if name in found else None
            try:
                with contextlib.redirect_stderr(io.StringIO()) as said:
                    opened = herald.launch(page, page, lambda: False, route=route)
            finally:
                herald.subprocess.Popen, herald.subprocess.run, herald.shutil.which = saved
            self.assertEqual(calls, expected)
            self.assertEqual(opened, want)
            if want[0] is None:
                for part in ("opened nothing", "Install wslu", "Windows .exe"):
                    self.assertIn(part, said.getvalue())
        # config.json "firefox" is not a Windows browser either: not used,
        # and the warning says so.
        self.config('{"browser": "firefox"}')
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route, (None, herald.WSL_SKIPPED_PICK % linux))
        self.assertIn('"browser" (firefox) in %s is not a Windows .exe, not used'
                      % herald.CONFIG_FILE, err)
        self.assertIn("no Windows browser was found", err)
        self.assertEqual(err.count("\n"), 1, err)
        # ... and with Windows Chrome there, that is the browser used.
        chrome = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
        herald.find_chrome = lambda: chrome
        (route, _, err) = quiet(herald.resolve_browser)
        self.assertEqual(route, (None, herald.WSL_SKIPPED_PICK % linux))
        self.assertIn("herald opens pages in Windows, using %s" % chrome, err)
        self.assertIn("(firefox)", err)

    def test_off_macos_the_reeve_pick_is_the_command(self):
        exe = self.app("chromium")
        self.reeve_pick(exe)
        herald.MAC = False
        self.assertEqual(herald.resolve_browser(),
                         (exe, "the reeve browser pick in %s" % herald.REEVE_BROWSER_FILE))

    def test_a_missing_or_bad_reeve_pick_falls_through(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        # No file: silent.
        (browser, _), _, err = quiet(herald.resolve_browser)
        self.assertEqual((browser, err), ("Microsoft Edge Dev", ""))
        loose = os.path.join(self.dir, "loose-chrome")
        with open(loose, "w") as fh:
            fh.write("")
        for text, said in (("", "it is empty"),
                           ("\n  \n", "it is empty"),
                           ("Applications/Google Chrome", "is not an absolute path"),
                           ("/nowhere/Google Chrome.app/Contents/MacOS/Google Chrome",
                            "does not exist"),
                           (loose, "is not inside a .app bundle")):
            self.reeve_pick(text)
            (browser, _), _, err = quiet(herald.resolve_browser)
            self.assertEqual(browser, "Microsoft Edge Dev", text)
            self.assertIn("ignoring %s: " % herald.REEVE_BROWSER_FILE, err)
            self.assertIn(said, err)
            self.assertEqual(err.count("\n"), 1, err)
        # Unreadable: a folder where the file should be, then bytes that are not text.
        os.remove(herald.REEVE_BROWSER_FILE)
        os.mkdir(herald.REEVE_BROWSER_FILE)
        (browser, _), _, err = quiet(herald.resolve_browser)
        self.assertEqual(browser, "Microsoft Edge Dev")
        self.assertIn("could not read it", err)
        os.rmdir(herald.REEVE_BROWSER_FILE)
        with open(herald.REEVE_BROWSER_FILE, "wb") as fh:
            fh.write(b"/\xff\xfe")
        (browser, _), _, err = quiet(herald.resolve_browser)
        self.assertEqual(browser, "Microsoft Edge Dev")
        self.assertIn("could not read it", err)

    def test_reeve_home_moves_the_pick(self):
        # A fresh process, so REEVE_HOME is read as herald reads it at import.
        reeve = os.path.join(self.dir, "elsewhere")
        exe = self.app("Google Chrome") if sys.platform == "darwin" else self.app("chromium")
        os.makedirs(os.path.join(reeve, "config"))
        with open(os.path.join(reeve, "config", "browser-chrome"), "w") as fh:
            fh.write(exe + "\n")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
        sock.close()  # a port nothing answers on, never the user's debug browser
        env = dict(os.environ, HERALD_HOME=os.path.join(self.dir, "home"), REEVE_HOME=reeve,
                   HERALD_DEBUG_PORT=port)
        env.pop("HERALD_BROWSER", None)
        res = subprocess.run([sys.executable, os.path.join(SKILL, "herald.py"), "--which-browser"],
                             capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        name = "Google Chrome" if sys.platform == "darwin" else exe
        self.assertIn("browser: %s (the reeve browser pick in %s)"
                      % (name, os.path.join(reeve, "config", "browser-chrome")), res.stdout)

    def test_edge_dev_first_then_edge_then_the_default(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app", "/Applications/Microsoft Edge.app"}
        self.assertEqual(herald.resolve_browser(),
                         ("Microsoft Edge Dev", "/Applications/Microsoft Edge Dev.app is installed"))
        self.apps = {os.path.expanduser("~/Applications/Microsoft Edge Dev.app")}
        self.assertEqual(herald.resolve_browser()[0], "Microsoft Edge Dev")
        self.apps = {"/Applications/Microsoft Edge.app"}
        self.assertEqual(herald.resolve_browser()[0], "Microsoft Edge")
        self.apps = set()
        self.assertEqual(herald.resolve_browser(),
                         (None, "neither Microsoft Edge Dev nor Microsoft Edge is installed"))

    def test_the_environment_beats_the_config_beats_the_default(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        self.config('{"browser": "Firefox"}')
        self.assertEqual(herald.resolve_browser(), ("Firefox", herald.CONFIG_FILE))
        os.environ["HERALD_BROWSER"] = "Safari"
        self.assertEqual(herald.resolve_browser(), ("Safari", "HERALD_BROWSER"))

    def test_a_broken_config_is_warned_about_and_ignored(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        for text, said in (("{nope", "not valid JSON"), ('{"browser": 3}', "expected an app")):
            self.config(text)
            (browser, _), _, err = quiet(herald.resolve_browser)
            self.assertEqual(browser, "Microsoft Edge Dev")
            self.assertIn(said, err)

    def open_with(self, fail=()):
        """open_in_browser on macOS with `open` faked: returns its result and
        the commands it ran; a command whose app is in `fail` fails."""
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "osascript" and cmd[-2] in fail:
                raise subprocess.CalledProcessError(1, cmd)
            return subprocess.CompletedProcess(cmd, 0)

        saved = herald.subprocess.run, herald.wait_for_tab, herald.shutil.which
        herald.subprocess.run = run
        herald.wait_for_tab = lambda path: True
        herald.shutil.which = lambda name: None  # no wslpath: a macOS file URL
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                return herald.open_in_browser("/tmp/herald page.html"), calls
        finally:
            herald.subprocess.run, herald.wait_for_tab, herald.shutil.which = saved

    def test_it_opens_the_whole_marked_url_by_open_location(self):
        # Not `open -a`: it hands a file URL over as a document and drops
        # #herald, so the extension never groups the tab. Edge, not Edge Dev:
        # Edge Dev goes through its debug port instead (DebugEdge below).
        self.apps = {"/Applications/Microsoft Edge.app"}
        url = "file:///tmp/herald%20page.html#herald"
        result, calls = self.open_with()
        self.assertEqual(result, ("Microsoft Edge", "debug"))
        self.assertEqual(calls, [[
            "osascript",
            "-e", "on run argv",
            "-e", "tell application (item 1 of argv)",
            "-e", "open location (item 2 of argv)",
            # To the front, as `open -a` did, extension or not.
            "-e", "activate",
            "-e", "end tell",
            "-e", "end run",
            "Microsoft Edge", url]])
        self.assertTrue(calls[0][-1].endswith("#herald"))

    def test_the_url_and_app_go_in_as_arguments_never_into_the_script(self):
        # A quote or backslash in either cannot break or change the script.
        app, url = 'Odd "Browser" \\ Beta', 'http://localhost:5173/?q="a\\b"#/x'
        cmd = herald.mac_open_command(app, url)
        self.assertEqual(cmd[-2:], [app, url])
        script = [cmd[i + 1] for i, part in enumerate(cmd) if part == "-e"]
        self.assertEqual(script, list(herald.OPEN_LOCATION))
        self.assertFalse(any(app in line or url in line for line in script))

    def test_a_failed_app_falls_back_to_the_default_browser(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        result, calls = self.open_with(fail=("Microsoft Edge",))
        url = "file:///tmp/herald%20page.html#herald"
        self.assertEqual(calls, [herald.mac_open_command("Microsoft Edge", url), ["open", url]])
        self.assertEqual(result[0], "open")
        # No browser installed: the system default, by plain `open`.
        self.apps = set()
        self.assertEqual(self.open_with()[1], [["open", url]])

    def default_browser(self, handlers):
        with open(herald.LAUNCH_SERVICES, "wb") as fh:
            plistlib.dump({"LSHandlers": handlers}, fh, fmt=plistlib.FMT_BINARY)

    def test_the_default_browser_is_told_by_bundle_id_so_the_marker_survives(self):
        # Plain `open url` hands a file URL over as a document and drops
        # #herald; `open location` sent to the default browser keeps it.
        self.default_browser([{"LSHandlerURLScheme": "mailto", "LSHandlerRoleAll": "com.apple.mail"},
                              {"LSHandlerURLScheme": "https", "LSHandlerRoleAll": "com.microsoft.edgemac.dev"}])
        url = "file:///tmp/herald%20page.html#herald"
        result, calls = self.open_with()
        self.assertEqual(calls, [herald.mac_open_command("com.microsoft.edgemac.dev", url, by_id=True)])
        self.assertEqual(calls[0][:13], ["osascript", "-e", "on run argv",
                                         "-e", "tell application id (item 1 of argv)",
                                         "-e", "open location (item 2 of argv)", "-e", "activate",
                                         "-e", "end tell", "-e", "end run"])
        self.assertEqual(result[0], "open")
        # After the chosen app failed, too.
        self.apps = {"/Applications/Microsoft Edge.app"}
        _, calls = self.open_with(fail=("Microsoft Edge",))
        self.assertEqual(calls, [herald.mac_open_command("Microsoft Edge", url),
                                 herald.mac_open_command("com.microsoft.edgemac.dev", url, by_id=True)])
        # The default refuses it: plain `open` is the last resort.
        self.apps = set()
        _, calls = self.open_with(fail=("com.microsoft.edgemac.dev",))
        self.assertEqual(calls, [herald.mac_open_command("com.microsoft.edgemac.dev", url, by_id=True),
                                 ["open", url]])

    def test_default_browser_id_reads_launch_services(self):
        self.assertIsNone(herald.default_browser_id(), "nothing recorded")
        self.default_browser([{"LSHandlerURLScheme": "http", "LSHandlerRoleAll": "org.mozilla.firefox"}])
        self.assertEqual(herald.default_browser_id(), "org.mozilla.firefox")
        self.default_browser([{"LSHandlerURLScheme": "http", "LSHandlerRoleAll": "org.mozilla.firefox"},
                              {"LSHandlerURLScheme": "https", "LSHandlerRoleAll": "com.brave.Browser"}])
        self.assertEqual(herald.default_browser_id(), "com.brave.Browser", "https wins")
        with open(herald.LAUNCH_SERVICES, "wb") as fh:
            fh.write(b"not a plist")
        self.assertIsNone(herald.default_browser_id(), "unreadable")

    def test_install_extension_copies_into_herald_home(self):
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        saved = herald.WSL, herald.HERALD_HOME
        herald.WSL, herald.HERALD_HOME = False, self.dir
        try:
            _, out, _ = quiet(herald.install_extension)
            # The extensions page of the browser herald uses, not always Edge's.
            os.environ["HERALD_BROWSER"] = "Google Chrome"
            _, chrome_out, _ = quiet(herald.install_extension)
        finally:
            herald.WSL, herald.HERALD_HOME = saved
        dest = os.path.join(self.dir, "extension")
        self.assertEqual(sorted(os.listdir(dest)), ["background.js", "manifest.json"])
        self.assertEqual(out.splitlines()[0], dest)
        self.assertIn("edge://extensions", out)
        self.assertIn("Allow access to file URLs", out)
        self.assertIn("chrome://extensions", chrome_out)
        self.assertNotIn("edge://", chrome_out)

    def test_the_extensions_page_is_the_browsers_own(self):
        for browser, page in (("Microsoft Edge Dev", "edge://extensions"),
                              ("Microsoft Edge", "edge://extensions"),
                              ("/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                               "edge://extensions"),
                              ("Brave Browser", "brave://extensions"),
                              ("brave-browser", "brave://extensions"),
                              ("Google Chrome", "chrome://extensions"),
                              ("Chromium", "chrome://extensions"),
                              ("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
                               "chrome://extensions"),
                              ("", "chrome://extensions")):
            self.assertEqual(herald.extensions_page(browser), page, browser)
        # No browser named: the one resolve_browser picks.
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        self.assertEqual(herald.extensions_page(), "edge://extensions")
        self.config('{"browser": "Brave Browser"}')
        self.assertEqual(herald.extensions_page(), "brave://extensions")
        os.environ["HERALD_BROWSER"] = "Google Chrome"
        self.assertEqual(herald.extensions_page(), "chrome://extensions")


class StubDebugEdge(BaseHTTPRequestHandler):
    """The debug Edge Dev's port: answers only while server.up, records each
    new tab (PUT /json/new) by the URL it was given, and each activate."""

    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.server.up:
            self.send_error(503)
        elif self.path == "/json/version":
            self.reply(b'{"Browser": "Edg/999.0.0.0"}')
        elif self.path.startswith("/json/activate/"):
            self.server.activated.append(self.path.rsplit("/", 1)[1])
            self.reply(b"Target activated")
        elif self.path == "/json/list":
            self.reply(json.dumps([{"id": "N%d" % (i + 1), "type": "page", "url": url}
                                   for i, url in enumerate(self.server.opened)]).encode())
        elif self.path.startswith("/json/new"):
            # Current Chromium refuses a new tab by GET.
            self.send_error(405)
        else:
            self.send_error(404)

    def do_PUT(self):
        if not self.server.up or not self.path.startswith("/json/new?"):
            self.send_error(503)
            return
        # Decoded the way Chromium decodes it: the whole query, once.
        self.server.opened.append(urllib.parse.unquote(self.path.split("?", 1)[1]))
        self.reply(json.dumps({"id": "N%d" % len(self.server.opened), "type": "page"}).encode())

    def log_message(self, *args):
        pass


class DebugEdge(unittest.TestCase):
    """macOS with Edge Dev: only the debug profile. edge-debug runs before
    every open (it starts the debug Edge when the port does not answer and
    refuses a port another browser holds); the URL goes in through the port,
    never by `open location`, so an everyday-profile Edge Dev is never started
    or used. No real browser: the port is a stub, edge-debug and ps are faked."""

    DEBUG_PROC = ("39780 /Applications/Microsoft Edge Dev.app/Contents/MacOS/Microsoft Edge Dev "
                  "--user-data-dir=%s --remote-debugging-port=9222 --use-mock-keychain")
    EVERYDAY_PROC = "501 /Applications/Microsoft Edge Dev.app/Contents/MacOS/Microsoft Edge Dev"
    HELPER_PROC = ("777 /Applications/Microsoft Edge Dev.app/Contents/Frameworks/Microsoft Edge "
                   "Framework.framework/Versions/A/Helpers/Microsoft Edge Dev Helper.app/Contents/"
                   "MacOS/Microsoft Edge Dev Helper --type=renderer")
    PAGE = "/tmp/herald page.html"
    MARKED = "file:///tmp/herald%20page.html#herald"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-edge-")
        self.server = HTTPServer(("127.0.0.1", 0), StubDebugEdge)
        self.server.up, self.server.opened, self.server.activated = False, [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.apps = {"/Applications/Microsoft Edge Dev.app", "/Applications/Microsoft Edge.app"}
        self.calls, self.envs = [], []
        self.edge_debug = "/fake/bin/edge-debug"
        self.edge_debug_result = (0, "debug Edge up", "")
        self.edge_debug_starts = True
        self.ps = [self.DEBUG_PROC % herald.EDGE_DEBUG_PROFILE, self.HELPER_PROC]
        self.saved = (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir,
                      os.environ.get("HERALD_BROWSER"), herald.DEBUG_PORT, herald.shutil.which,
                      herald.subprocess.run, herald.subprocess.Popen, herald.wait_for_tab,
                      herald.extension_current, herald.start_debug_edge, herald.debug_new_tab,
                      os.environ.get("EDGE_DEBUG_PROFILE"))
        # Unset, as on the user's machine, unless a test sets it.
        os.environ.pop("EDGE_DEBUG_PROFILE", None)
        isdir = os.path.isdir
        herald.MAC = True
        herald.CONFIG_FILE = os.path.join(self.dir, "config.json")
        herald.os.path.isdir = lambda p: p in self.apps or (not p.endswith(".app") and isdir(p))
        os.environ.pop("HERALD_BROWSER", None)
        herald.DEBUG_PORT = str(self.server.server_address[1])
        # No curl.exe (not WSL), no wslpath; edge-debug where the test says.
        herald.shutil.which = lambda name: self.edge_debug if name == "edge-debug" else None
        herald.subprocess.run = self.fake_run
        herald.subprocess.Popen = lambda cmd, **kw: self.calls.append(cmd)
        herald.wait_for_tab = lambda path: self.fail("the debug route needs no wait for the tab")
        herald.extension_current = lambda: True
        herald.start_debug_edge = REAL_DEBUG_EDGE["start_debug_edge"]
        herald.debug_new_tab = REAL_DEBUG_EDGE["debug_new_tab"]

    def tearDown(self):
        (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, browser, herald.DEBUG_PORT,
         herald.shutil.which, herald.subprocess.run, herald.subprocess.Popen, herald.wait_for_tab,
         herald.extension_current, herald.start_debug_edge, herald.debug_new_tab,
         profile) = self.saved
        for name, value in (("HERALD_BROWSER", browser), ("EDGE_DEBUG_PROFILE", profile)):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.dir)

    def fake_run(self, cmd, **kw):
        """subprocess.run, faked: ps lists self.ps, edge-debug returns
        edge_debug_result and, on exit 0, "starts" the debug browser (the stub
        port comes up, or stays up). Anything else is recorded and succeeds,
        so a stray osascript or `open` shows in self.calls."""
        self.calls.append(cmd)
        if cmd[0] == "ps":
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(self.ps) + "\n", stderr="")
        if cmd[0] == self.edge_debug:
            self.envs.append(kw.get("env") or {})
            if isinstance(self.edge_debug_result, Exception):
                raise self.edge_debug_result
            code, out, err = self.edge_debug_result
            if code == 0 and self.edge_debug_starts:
                self.server.up = True
            return subprocess.CompletedProcess(cmd, code, stdout=out, stderr=err)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def open_page(self):
        """open_in_browser: (result, stdout, stderr), or (SystemExit, ...)."""
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                result = herald.open_in_browser(self.PAGE)
        except SystemExit as e:
            result = e
        return result, out.getvalue(), err.getvalue()

    def ran(self, name):
        return [c for c in self.calls if c[0] == name]

    def assert_never_plain_edge_dev(self):
        """No `open location`, no `open`, nothing that could start or reach an
        everyday-profile Edge Dev, and nothing quit or signalled."""
        self.assertEqual([c for c in self.calls if c[0] not in ("ps", self.edge_debug)], [])

    def test_port_down_starts_edge_debug_before_the_tab_opens(self):
        result, _, _ = self.open_page()
        self.assertEqual(result, ("Microsoft Edge Dev (debug profile, port %s, started with "
                                  "edge-debug)" % herald.DEBUG_PORT, "debug"))
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        # Through the port, the whole URL with its marker, and brought forward.
        self.assertEqual(self.server.opened, [self.MARKED])
        self.assertEqual(self.server.activated, ["N1"])
        # edge-debug is told herald's port; the profile stays its own default
        # when the user set none.
        self.assertEqual(self.envs[0]["EDGE_DEBUG_PORT"], herald.DEBUG_PORT)
        self.assertNotIn("EDGE_DEBUG_PROFILE", self.envs[0])
        self.assert_never_plain_edge_dev()

    def test_port_up_still_runs_edge_debug_then_delivers(self):
        # Its own instance is up: edge-debug says so (exit 0), the page goes in.
        self.server.up = True
        self.edge_debug_result = (0, "debug Edge already running on 127.0.0.1:9222", "")
        result, _, _ = self.open_page()
        self.assertEqual(result, ("Microsoft Edge Dev (debug profile, port %s)" % herald.DEBUG_PORT,
                                  "debug"))
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        self.assertEqual(self.envs[0]["EDGE_DEBUG_PORT"], herald.DEBUG_PORT)
        self.assertNotIn("EDGE_DEBUG_PROFILE", self.envs[0])
        self.assertEqual(self.server.opened, [self.MARKED])
        self.assertEqual(self.server.activated, ["N1"])
        self.assert_never_plain_edge_dev()

    def test_port_held_by_another_browser_stops_and_opens_nothing(self):
        # Something answers on the port, but it is not the debug Edge: edge-debug
        # refuses, and herald neither opens the tab there nor anywhere else.
        self.server.up = True
        self.edge_debug_result = (1, "", "port 9222 is held by another browser, not the debug "
                                         "profile; set EDGE_DEBUG_PORT\n")
        failed, out, _ = self.open_page()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("/fake/bin/edge-debug failed (exit 1): port 9222 is held by another browser, "
                      "not the debug profile", str(failed))
        self.assertIn("Not opened anywhere else", str(failed))
        self.assertNotIn("opened in", out)
        self.assertEqual((self.server.opened, self.server.activated), ([], []))
        self.assert_never_plain_edge_dev()
        # Missing edge-debug with the port up: the same stop, nothing opened.
        self.calls.clear()
        self.edge_debug = None
        failed, _, _ = self.open_page()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("edge-debug is not on PATH or in ~/.local/bin", str(failed))
        self.assertEqual(self.server.opened, [])
        self.assert_never_plain_edge_dev()

    def test_edge_debug_failing_stops_with_its_reason_and_opens_nothing(self):
        self.edge_debug_result = (1, "", "port 9222 is held by another browser, not the debug "
                                         "profile; set EDGE_DEBUG_PORT\n")
        failed, _, _ = self.open_page()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("/fake/bin/edge-debug failed (exit 1): port 9222 is held by another browser",
                      str(failed))
        self.assertIn("Not opened anywhere else", str(failed))
        self.assertEqual(self.server.opened, [])
        self.assert_never_plain_edge_dev()
        # It cannot run, or runs past its time.
        for broken, said in ((OSError("permission denied"), "could not run /fake/bin/edge-debug"),
                             (subprocess.TimeoutExpired("edge-debug", 30), "did not finish within 30s")):
            self.calls.clear()
            self.edge_debug_result = broken
            failed, _, _ = self.open_page()
            self.assertIsInstance(failed, SystemExit)
            self.assertIn(said, str(failed))
            self.assert_never_plain_edge_dev()
        # It says it worked, but the port never answers.
        self.calls.clear()
        self.edge_debug_result, self.edge_debug_starts = (0, "ok", ""), False
        failed, _, _ = self.open_page()
        self.assertIn("finished, but nothing answers on port %s" % herald.DEBUG_PORT, str(failed))
        self.assertEqual(self.server.opened, [])
        self.assert_never_plain_edge_dev()

    def test_edge_debug_missing_stops_and_opens_nothing(self):
        self.edge_debug = None  # not on PATH, and HOME is a scratch folder: no ~/.local/bin
        failed, _, _ = self.open_page()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("edge-debug is not on PATH or in ~/.local/bin", str(failed))
        self.assertEqual((self.ran("osascript"), self.ran("open"), self.server.opened), ([], [], []))
        self.assertEqual([c[0] for c in self.calls], ["ps"])
        # Found in ~/.local/bin when PATH lacks it.
        local = os.path.join(os.path.expanduser("~/.local/bin"), "edge-debug")
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(local, 0o755)
        try:
            self.assertEqual(herald.edge_debug_command(), local)
        finally:
            shutil.rmtree(os.path.expanduser("~/.local"))

    def test_an_everyday_edge_dev_running_is_not_used_and_said(self):
        self.ps.append(self.EVERYDAY_PROC)
        for up in (True, False):
            self.calls.clear()
            self.server.up, self.server.opened = up, []
            result, _, _ = self.open_page()
            self.assertEqual(result[1], "debug")
            self.assertIn("an everyday-profile Microsoft Edge Dev is running too (pid 501): left "
                          "alone, nothing opened in it", result[0])
            # Its own port, never the everyday app, and nothing quit.
            self.assertEqual(self.server.opened, [self.MARKED])
            self.assert_never_plain_edge_dev()
            self.assertEqual(len(self.ran(self.edge_debug)), 1)

    def test_everyday_edge_dev_reads_main_processes_off_the_debug_profile(self):
        profile = herald.EDGE_DEBUG_PROFILE
        self.ps = [self.DEBUG_PROC % profile, self.HELPER_PROC, self.EVERYDAY_PROC,
                   # Another profile that only starts like the debug one: not
                   # the debug profile, not the everyday one either.
                   self.DEBUG_PROC.replace("39780", "602") % (profile + "-old"),
                   "603 /Users/x/Applications/Microsoft Edge Dev.app/Contents/MacOS/Microsoft Edge Dev "
                   "--profile-directory=Default",
                   "604 /Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                   "605 /usr/bin/grep Microsoft Edge Dev.app/Contents/MacOS/Microsoft Edge Dev"]
        self.assertEqual(herald.everyday_edge_dev(), ["501", "603"])
        self.ps = [self.DEBUG_PROC % profile]
        self.assertEqual(herald.everyday_edge_dev(), [])

    def test_everyday_edge_dev_is_windowed_on_the_default_profile_only(self):
        exe = "/Applications/Microsoft Edge Dev.app/Contents/MacOS/Microsoft Edge Dev"
        default = herald.EDGE_DEV_EVERYDAY_PROFILE
        self.assertEqual(default, os.path.join(os.path.expanduser("~"), "Library",
                                               "Application Support", "Microsoft Edge Dev"))
        debug = herald.EDGE_DEBUG_PROFILE
        # The household's browser folder. everyday_edge_dev() never reads
        # REEVE_HOME: this stands for any non-default folder.
        reeve_profile = os.path.join(self.dir, "reeve home", "state", "browser", "profile")
        url = "https://example.com"
        cases = [
            # The household's headless browser, exactly as ps shows it.
            ("%s --headless=new --remote-debugging-port=9333 --user-data-dir=%s"
             % (exe, reeve_profile), False),
            ("%s --headless --user-data-dir=%s" % (exe, default), False),
            ("%s --headless" % exe, False),
            # Windowed, but on any non-default folder, e.g. under REEVE_HOME:
            # not everyday.
            ("%s --remote-debugging-port=9333 --user-data-dir=%s" % (exe, reeve_profile),
             False),
            # Windowed on the everyday profile: named.
            (exe, True),
            ("%s --profile-directory=Default" % exe, True),
            ("%s --user-data-dir=%s" % (exe, default), True),
            ("%s --user-data-dir=%s/" % (exe, default), True),
            # A positional URL after the folder reads as part of it in ps:
            # still the default.
            ("%s --user-data-dir=%s %s" % (exe, default, url), True),
            ("%s --user-data-dir=%s/ %s" % (exe, default, url), True),
            ("%s --user-data-dir=%s http://example.com" % (exe, default), True),
            ("%s --user-data-dir=%s file:///tmp/page.html" % (exe, default), True),
            ("%s --user-data-dir=%s about:blank" % (exe, default), True),
            ("%s --user-data-dir=%s %s" % (exe, reeve_profile, url), False),
            # A sibling folder whose name only starts like the default, with
            # a space: another folder, not the default plus a URL.
            ("%s --user-data-dir=%s Beta" % (exe, default), False),
            ("%s --user-data-dir=%s Beta/" % (exe, default), False),
            ("%s --user-data-dir=%s Beta/Profile" % (exe, default), False),
            ("%s --user-data-dir=%s Beta --no-first-run" % (exe, default), False),
            ("%s --user-data-dir=%s 2" % (exe, default), False),
            # Only schemes Chromium opens count as a URL: a sibling folder
            # whose suffix merely has a colon is another folder.
            ("%s --user-data-dir=%s C:\\x" % (exe, default), False),
            ("%s --user-data-dir=%s Dev:x" % (exe, default), False),
            ("%s --user-data-dir=%s Beta: old" % (exe, default), False),
            ("%s --user-data-dir=%s x:y/Profile" % (exe, default), False),
            ("%s --user-data-dir=%s edge://settings" % (exe, default), True),
            ("%s --user-data-dir=%s HTTP://X" % (exe, default), True),
            # Chromium takes the last --user-data-dir, and so does herald.
            ("%s --user-data-dir=%s --user-data-dir=%s" % (exe, reeve_profile, default), True),
            ("%s --user-data-dir=%s --user-data-dir=%s" % (exe, default, reeve_profile), False),
            ("%s --user-data-dir=%s --user-data-dir=%s" % (exe, debug, default), True),
            ("%s --user-data-dir=%s --user-data-dir=%s" % (exe, default, debug), False),
            # A relative folder is the browser's to resolve, not herald's:
            # not named, whatever herald's working directory.
            ("%s --user-data-dir=Library/Application Support/Microsoft Edge Dev" % exe, False),
            # The debug profile and a main-binary helper: never named.
            ("%s --user-data-dir=%s --remote-debugging-port=9222" % (exe, debug), False),
            ("%s --type=crashpad-handler --database=%s/Crashpad" % (exe, default), False),
            (self.HELPER_PROC.partition(" ")[2], False),
        ]
        # herald's working directory the home folder, where the relative
        # folder would resolve to the default. Patched, not chdir: macOS
        # reports a /var home as /private/var.
        with unittest.mock.patch("os.getcwd", return_value=os.path.expanduser("~")):
            for args, named in cases:
                with self.subTest(args=args):
                    self.ps = ["900 " + args]
                    self.assertEqual(herald.everyday_edge_dev(), ["900"] if named else [])
        # The bug as reported: only the headless household browser and the
        # debug profile are up, so the open line names no everyday one.
        self.ps = ["5239 " + cases[0][0], self.DEBUG_PROC % debug, self.HELPER_PROC]
        self.server.up = True
        result, out, _ = self.open_page()
        self.assertEqual(result[1], "debug")
        self.assertNotIn("everyday", result[0] + out)
        self.assertEqual(self.server.opened, [self.MARKED])
        self.assert_never_plain_edge_dev()

    def test_a_trailing_slash_profile_reaches_edge_debug_as_written(self):
        raw = os.path.join(self.dir, "edge profile") + "/"
        self.assertEqual(herald.debug_edge_profile(raw), raw.rstrip("/"))
        self.assertEqual(herald.debug_edge_profile("~/.edge-debug-profile/"),
                         os.path.expanduser("~/.edge-debug-profile"))
        saved = herald.EDGE_DEBUG_PROFILE
        os.environ["EDGE_DEBUG_PROFILE"] = raw
        herald.EDGE_DEBUG_PROFILE = herald.debug_edge_profile(raw)  # as read at import
        try:
            # The debug Edge started with the trailing slash, and without it:
            # both are the debug profile to herald, never an everyday one.
            for given in (raw, raw.rstrip("/")):
                self.ps = [self.DEBUG_PROC % given, self.HELPER_PROC]
                self.assertEqual(herald.everyday_edge_dev(), [])
            # A folder that only starts like it is another profile, and not
            # the everyday one: not named either.
            self.ps.append(self.DEBUG_PROC.replace("39780", "602") % (raw.rstrip("/") + "-old"))
            self.assertEqual(herald.everyday_edge_dev(), [])
            # Started by hand with the slash and up: edge-debug, given the
            # value as the user wrote it, matches its own ps line literally
            # and says it is running; the page is delivered.
            self.ps = [self.DEBUG_PROC % raw, self.HELPER_PROC]
            self.server.up = True
            self.edge_debug_result = (0, "debug Edge already running on 127.0.0.1:9222", "")
            result, out, _ = self.open_page()
            self.assertEqual(result, ("Microsoft Edge Dev (debug profile, port %s)"
                                      % herald.DEBUG_PORT, "debug"))
            self.assertNotIn("everyday", result[0] + out)
            self.assertEqual(self.envs[0]["EDGE_DEBUG_PROFILE"], raw)
            self.assertEqual(self.server.opened, [self.MARKED])
            self.assert_never_plain_edge_dev()
        finally:
            herald.EDGE_DEBUG_PROFILE = saved

    def write_notes(self):
        notes = os.path.join(self.dir, "plan.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write("# Plan\n\n## 2026-12-29 Start\n\nx\n")
        return notes, os.path.join(self.dir, "plan.html")

    def herald_open(self, notes, page):
        """herald.py notes --open --out page: its stdout, or SystemExit."""
        saved = herald.prune, sys.argv
        herald.prune = lambda: None
        sys.argv = ["herald.py", notes, "--out", page, "--open"]
        try:
            _, out, _ = quiet(herald.main)
        finally:
            herald.prune, sys.argv = saved
        return out

    def test_saved_tab_state_with_the_port_down_starts_edge_debug_and_reopens(self):
        notes, page = self.write_notes()
        marked = herald.file_url(page) + "#herald"
        state_path = os.path.join(self.dir, ".herald", "plan.state.json")
        self.herald_open(notes, page)
        self.assertEqual(self.server.opened, [marked])
        self.assertTrue(herald.read_state(state_path)["window_open"])
        # The port answers and lists the tab: edge-debug checks it is the
        # debug Edge (exit 0, nothing started), then that tab is brought
        # forward and no new tab opens.
        self.calls.clear()
        self.server.activated.clear()
        out = self.herald_open(notes, page)
        self.assertIn("tab already open for", out)
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        self.assertEqual(self.server.opened, [marked])
        self.assertEqual(self.server.activated, ["N1"])
        # The user quit the debug Edge: the saved state is not trusted.
        self.server.up = False
        self.calls.clear()
        out = self.herald_open(notes, page)
        self.assertIn("nothing answers on the debug port %s, so the debug Microsoft Edge Dev is "
                      "not running; starting it and opening the page again" % herald.DEBUG_PORT, out)
        self.assertNotIn("trusting", out)
        self.assertNotIn("was closed", out)
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        self.assertEqual(self.server.opened, [marked, marked])
        self.assertIn("herald: opened in Microsoft Edge Dev (debug profile, port %s, started with "
                      "edge-debug)" % herald.DEBUG_PORT, out)
        state = herald.read_state(state_path)
        self.assertEqual((state["window_open"], state["profile"]), (True, "debug"))
        self.assert_never_plain_edge_dev()

    def test_a_found_tab_in_another_browser_on_the_port_is_refused(self):
        # Another browser holds the port and already shows the page: edge-debug
        # refuses it, so nothing is brought forward and the state is not
        # written as open.
        notes, page = self.write_notes()
        marked = herald.file_url(page) + "#herald"
        state_path = os.path.join(self.dir, ".herald", "plan.state.json")
        self.server.up, self.server.opened = True, [marked]
        self.edge_debug_result = (1, "", "port 9222 is held by another browser, not the debug "
                                         "profile; set EDGE_DEBUG_PORT\n")
        with self.assertRaises(SystemExit) as stop:
            self.herald_open(notes, page)
        self.assertIn("/fake/bin/edge-debug failed (exit 1): port 9222 is held by another browser",
                      str(stop.exception))
        self.assertIn("Not opened anywhere else", str(stop.exception))
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        self.assertEqual((self.server.opened, self.server.activated), ([marked], []))
        self.assertFalse(herald.read_state(state_path).get("window_open"))
        self.assert_never_plain_edge_dev()

    def test_an_invalid_config_warns_once_on_the_stale_reopen(self):
        notes, page = self.write_notes()
        self.herald_open(notes, page)
        with open(herald.CONFIG_FILE, "w", encoding="utf-8") as fh:
            fh.write("{nope")
        self.server.up = False
        saved = herald.prune, sys.argv
        herald.prune = lambda: None
        sys.argv = ["herald.py", notes, "--out", page, "--open"]
        try:
            _, out, err = quiet(herald.main)
        finally:
            herald.prune, sys.argv = saved
        self.assertIn("starting it and opening the page again", out)
        self.assertEqual(err.count("not valid JSON"), 1, err)
        self.assertEqual(len(self.server.opened), 2)

    def test_a_dev_server_goes_to_the_debug_edge_with_its_group_marker(self):
        _, out, _ = quiet(herald.open_url, "http://localhost:5173/#/ledger", "Chamberlain")
        marked = "http://localhost:5173/?herald-group=Chamberlain#/ledger"
        self.assertEqual(self.server.opened, [marked])
        self.assertEqual(out.splitlines()[0], marked)
        self.assertTrue(out.splitlines()[1].startswith(
            "herald: opened in Microsoft Edge Dev (debug profile, port %s, started with edge-debug), "
            "tab group 'Chamberlain' requested" % herald.DEBUG_PORT), out)
        self.assertIn("edge://extensions", out)
        self.assert_never_plain_edge_dev()

    def test_a_page_opened_this_way_is_recorded_as_in_the_debug_browser(self):
        notes = os.path.join(self.dir, "plan.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write("# Plan\n\n## 2026-12-29 Start\n\nx\n")
        page = os.path.join(self.dir, "plan.html")
        saved = herald.prune, sys.argv
        herald.prune = lambda: None
        sys.argv = ["herald.py", notes, "--out", page, "--force-open"]
        try:
            _, out, _ = quiet(herald.main)
        finally:
            herald.prune, sys.argv = saved
        self.assertEqual(self.server.opened, [herald.file_url(page) + "#herald"])
        self.assertIn("herald: opened in Microsoft Edge Dev (debug profile", out)
        state = herald.read_state(os.path.join(self.dir, ".herald", "plan.state.json"))
        self.assertEqual(state["profile"], "debug")

    def test_the_override_and_other_browsers_are_unchanged(self):
        # HERALD_BROWSER, even naming Edge Dev, and plain Edge: `open location`.
        self.server.up = True
        for env, apps, app in (("Microsoft Edge Dev", self.apps, "Microsoft Edge Dev"),
                               (None, {"/Applications/Microsoft Edge.app"}, "Microsoft Edge")):
            self.calls.clear()
            if env:
                os.environ["HERALD_BROWSER"] = env
            else:
                os.environ.pop("HERALD_BROWSER", None)
            self.apps = apps
            herald.wait_for_tab = lambda path: True
            result, _, _ = self.open_page()
            self.assertEqual(result, (app, "debug"))
            self.assertEqual(self.calls, [herald.mac_open_command(app, self.MARKED)])
            self.assertEqual(self.server.opened, [])
        # Off macOS nothing of this runs.
        os.environ.pop("HERALD_BROWSER", None)
        self.apps = {"/Applications/Microsoft Edge Dev.app"}
        herald.MAC = False
        self.assertFalse(herald.uses_debug_edge(*herald.resolve_browser()))

    def test_edge_dev_picked_by_reeve_takes_the_debug_route(self):
        # Edge Dev named by the reeve pick, not installed where detection
        # looks (only plain Edge is): the pick wins, and it is Edge Dev, so
        # edge-debug runs and the page goes in through the port.
        # Resolved: the pick's symlinks are followed (temp folders sit behind one).
        bundle = os.path.join(os.path.realpath(self.dir), "Microsoft Edge Dev.app")
        exe = os.path.join(bundle, "Contents", "MacOS", "Microsoft Edge Dev")
        os.makedirs(os.path.dirname(exe))
        with open(exe, "w") as fh:
            fh.write("")
        self.apps = {bundle, "/Applications/Microsoft Edge.app"}
        saved = herald.REEVE_BROWSER_FILE
        herald.REEVE_BROWSER_FILE = os.path.join(self.dir, "browser-chrome")
        try:
            with open(herald.REEVE_BROWSER_FILE, "w") as fh:
                fh.write(exe + "\n")
            browser, why = herald.resolve_browser()
            self.assertEqual(browser, "Microsoft Edge Dev")
            self.assertTrue(herald.uses_debug_edge(browser, why))
            result, _, _ = self.open_page()
        finally:
            herald.REEVE_BROWSER_FILE = saved
        self.assertEqual(result, ("Microsoft Edge Dev (debug profile, port %s, started with "
                                  "edge-debug)" % herald.DEBUG_PORT, "debug"))
        self.assertEqual(len(self.ran(self.edge_debug)), 1)
        self.assertEqual(self.server.opened, [self.MARKED])
        self.assert_never_plain_edge_dev()

    def test_which_browser_says_the_debug_profile(self):
        _, out, _ = quiet(herald.which_browser)
        self.assertIn("browser: Microsoft Edge Dev", out)
        self.assertIn("profile: the debug profile only (%s); /fake/bin/edge-debug runs before every "
                      "open, starts it when the debug port does not answer and refuses a port "
                      "another browser holds" % herald.EDGE_DEBUG_PROFILE, out)
        self.edge_debug = None
        _, out, _ = quiet(herald.which_browser)
        self.assertIn("; edge-debug (not installed) runs before every open, starts it when the "
                      "debug port does not answer", out)
        self.assertNotIn("not installed when", out)


class WslBrowser(unittest.TestCase):
    """The WSL path: Windows Chrome, into the debug profile when the debug
    Chrome listens on its port."""

    PROFILE = "C:\\Users\\someone\\ChromeDebug"

    def setUp(self):
        self.saved = herald.MAC, herald.PROFILE_DIR
        herald.MAC, herald.PROFILE_DIR = False, self.PROFILE
        self.page = "/tmp/2026-10-05-abc-1077.html"

    def tearDown(self):
        herald.MAC, herald.PROFILE_DIR = self.saved

    def open_in_browser_with(self, chrome, profile_args, fallback=None):
        """open_in_browser with Chrome, the debug profile and the fallback
        openers all faked; returns its result and the commands it ran."""
        calls = []
        saved = (herald.find_chrome, herald.debug_profile_args, herald.shutil.which,
                 herald.subprocess.Popen, herald.subprocess.run, herald.resolve_browser)
        herald.find_chrome = lambda: chrome
        herald.debug_profile_args = lambda: list(profile_args)
        herald.shutil.which = lambda name: name if name == fallback else None
        herald.subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
        herald.subprocess.run = lambda cmd, **kw: calls.append(cmd)
        herald.resolve_browser = lambda: (None, "default")
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                return herald.open_in_browser(self.page), calls
        finally:
            (herald.find_chrome, herald.debug_profile_args, herald.shutil.which,
             herald.subprocess.Popen, herald.subprocess.run, herald.resolve_browser) = saved

    def test_open_in_browser_records_profile(self):
        chrome = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
        debug = ["--user-data-dir=" + self.PROFILE]
        result, calls = self.open_in_browser_with(chrome, debug)
        self.assertEqual(result, (chrome, "debug"))
        self.assertEqual(calls[0][:2], [chrome] + debug)
        result, calls = self.open_in_browser_with(chrome, [])
        self.assertEqual(result, (chrome, "default"))
        self.assertEqual(len(calls[0]), 2)
        for opener in ("wslview", "xdg-open"):
            result, calls = self.open_in_browser_with(None, debug, fallback=opener)
            self.assertEqual(result, (opener, "default"))
            self.assertEqual(calls, [[opener, self.page]])

    def test_only_chrome_exe_gets_the_debug_profile(self):
        debug = ["--user-data-dir=" + self.PROFILE]
        for path, expected in (
                ("/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "default"),
                ("/mnt/c/Program Files/BraveSoftware/brave.exe", "default"),
                ("/usr/bin/google-chrome", "default"),
                ("/mnt/c/Program Files/Google/Chrome/Application/CHROME.EXE", "debug")):
            calls = []
            saved = (herald.debug_profile_args, herald.subprocess.Popen)
            herald.debug_profile_args = lambda: list(debug)
            herald.subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    result = herald.launch(self.page, self.page, lambda: False,
                                           route=(path, "HERALD_BROWSER"))
            finally:
                herald.debug_profile_args, herald.subprocess.Popen = saved
            self.assertEqual(result, (path, expected))
            self.assertEqual(calls[0], [path] + (debug if expected == "debug" else []) + [self.page])

    def debug_profile_args_with(self, targets, netstat):
        """debug_profile_args with debug_targets faked to return targets and
        netstat faked to answer each call from the netstat list in turn: an
        exception raises, a string is its stdout. Returns the args, the netstat
        timeouts tried, and stderr."""
        timeouts = []
        answers = iter(netstat)

        def run(cmd, **kw):
            timeouts.append(kw.get("timeout"))
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return subprocess.CompletedProcess(cmd, 0, stdout=answer, stderr="")

        saved = herald.debug_targets, herald.shutil.which, herald.subprocess.run
        herald.debug_targets = lambda: targets
        herald.shutil.which = lambda name: "/mnt/c/Windows/System32/cmd.exe"
        herald.subprocess.run = run
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                return herald.debug_profile_args(), timeouts, err.getvalue()
        finally:
            herald.debug_targets, herald.shutil.which, herald.subprocess.run = saved

    def test_debug_profile_args(self):
        debug = ["--user-data-dir=" + self.PROFILE]
        listening = "  TCP    127.0.0.1:%s    0.0.0.0:0    LISTENING    4242\n" % herald.DEBUG_PORT
        slow = subprocess.TimeoutExpired("cmd.exe", 5)
        # The debug Chrome answers: no netstat at all.
        self.assertEqual(self.debug_profile_args_with([], []), (debug, [], ""))
        # Unreachable directly, but netstat sees the listener.
        self.assertEqual(self.debug_profile_args_with(None, [listening]), (debug, [5], ""))
        # netstat times out once, then answers on the longer retry.
        self.assertEqual(self.debug_profile_args_with(None, [slow, listening]),
                         (debug, [5, 10], ""))
        # Not listening: the everyday profile, said out loud.
        args, timeouts, err = self.debug_profile_args_with(None, [""])
        self.assertEqual((args, timeouts), ([], [5]))
        self.assertIn("not listening on port %s" % herald.DEBUG_PORT, err)
        self.assertIn("outside the debug profile", err)
        # Every probe fails: the everyday profile, and the warning says why.
        args, timeouts, err = self.debug_profile_args_with(None, [slow, OSError()])
        self.assertEqual((args, timeouts), ([], [5, 10]))
        self.assertIn("netstat probe failed twice", err)
        self.assertIn("outside the debug profile", err)

    def test_the_profile_folder_defaults_to_the_windows_user_profile(self):
        herald.PROFILE_DIR = ""
        saved = herald.windows_env
        herald.windows_env = lambda name: {"USERPROFILE": "C:\\Users\\someone"}.get(name, "")
        try:
            self.assertEqual(herald.debug_profile_dir(), self.PROFILE)
            herald.windows_env = lambda name: ""
            self.assertEqual(herald.debug_profile_dir(), "")
        finally:
            herald.windows_env = saved

    def test_debug_profile_args_off_windows_is_silent(self):
        # Neither cmd.exe nor curl.exe on PATH: native Linux or macOS, so no
        # profile arg, no netstat, no warning, whatever the probes would say.
        listening = "  TCP    127.0.0.1:%s    0.0.0.0:0    LISTENING    4242\n" % herald.DEBUG_PORT
        for targets, netstat in ((None, []), (None, [listening]), ([], [])):
            timeouts = []

            def run(cmd, **kw):
                timeouts.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout=listening, stderr="")

            saved = herald.debug_targets, herald.shutil.which, herald.subprocess.run
            herald.debug_targets = lambda: targets
            herald.shutil.which = lambda name: None
            herald.subprocess.run = run
            err = io.StringIO()
            try:
                with contextlib.redirect_stderr(err):
                    args = herald.debug_profile_args()
            finally:
                herald.debug_targets, herald.shutil.which, herald.subprocess.run = saved
            self.assertEqual((args, timeouts, err.getvalue()), ([], [], ""))

    def test_the_debug_port_is_9223_under_wsl_and_9222_elsewhere(self):
        script = ("import sys; sys.path.insert(0, %r); import herald; "
                  "print(herald.WSL, herald.DEBUG_PORT)" % SKILL)
        env = dict(os.environ)
        env.pop("HERALD_DEBUG_PORT", None)
        env.pop("WSL_DISTRO_NAME", None)
        here = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              env=env).stdout.split()
        if here[0] == "False":
            self.assertEqual(here[1], "9222")
        env["HERALD_DEBUG_PORT"] = "9333"
        self.assertEqual(subprocess.run([sys.executable, "-c", script], capture_output=True,
                                        text=True, env=env).stdout.split()[1], "9333")
        if sys.platform != "darwin":
            env.pop("HERALD_DEBUG_PORT")
            env["WSL_DISTRO_NAME"] = "Ubuntu"
            self.assertEqual(subprocess.run([sys.executable, "-c", script], capture_output=True,
                                            text=True, env=env).stdout.split(), ["True", "9223"])


# An old-style page: rendered from a payload,
# then hand-edited by later sessions (the dated h2 and its card).
OLD_PAYLOAD = {
    "title": "ABC-1033: The client wants a copy of the email",
    "subtitle": "Handed over 2026-09-28 to the support team.",
    "blocks": [
        {"type": "facts", "label": "Where it stands",
         "items": [["Ticket", "[ABC-1033](https://tracker.example.com/browse/ABC-1033)"],
                   ["Status", "Posted, comment `817950`"]]},
        {"type": "doc", "body": "## The client's reply\n\nThey asked **twice**.\n\n"
                                "## Earlier round (2026-09-26 reopen), for reference\n\n"
                                "- one\n- two\n\n## What's new since 2026-09-25\n\n"
                                "| A | B |\n|---|---|\n| `x` | y |"},
        {"type": "doc", "label": "Already sent (2026-09-27)", "body": "Comment `817950`."},
        {"label": "Reply to the office manager", "meta": "Email ABC-1033",
         "note": "Add the order number yourself.", "body": 'Hello,\n\n"quoted" and ```fenced```'},
        {"type": "steps", "label": "Plan", "items": [{"title": "Ask", "status": "done"}]},
    ],
}
HAND_EDIT = (
    '<h2 style="margin:28px 0 8px">Follow-up 2026-10-05</h2>\n'
    '<section class="card"><div class="card-head"><span class="label">'
    "Follow-up 2026-10-05: the client answered (b) and (c)</span>"
    '<span class="meta">re-check 15:05</span></div>'
    '<div class="doc"><p>Re-check at 15:05.</p></div></section>\n'
    '<section class="card">\n<div class="card-head"><span class="label">Follow-up to the client'
    '</span><span class="meta">Chat</span></div>\n'
    '<textarea spellcheck="true">Hello, thanks.</textarea>\n</section>\n')


class DevServerUrl(unittest.TestCase):
    """--open-url --group marks a dev server's URL with a herald-group query
    parameter, before the hash, since dev apps route on the hash."""

    def test_no_query_puts_the_marker_before_the_hash_route(self):
        self.assertEqual(herald.group_url("http://localhost:5173/#/ledger", "Chamberlain"),
                         "http://localhost:5173/?herald-group=Chamberlain#/ledger")
        self.assertEqual(herald.group_url("http://localhost:5173/", "Chamberlain"),
                         "http://localhost:5173/?herald-group=Chamberlain")

    def test_an_existing_query_is_kept_and_extended(self):
        self.assertEqual(herald.group_url("http://localhost:5173/app?a=1&b=x%20y#/ledger", "Chamberlain"),
                         "http://localhost:5173/app?a=1&b=x%20y&herald-group=Chamberlain#/ledger")
        # A marker already there is replaced, not doubled.
        self.assertEqual(herald.group_url("http://localhost:5173/?herald-group=Old&a=1#/x", "New"),
                         "http://localhost:5173/?a=1&herald-group=New#/x")

    def test_a_hash_route_with_its_own_query_is_left_alone(self):
        self.assertEqual(herald.group_url("http://localhost:5173/#/ledger?month=12", "Chamberlain"),
                         "http://localhost:5173/?herald-group=Chamberlain#/ledger?month=12")

    def test_no_path_gets_one_and_ipv6_hosts_survive(self):
        self.assertEqual(herald.group_url("http://localhost:5173", "Chamberlain"),
                         "http://localhost:5173/?herald-group=Chamberlain")
        self.assertEqual(herald.group_url("http://[::1]:5173/#/ledger", "Chamberlain"),
                         "http://[::1]:5173/?herald-group=Chamberlain#/ledger")

    def test_the_name_is_percent_encoded(self):
        url = herald.group_url("http://localhost:5173/#/", "My App & Co")
        self.assertEqual(url, "http://localhost:5173/?herald-group=My%20App%20%26%20Co#/")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertEqual(query["herald-group"], ["My App & Co"])

    def test_which_hosts_are_local_dev_servers(self):
        for host in ("localhost", "LOCALHOST", "127.0.0.1", "::1", "app.localhost", "chamberlain.test"):
            self.assertTrue(herald.is_dev_host(host), host)
        for host in ("example.com", "localhost.example.com", "127.0.0.2", ".test", "test", None, ""):
            self.assertFalse(herald.is_dev_host(host), host)


class DevServerOpen(unittest.TestCase):
    """open_url goes through the same browser choice as pages, and never falls
    back to the system default browser."""

    URL = "http://localhost:5173/#/ledger"
    MARKED = "http://localhost:5173/?herald-group=Chamberlain#/ledger"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-dev-")
        self.apps = set()
        self.current = True
        self.calls = []
        self.saved = (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, os.environ.get("HERALD_BROWSER"),
                      herald.subprocess.run, herald.subprocess.Popen, herald.extension_current,
                      herald.find_chrome, herald.debug_profile_args, herald.debug_targets)
        # Never the real debug port: no browser answers on it here.
        herald.debug_targets = lambda: None
        isdir = os.path.isdir
        herald.MAC = True
        herald.CONFIG_FILE = os.path.join(self.dir, "config.json")
        herald.os.path.isdir = lambda p: p in self.apps or (not p.endswith(".app") and isdir(p))
        os.environ.pop("HERALD_BROWSER", None)
        herald.extension_current = lambda: self.current
        self.fail_apps = ()

        def run(cmd, **kw):
            self.calls.append(cmd)
            if cmd[0] == "osascript" and cmd[-2] in self.fail_apps:
                raise subprocess.CalledProcessError(1, cmd)
            return subprocess.CompletedProcess(cmd, 0)

        herald.subprocess.run = run
        herald.subprocess.Popen = lambda cmd, **kw: self.calls.append(cmd)

    def tearDown(self):
        (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, browser,
         herald.subprocess.run, herald.subprocess.Popen, herald.extension_current,
         herald.find_chrome, herald.debug_profile_args, herald.debug_targets) = self.saved
        if browser is None:
            os.environ.pop("HERALD_BROWSER", None)
        else:
            os.environ["HERALD_BROWSER"] = browser
        shutil.rmtree(self.dir)

    def open(self, url=URL, group="Chamberlain"):
        """open_url's stdout and stderr, or the SystemExit it raised."""
        try:
            _, out, err = quiet(herald.open_url, url, group)
        except SystemExit as e:
            return e, None
        return out, err

    def test_it_opens_in_the_herald_browser_with_the_marker(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        out, _ = self.open()
        self.assertEqual(self.calls, [herald.mac_open_command("Microsoft Edge", self.MARKED)])
        self.assertEqual(out.splitlines(), [
            self.MARKED,
            "herald: opened in Microsoft Edge, tab group 'Chamberlain' requested (a current "
            "copy of the extension installed, loaded copy unconfirmed: if not reloaded since "
            "installing, press its reload icon on edge://extensions)"])

    def test_a_newer_installed_copy_is_not_named_as_this_version(self):
        # Another checkout installed 1.10.0; this one's source is older. The
        # line says a current copy is installed, never this source's number.
        herald.extension_current = self.saved[6]
        saved = herald.WSL, herald.HERALD_HOME
        herald.WSL, herald.HERALD_HOME = False, self.dir
        try:
            quiet(herald.install_extension)
            path = os.path.join(self.dir, "extension", "manifest.json")
            with open(path, encoding="utf-8") as fh:
                manifest = json.load(fh)
            manifest["version"] = "1.10.0"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh)
            self.apps = {"/Applications/Microsoft Edge.app"}
            out, _ = self.open()
            ours = "%d.%d.%d" % herald.extension_version(herald.EXTENSION_DIR)[:3]
            self.assertNotEqual(ours, "1.10.0")
            lines = out.splitlines()
            self.assertEqual(len(lines), 2, out)
            self.assertIn("requested (a current copy of the extension installed, ", lines[1])
            self.assertNotIn(ours, lines[1])
            self.assertNotIn("not confirmed", out)
        finally:
            herald.WSL, herald.HERALD_HOME = saved

    def test_a_current_copy_is_never_claimed_as_the_loaded_one(self):
        # --install-extension put this version on disk, but nothing here can
        # tell whether the browser reloaded it: one line, the group requested,
        # the reload step on the browser's own extensions page.
        self.apps = {"/Applications/Microsoft Edge.app"}
        for browser, page in (("Microsoft Edge Dev", "edge://extensions"),
                              ("Google Chrome", "chrome://extensions"),
                              ("Brave Browser", "brave://extensions")):
            os.environ["HERALD_BROWSER"] = browser
            out, _ = self.open()
            lines = out.splitlines()
            self.assertEqual(len(lines), 2, out)
            self.assertTrue(lines[1].startswith("herald: opened in %s, tab group 'Chamberlain' "
                                                "requested (" % browser), lines[1])
            self.assertIn("unconfirmed", lines[1])
            self.assertIn("reload icon on %s)" % page, lines[1])
            self.assertNotIn("tab group 'Chamberlain'\n", out)

    def test_the_same_browser_choice_as_pages(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        with open(herald.CONFIG_FILE, "w", encoding="utf-8") as fh:
            fh.write('{"browser": "Firefox"}')
        self.open()
        os.environ["HERALD_BROWSER"] = "Safari"
        self.open()
        self.assertEqual([c[-2] for c in self.calls], ["Firefox", "Safari"])

    def test_failure_text_names_the_source_that_failed(self):
        # A one-off HERALD_BROWSER failure says so, and does not send the
        # reader to pick a household browser.
        herald.MAC = False
        herald.WSL = False
        herald.find_chrome = lambda: None
        os.environ["HERALD_BROWSER"] = "/nonexistent/browser"
        herald.subprocess.Popen = lambda cmd, **kw: (_ for _ in ()).throw(OSError())
        failed, _ = self.open()
        text = str(failed)
        self.assertIn("the one-off override HERALD_BROWSER=/nonexistent/browser failed", text)
        self.assertIn("unset it or change it", text)
        self.assertNotIn("choose", text)
        # WSL, a Linux-side reeve pick skipped: the Windows browser tried and
        # how to change the pick.
        os.environ.pop("HERALD_BROWSER")
        herald.WSL = True
        herald.find_chrome = lambda: "/mnt/c/Chrome/chrome.exe"
        saved = herald.reeve_browser, herald.configured_browser
        herald.reeve_browser = lambda: "/usr/bin/google-chrome"
        herald.configured_browser = lambda: None
        try:
            failed, _ = self.open()
        finally:
            herald.reeve_browser, herald.configured_browser = saved
            herald.WSL = False
        text = str(failed)
        self.assertIn("is a Linux browser, skipped on WSL", text)
        self.assertIn("tried the Windows browser /mnt/c/Chrome/chrome.exe", text)
        self.assertIn('`reeve-browser choose "<path to a Windows .exe', text)
        self.assertNotIn("choose <name>", text)
        # The same with a config.json browser: the skipped pick is still
        # named, with the path form, and the generic wording is not used.
        herald.WSL = True
        herald.reeve_browser = lambda: "/usr/bin/google-chrome"
        herald.configured_browser = lambda: "/mnt/c/Edge/msedge.exe"
        try:
            failed, _ = self.open()
        finally:
            herald.reeve_browser, herald.configured_browser = saved
            herald.WSL = False
        text = str(failed)
        self.assertIn("is a Linux browser, skipped on WSL", text)
        self.assertIn("tried the Windows browser /mnt/c/Edge/msedge.exe", text)
        self.assertIn('`reeve-browser choose "<path to a Windows .exe', text)
        self.assertNotIn("without a reeve pick", text)

    def test_wsl_failure_text_when_no_windows_browser_was_found(self):
        # A Linux pick skipped, no Windows .exe (only Linux Chrome on PATH):
        # nothing is opened and the text does not claim a browser was tried.
        herald.MAC = False
        herald.WSL = True
        herald.find_chrome = lambda: "/usr/bin/google-chrome"
        saved = herald.reeve_browser, herald.configured_browser
        herald.reeve_browser = lambda: "/usr/bin/google-chrome"
        herald.configured_browser = lambda: None
        try:
            failed, _ = self.open()
        finally:
            herald.reeve_browser, herald.configured_browser = saved
            herald.WSL = False
        text = str(failed)
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("is a Linux browser, skipped on WSL): no Windows browser was found;", text)
        self.assertNotIn("tried the Windows browser", text)
        self.assertNotIn("none found", text)
        self.assertEqual(self.calls, [])

    def test_never_the_system_default(self):
        # The chosen app fails: no plain `open` after it.
        self.apps = {"/Applications/Microsoft Edge.app"}
        self.fail_apps = ("Microsoft Edge",)
        failed, _ = self.open()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("never the system default", str(failed))
        # No pick here: choose one, config.json for a machine without one,
        # the variable only for one run.
        self.assertIn("`reeve-browser choose <name>`", str(failed))
        self.assertIn('without a reeve pick, "browser" in %s' % herald.CONFIG_FILE, str(failed))
        self.assertIn("HERALD_BROWSER=<name> overrides it for one run", str(failed))
        self.assertEqual(self.calls, [herald.mac_open_command("Microsoft Edge", self.MARKED)])
        # No herald browser at all: nothing runs.
        self.calls.clear()
        self.apps = set()
        failed, _ = self.open()
        self.assertIsInstance(failed, SystemExit)
        self.assertEqual(self.calls, [])

    def test_a_failing_pick_points_at_the_pick_and_warns_once(self):
        saved = herald.REEVE_BROWSER_FILE
        herald.REEVE_BROWSER_FILE = os.path.join(self.dir, "browser-chrome")
        try:
            # A pick that opens but fails: the message points at the pick.
            bundle = os.path.join(os.path.realpath(self.dir), "Google Chrome.app")
            exe = os.path.join(bundle, "Contents", "MacOS", "Google Chrome")
            os.makedirs(os.path.dirname(exe))
            with open(exe, "w") as fh:
                fh.write("")
            self.apps = {bundle}
            self.fail_apps = ("Google Chrome",)
            with open(herald.REEVE_BROWSER_FILE, "w") as fh:
                fh.write(exe)
            failed, _ = self.open()
            self.assertIn("Change the household browser pick with `reeve-browser choose <name>`",
                          str(failed))
            self.assertIn("HERALD_BROWSER=<name> overrides it for one run", str(failed))
            self.assertNotIn(herald.CONFIG_FILE, str(failed))
            # A bad pick is warned about once, not again for the message.
            with open(herald.REEVE_BROWSER_FILE, "w") as fh:
                fh.write("/nowhere/chrome")
            self.apps = {"/Applications/Microsoft Edge.app"}
            self.fail_apps = ("Microsoft Edge",)
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    herald.open_url(self.URL, "Chamberlain")
            self.assertEqual(err.getvalue().count("ignoring %s" % herald.REEVE_BROWSER_FILE), 1,
                             err.getvalue())
        finally:
            herald.REEVE_BROWSER_FILE = saved

    def test_wsl_opens_in_chrome_and_never_the_default_handler(self):
        herald.MAC = False
        chrome = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
        herald.find_chrome = lambda: chrome
        herald.debug_profile_args = lambda: ["--user-data-dir=C:\\ChromeDebug"]
        self.open()
        self.assertEqual(self.calls, [[chrome, "--user-data-dir=C:\\ChromeDebug", self.MARKED]])
        self.calls.clear()
        herald.find_chrome = lambda: None
        saved = herald.shutil.which
        herald.shutil.which = lambda name: name  # xdg-open and friends "exist"
        try:
            failed, _ = self.open()
        finally:
            herald.shutil.which = saved
        self.assertIsInstance(failed, SystemExit)
        self.assertEqual(self.calls, [])

    def test_without_the_extension_one_line_says_how_to_install_it(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        self.current = False
        out, _ = self.open()
        hint = [line for line in out.splitlines() if "extension" in line]
        self.assertEqual(len(hint), 1, out)
        self.assertIn("--install-extension", hint[0])
        self.assertIn("Load unpacked", hint[0])
        # A copy installed but never reloaded looks the same from here, so the
        # line says how to reload it too.
        self.assertIn("edge://extensions", hint[0])
        self.assertIn("reload icon", hint[0])
        self.assertIn("%d.%d.%d or newer" % herald.extension_version(herald.EXTENSION_DIR)[:3], hint[0])
        # The group is not claimed when it cannot be confirmed.
        self.assertNotIn("tab group 'Chamberlain'", out)
        self.assertIn("herald: opened in Microsoft Edge; grouping into 'Chamberlain' not confirmed",
                      out.splitlines())
        # The tab still opens, marked, in the herald browser.
        self.assertEqual(self.calls, [herald.mac_open_command("Microsoft Edge", self.MARKED)])
        # Another herald browser: its own extensions page, never Edge's.
        for browser, page in (("Google Chrome", "chrome://extensions"),
                              ("Brave Browser", "brave://extensions")):
            os.environ["HERALD_BROWSER"] = browser
            out, _ = self.open()
            hint = [line for line in out.splitlines() if "extension" in line]
            self.assertEqual(len(hint), 1, out)
            self.assertIn("then in %s Load unpacked" % page, hint[0])
            self.assertNotIn("edge://", out)
        os.environ.pop("HERALD_BROWSER")
        # No group asked for: no marker and no hint.
        self.calls.clear()
        out, _ = self.open(group=None)
        self.assertEqual(self.calls, [herald.mac_open_command("Microsoft Edge", self.URL)])
        self.assertNotIn("extension", out)
        self.assertEqual(out.splitlines(), [self.URL, "herald: opened in Microsoft Edge"])

    def test_a_web_url_opens_ungrouped_and_unmarked(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        out, err = self.open("https://example.com/#/ledger")
        self.assertEqual(self.calls, [herald.mac_open_command("Microsoft Edge", "https://example.com/#/ledger")])
        self.assertIn("not a local dev server", err)
        self.assertNotIn("tab group", out)

    def test_bad_input_is_refused_before_anything_opens(self):
        self.apps = {"/Applications/Microsoft Edge.app"}
        for url, group, said in (("file:///tmp/x.html", "X", "http(s) URL"),
                                 ("localhost:5173", "X", "http(s) URL"),
                                 (self.URL, "  ", "needs a name"),
                                 (self.URL, "Herald Artifacts", "herald pages")):
            failed, _ = self.open(url, group)
            self.assertIsInstance(failed, SystemExit, url)
            self.assertIn(said, str(failed))
        self.assertEqual(self.calls, [])

    def test_extension_current_compares_the_installed_copy(self):
        herald.extension_current = self.saved[6]
        saved = herald.WSL, herald.HERALD_HOME
        herald.WSL, herald.HERALD_HOME = False, self.dir
        try:
            self.assertFalse(herald.extension_current(), "no copy installed")
            quiet(herald.install_extension)
            self.assertTrue(herald.extension_current(), "a fresh copy")
            path = os.path.join(self.dir, "extension", "manifest.json")
            with open(path, encoding="utf-8") as fh:
                manifest = json.load(fh)
            manifest["version"] = "1.2.0"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh)
            self.assertFalse(herald.extension_current(), "an older copy")
            # Numbers, not strings, against this version (1.4.4): 1.10 is newer
            # than 1.4, and a newer copy another checkout installed counts.
            self.assertEqual(herald.extension_version(herald.EXTENSION_DIR), (1, 4, 4, 0))
            for version, current in (("1.10.0", True), ("2.0", True), ("1.4.4", True),
                                     ("1.4.4.0", True), ("1.4.4.1", True), ("1.4", False),
                                     ("1.4.3", False), ("1.4.2", False), ("1.4.2.9", False), ("1.3.9", False),
                                     ("1.x", False),
                                     ("", False), ("1.2.3.4.5", False)):
                manifest["version"] = version
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(manifest, fh)
                self.assertEqual(herald.extension_current(), current, version)
        finally:
            herald.WSL, herald.HERALD_HOME = saved


class DevServerTabReuse(unittest.TestCase):
    """One tab per dev server: a tab already open on the URL's origin in the
    debug browser is brought forward and sent to the URL, never a second one.
    No browser: the debug port's tab list, activate, the navigation and
    launch are all stubs."""

    MARKED = "http://localhost:5173/?herald-group=Chamberlain#/accounts"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-reuse-")
        self.targets = []
        self.activated, self.navigated, self.launched, self.edge_debug = [], [], [], []
        self.nav_error = None
        self.saved = (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir,
                      os.environ.get("HERALD_BROWSER"), herald.debug_targets, herald.activate,
                      herald.cdp_call, herald.launch, herald.start_debug_edge,
                      herald.extension_current)
        herald.MAC = True
        herald.CONFIG_FILE = os.path.join(self.dir, "config.json")
        isdir = os.path.isdir
        # Edge Dev installed: the debug Edge Dev is the herald browser.
        herald.os.path.isdir = lambda p: (p == "/Applications/Microsoft Edge Dev.app"
                                          or (not p.endswith(".app") and isdir(p)))
        os.environ.pop("HERALD_BROWSER", None)
        herald.debug_targets = lambda: self.targets
        herald.activate = lambda tab: self.activated.append(tab.get("id"))

        def navigate(tab, method, params, timeout=3):
            if self.nav_error:
                raise self.nav_error
            self.navigated.append((tab.get("id"), method, params))
            return {"frameId": "F"}

        herald.cdp_call = navigate

        def launch(url, target, seen, default=True, route=None):
            self.launched.append(url)
            return "Microsoft Edge Dev (debug profile, port 9222)", "debug"

        herald.launch = launch
        herald.start_debug_edge = lambda: self.edge_debug.append(True)
        herald.extension_current = lambda: True

    def tearDown(self):
        (herald.MAC, herald.CONFIG_FILE, herald.os.path.isdir, browser, herald.debug_targets,
         herald.activate, herald.cdp_call, herald.launch, herald.start_debug_edge,
         herald.extension_current) = self.saved
        if browser is None:
            os.environ.pop("HERALD_BROWSER", None)
        else:
            os.environ["HERALD_BROWSER"] = browser
        shutil.rmtree(self.dir)

    def open(self, url="http://localhost:5173/#/accounts", group="Chamberlain"):
        try:
            _, out, err = quiet(herald.open_url, url, group)
        except SystemExit as e:
            return e, None
        return out, err

    def tab(self, tid, url, kind="page"):
        self.targets.append({"id": tid, "type": kind, "url": url})

    def test_same_origin_other_path_is_reused_and_sent_to_the_url(self):
        before = "http://localhost:5173/dashboard?herald-group=Chamberlain#/ledger"
        self.tab("T1", before)
        out, _ = self.open()
        self.assertEqual(self.launched, [], "no new tab")
        self.assertEqual(self.navigated, [("T1", "Page.navigate", {"url": self.MARKED})])
        self.assertEqual(self.activated, ["T1"])
        self.assertEqual(self.edge_debug, [True], "edge-debug vouches for the port first")
        lines = out.splitlines()
        self.assertEqual(lines[0], self.MARKED)
        self.assertEqual(len(lines), 3, out)  # then the extension line: see below
        self.assertIn("reused the tab already open on this dev server", lines[1])
        self.assertIn("was %s" % before, lines[1])
        self.assertIn("No second tab opened.", lines[1])

    def test_same_origin_same_url_is_brought_forward_without_navigation(self):
        self.tab("T1", self.MARKED)
        out, _ = self.open()
        self.assertEqual((self.launched, self.navigated, self.activated), ([], [], ["T1"]))
        self.assertIn("reused the tab already open on %s" % self.MARKED, out)
        # The browser's own spelling of the same page: a / for an empty path,
        # a host in capitals and an explicit default port are the same URL.
        self.targets[:] = []
        self.activated.clear()
        self.tab("T2", "http://localhost:5173/")
        out, _ = self.open("http://LOCALHOST:5173", None)
        self.assertEqual((self.launched, self.navigated, self.activated), ([], [], ["T2"]))
        self.targets[:] = []
        self.activated.clear()
        self.tab("T3", "https://app.test/")
        self.open("https://app.test:443/", None)
        self.assertEqual((self.launched, self.navigated, self.activated), ([], [], ["T3"]))

    def test_a_tab_on_the_very_url_wins_over_another_on_its_origin(self):
        self.tab("T1", "http://localhost:5173/?herald-group=Chamberlain#/ledger")
        self.tab("T2", self.MARKED)
        self.open()
        self.assertEqual((self.navigated, self.activated), ([], ["T2"]))

    def test_a_non_dev_host_is_never_reused(self):
        # The user's tab on a code host, a review half written in it: another
        # page of that host opens a new tab (ungrouped, as before) and the
        # user's tab is neither sent anywhere nor brought forward.
        self.tab("T1", "https://github.com/org/repo/pull/5")
        herald.debug_targets = lambda: self.fail("a non-dev host never asks the port")
        for group in (None, "Chamberlain"):
            out, err = self.open("https://github.com/org/repo/issues/9", group)
            self.assertNotIn("reused", out)
        self.assertEqual(self.launched, ["https://github.com/org/repo/issues/9"] * 2)
        self.assertEqual((self.navigated, self.activated, self.edge_debug), ([], [], []))
        self.assertIn("opening it ungrouped", err)

    def test_the_grouped_tab_wins_over_a_bare_one_on_its_origin(self):
        # The user's bare tab listed first (the port lists the newest first),
        # the grouped one after it: the grouped one is sent, not the bare one.
        self.tab("T1", "http://localhost:5173/#/settings")
        self.tab("T2", "http://localhost:5173/?herald-group=Chamberlain#/ledger")
        self.open()
        self.assertEqual(self.navigated, [("T2", "Page.navigate", {"url": self.MARKED})])
        self.assertEqual(self.activated, ["T2"])
        # A tab of another group is no better than a bare one: the first listed.
        self.navigated.clear()
        self.activated.clear()
        self.targets[:] = []
        self.tab("T3", "http://localhost:5173/#/settings")
        self.tab("T4", "http://localhost:5173/?herald-group=Other#/ledger")
        self.open()
        self.assertEqual(self.activated, ["T3"])
        # The very URL still comes before the group's tab.
        self.navigated.clear()
        self.activated.clear()
        self.targets[:] = []
        self.tab("T5", "http://localhost:5173/?herald-group=Chamberlain#/ledger")
        self.tab("T6", self.MARKED)
        self.open()
        self.assertEqual((self.navigated, self.activated), ([], ["T6"]))

    def test_a_reused_tab_with_a_group_says_whether_the_extension_will_group_it(self):
        self.tab("T1", "http://localhost:5173/#/ledger")
        out, _ = self.open()
        lines = out.splitlines()
        self.assertEqual(len(lines), 3, out)
        self.assertIn("reused the tab already open on this dev server", lines[1])
        self.assertIn("reused the tab, tab group 'Chamberlain' requested", lines[2])
        self.assertIn("edge://extensions", lines[2])
        # No current copy installed: the install-or-reload lines, as for a new tab.
        herald.extension_current = lambda: False
        out, _ = self.open()
        lines = out.splitlines()
        self.assertEqual(len(lines), 4, out)
        self.assertIn("reused the tab; grouping into 'Chamberlain' not confirmed", lines[2])
        self.assertIn("--install-extension", lines[3])
        # No group: only the reuse line.
        out, _ = self.open("http://localhost:5173/#/ledger", None)
        self.assertEqual(len(out.splitlines()), 2, out)
        self.assertEqual(self.launched, [])

    def test_another_origin_opens_a_new_tab(self):
        for other in ("http://localhost:5174/#/accounts",        # another port
                      "http://127.0.0.1:5173/#/accounts",        # another host, same machine
                      "https://localhost:5173/#/accounts",       # another scheme
                      "http://localhost/#/accounts"):            # the default port, 80
            self.tab("T", other)
        # Not a page: a worker on the same origin is not a tab.
        self.tab("W", "http://localhost:5173/sw.js", kind="service_worker")
        out, _ = self.open()
        self.assertEqual(self.launched, [self.MARKED])
        self.assertEqual((self.navigated, self.activated, self.edge_debug), ([], [], []))
        self.assertNotIn("reused", out)

    def test_default_port_matches_an_explicit_one(self):
        self.tab("T1", "http://localhost/#/ledger")
        self.open("http://localhost:80/#/accounts", None)
        self.assertEqual(self.launched, [])
        self.assertEqual(self.navigated, [("T1", "Page.navigate",
                                           {"url": "http://localhost:80/#/accounts"})])

    def test_no_debug_port_opens_a_new_tab(self):
        self.targets = None
        out, _ = self.open()
        self.assertEqual(self.launched, [self.MARKED])
        self.assertEqual((self.navigated, self.activated, self.edge_debug), ([], [], []))
        self.assertIn("tab group 'Chamberlain' requested", out)

    def test_the_marker_is_kept_on_the_url_the_tab_is_sent_to(self):
        # A tab the user opened bare, with the app's own query: the tab is sent
        # to the URL with the marker before the hash and the query kept.
        self.tab("T1", "http://localhost:5173/")
        self.open("http://localhost:5173/?debug=1#/accounts")
        self.assertEqual(self.navigated, [("T1", "Page.navigate", {
            "url": "http://localhost:5173/?debug=1&herald-group=Chamberlain#/accounts"})])
        # Matched whatever the tab's own marker says: another group's name.
        self.navigated.clear()
        self.targets[:] = []
        self.tab("T2", "http://localhost:5173/?herald-group=Other#/accounts")
        self.open()
        self.assertEqual(self.navigated, [("T2", "Page.navigate", {"url": self.MARKED})])
        self.assertEqual(self.launched, [])

    def test_other_routes_never_ask_the_port(self):
        # HERALD_BROWSER (even Edge Dev) and plain Edge: as before, a new tab,
        # the port's tabs not looked at.
        self.tab("T1", self.MARKED)
        herald.debug_targets = lambda: self.fail("only the debug browser's port is asked")
        for env in ("Microsoft Edge Dev", "Microsoft Edge"):
            os.environ["HERALD_BROWSER"] = env
            self.open()
        self.assertEqual(self.launched, [self.MARKED, self.MARKED])
        # Elsewhere, a browser that is not chrome.exe gets no debug profile.
        os.environ.pop("HERALD_BROWSER")
        herald.MAC = False
        saved = herald.find_chrome, herald.WSL
        herald.find_chrome, herald.WSL = (lambda: "/usr/bin/google-chrome"), False
        try:
            self.open()
        finally:
            herald.find_chrome, herald.WSL = saved
        self.assertEqual(len(self.launched), 3)
        self.assertEqual((self.navigated, self.activated), ([], []))

    def test_wsl_chrome_with_the_debug_profile_is_asked_too(self):
        herald.MAC = False
        saved = herald.find_chrome, herald.WSL
        herald.find_chrome, herald.WSL = (lambda: "/mnt/c/Chrome/chrome.exe"), False
        self.tab("T1", "http://localhost:5173/#/ledger")
        try:
            self.open()
        finally:
            herald.find_chrome, herald.WSL = saved
        self.assertEqual(self.launched, [])
        self.assertEqual(self.activated, ["T1"])
        self.assertEqual(self.edge_debug, [], "edge-debug is the macOS Edge Dev route only")

    def test_a_navigation_that_fails_opens_a_new_tab(self):
        self.tab("T1", "http://localhost:5173/#/ledger")
        self.nav_error = OSError("the debug port refused the websocket")
        out, err = self.open()
        self.assertEqual(self.launched, [self.MARKED])
        self.assertEqual(self.activated, [])
        self.assertIn("could not send it to %s" % self.MARKED, err)
        self.assertIn("opening a new tab", err)

    def test_a_port_edge_debug_refuses_brings_nothing_forward(self):
        self.tab("T1", "http://localhost:5173/#/ledger")

        def refuse():
            raise herald.DebugEdgeError("another browser holds port 9222")

        herald.start_debug_edge = refuse
        failed, _ = self.open()
        self.assertIsInstance(failed, SystemExit)
        self.assertIn("another browser holds port 9222", str(failed))
        self.assertEqual((self.launched, self.navigated, self.activated), ([], [], []))


class StubDevtoolsSocket:
    """One DevTools page websocket on a local port: answers the handshake,
    reads one masked text frame, sends an event first and then the reply."""

    def __init__(self, reply):
        self.reply, self.got, self.path = reply, [], None
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    @staticmethod
    def frame(data):
        data = data.encode("utf-8")
        head = bytes([0x81, len(data)]) if len(data) < 126 else (
            bytes([0x81, 126]) + struct.pack("!H", len(data)))
        return head + data

    def serve(self):
        conn, _ = self.sock.accept()
        with conn:
            head = b""
            while b"\r\n\r\n" not in head:
                head += conn.recv(4096)
            lines = head.decode("latin-1").split("\r\n")
            self.path = lines[0].split(" ")[1]
            key = next(l.split(":", 1)[1].strip() for l in lines
                       if l.lower().startswith("sec-websocket-key:"))
            accept = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n"
                          % accept).encode())
            first, second = conn.recv(1)[0], conn.recv(1)[0]
            size = second & 0x7F
            if size == 126:
                size = struct.unpack("!H", conn.recv(2))[0]
            mask = conn.recv(4)
            data = b""
            while len(data) < size:
                data += conn.recv(size - len(data))
            self.got.append((first, second & 0x80,
                             json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))))
            conn.sendall(self.frame('{"method": "Page.frameStartedLoading", "params": {}}'))
            conn.sendall(self.frame(json.dumps(self.reply)))

    def close(self):
        self.sock.close()


class CdpCall(unittest.TestCase):
    """cdp_call speaks just enough websocket to send one command to a tab."""

    def setUp(self):
        self.saved = herald.DEBUG_PORT

    def tearDown(self):
        herald.DEBUG_PORT = self.saved

    def test_it_sends_a_masked_command_and_returns_its_reply(self):
        stub = StubDevtoolsSocket({"id": 1, "result": {"frameId": "F1"}})
        herald.DEBUG_PORT = str(stub.port)
        try:
            url = "http://localhost:5173/?herald-group=Chamberlain#/accounts"
            result = herald.cdp_call({"id": "AB CD"}, "Page.navigate", {"url": url})
        finally:
            stub.close()
        self.assertEqual(result, {"frameId": "F1"})
        self.assertEqual(stub.path, "/devtools/page/AB%20CD")
        first, masked, sent = stub.got[0]
        self.assertEqual((first, masked), (0x81, 0x80), "one final text frame, masked")
        self.assertEqual(sent, {"id": 1, "method": "Page.navigate", "params": {"url": url}})

    def test_an_error_reply_or_a_closed_port_raises(self):
        stub = StubDevtoolsSocket({"id": 1, "error": {"code": -32000, "message": "nope"}})
        herald.DEBUG_PORT = str(stub.port)
        try:
            with self.assertRaises(OSError):
                herald.cdp_call({"id": "T"}, "Page.navigate", {"url": "http://localhost/"})
        finally:
            stub.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            herald.DEBUG_PORT = str(s.getsockname()[1])
        with self.assertRaises(OSError):
            herald.cdp_call({"id": "T"}, "Page.navigate", {"url": "http://localhost/"})


class DevServerCli(unittest.TestCase):
    """The flags themselves; only refusals, so no browser is ever started."""

    setUp, tearDown, run_herald = Cli.setUp, Cli.tearDown, Cli.run_herald

    def test_the_flags_refuse_what_they_cannot_open(self):
        for args, said in ((["--group", "Chamberlain"], "--group goes with --open-url"),
                           (["--open-url"], "--open-url needs a value"),
                           (["--open-url", "http://localhost:5173/", "--group"], "--group needs a value"),
                           (["--open-url", "http://localhost:5173/", "--open"], "takes only --group"),
                           (["--open-url", "ftp://localhost/", "--group", "X"], "http(s) URL")):
            res = self.run_herald(*args)
            self.assertNotEqual(res.returncode, 0, args)
            self.assertIn(said, res.stderr, args)


class Extract(unittest.TestCase):
    def setUp(self):
        page, _ = herald.build(OLD_PAYLOAD)
        self.page = page.replace("<footer", HAND_EDIT + "<footer", 1)
        self.md = extract.page_to_markdown(self.page)

    def test_title_facts_and_subtitle_lead(self):
        self.assertTrue(self.md.startswith(
            "# ABC-1033: The client wants a copy of the email\n\n"
            "**Ticket:** [ABC-1033](https://tracker.example.com/browse/ABC-1033)\n"
            "**Status:** Posted, comment `817950`\n\n"
            "Handed over 2026-09-28 to the support team.\n"))

    def test_headings_naming_a_day_become_dated_sections(self):
        heads = re.findall(r"^#{2,3} .*$", self.md, re.M)
        self.assertEqual(heads, [
            "## The client's reply",
            "## 2026-09-26 Earlier round (reopen), for reference",
            "## What's new since 2026-09-25",
            "## 2026-09-27 Already sent",
            "## Plan",
            "## 2026-10-05 Follow-up",
            "### Follow-up: the client answered (b) and (c)",
        ])

    def test_drafts_become_fences_with_their_labels(self):
        self.assertIn('````draft label="Reply to the office manager" meta="Email ABC-1033" '
                      'note="Add the order number yourself."\nHello,\n\n"quoted" and '
                      "```fenced```\n````", self.md)
        self.assertIn('```draft label="Follow-up to the client" meta="Chat"\nHello, thanks.\n```',
                      self.md)

    def test_markdown_survives(self):
        self.assertIn("They asked **twice**.", self.md)
        self.assertIn("- one\n- two", self.md)
        self.assertIn("| A | B |\n|---|---|\n| `x` | y |", self.md)
        self.assertIn("- Ask (done)", self.md)

    def test_round_trip_renders_the_same_drafts_and_dates(self):
        (page, _), _, _ = quiet(herald.build_notes, self.md)
        self.assertEqual(re.findall(r"data-date=\"([^\"]+)\"", page),
                         ["2026-09-26", "2026-09-27", "2026-10-05"])
        old = [html.unescape(t) for t in re.findall(r"<textarea[^>]*>(.*?)</textarea>",
                                                    self.page, re.S)]
        new = [html.unescape(t) for t in re.findall(r"<textarea[^>]*>(.*?)</textarea>", page, re.S)]
        self.assertEqual(new, old)

    def test_a_step_details_code_fence_starts_its_own_line(self):
        payload = {"title": "ABC-1 steps", "blocks": [
            {"type": "steps", "label": "Plan", "items": [
                {"title": "Replay it", "status": "done", "detail": "Run:\n\n```\nrun_report.sh -c x\n```\n\nNot used."},
                {"title": "Then", "detail": "plain"}]},
            {"label": "Reply", "body": "Hi"}]}
        page, _ = herald.build(payload)
        md = extract.page_to_markdown(page)
        self.assertIn("- Replay it (done): Run:\n\n```\nrun_report.sh -c x\n```\n\nNot used.\n\n"
                      "- Then: plain", md)
        (back, _), _, err = quiet(herald.build_notes, md)
        self.assertEqual(err, "")
        self.assertEqual(back.count("<textarea"), 1)

    def test_a_cards_meta_survives(self):
        self.assertIn("## 2026-10-05 Follow-up\n\n### Follow-up: the client answered (b) and (c)"
                      "\n\n*re-check 15:05*\n\nRe-check at 15:05.", self.md)

    def test_a_page_rendered_from_notes_is_refused(self):
        (page, _), _, _ = quiet(herald.build_notes, NOTES)
        with self.assertRaises(SystemExit) as caught:
            extract.page_to_markdown(page)
        self.assertIn("--from", str(caught.exception))

    def test_a_notes_page_without_sections_keeps_its_title_exact(self):
        # Nothing to refuse it on, and the header's Copy buttons stay out of the text.
        for md, title in (("# ABC-9 Only facts\n\n- Status: open\n", "ABC-9 Only facts"),
                          ("# ABC-9 Body\n\nsome text\n", "ABC-9 Body")):
            (page, _), _, _ = quiet(herald.build_notes, md)
            self.assertIn('aria-label="Copy title"', page)
            self.assertEqual(extract.page_to_markdown(page).split("\n")[0], "# " + title)

    def test_not_a_herald_page_is_refused(self):
        with self.assertRaises(SystemExit):
            extract.page_to_markdown("<html><body><p>hi</p></body></html>")


GENERIC = """---
title: From the frontmatter
tags: shed
---

# Garden shed rebuild

**Status:** WAITING: on the timber delivery
**Budget:** 1,200

Plain notes, no ticket anywhere.

## Plan

Undated, so it stays off the timeline.

```stats
14 of 20 | boards cut | 70 percent
3 days | on site
```

## 2026-10-20 Ordered the timber

Ordered from the yard.

## 2026-10-22 09:30 Footing poured

![The footing](shots/footing.png)

## 2026-10-24 Framed the walls

```draft label="To the supplier" meta="Email"
Hello, the walls are up.
```
"""


def png(path, width, height, rgb=(200, 120, 40)):
    """A small solid PNG, written with the standard library."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    row = b"\x00" + bytes(rgb) * width
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


class GenericMarkdown(unittest.TestCase):
    """Any Markdown file gets the timeline: dated ## sections, no ticket key,
    no warning."""

    def setUp(self):
        (self.page, _), _, self.err = quiet(herald.build_notes, GENERIC, name="shed")

    def test_dated_sections_and_the_timeline(self):
        self.assertEqual(self.err, "")
        self.assertEqual(sections(self.page), [
            ' id="plan"',
            ' id="2026-10-20-ordered-the-timber" data-date="2026-10-20" data-event="Ordered the timber"',
            ' id="2026-10-22-09-30-footing-poured" data-date="2026-10-22"'
            ' data-event="09:30 Footing poured" data-time="09:30"',
            ' id="2026-10-24-framed-the-walls" data-date="2026-10-24" data-event="Framed the walls"',
        ])
        self.assertIn("id = 'herald-timeline'", self.page)
        self.assertNotIn("tracker", self.page)

    def test_title_facts_banner_and_draft(self):
        self.assertIn("<title>Garden shed rebuild</title>", self.page)
        self.assertIn('<div class="state st-waiting"', self.page)
        self.assertIn("<dt>Budget</dt><dd>1,200</dd>", self.page)
        self.assertIn("<p>Plain notes, no ticket anywhere.</p>", self.page)
        self.assertEqual(self.page.count("<textarea"), 1)

    def test_frontmatter_is_dropped_and_its_title_stands_in(self):
        self.assertNotIn("tags: shed", self.page)
        title, _, _ = herald.parse_notes(GENERIC.replace("# Garden shed rebuild\n", ""))
        self.assertEqual(title, "From the frontmatter")
        (page, _), _, _ = quiet(herald.build_notes, "## 2026-10-01 x\n", name="plain-file")
        self.assertIn("<title>plain-file</title>", page)

    def test_md_channel_is_stable_and_per_path(self):
        a = herald.md_channel("/tmp/one/notes.md")
        self.assertEqual(a, herald.md_channel("/tmp/one/../one/notes.md"))
        self.assertRegex(a, r"^md-notes-[0-9a-f]{8}$")
        self.assertNotEqual(a, herald.md_channel("/tmp/two/notes.md"))


class StatsCompareMedia(unittest.TestCase):
    """Stat tiles, before and after, images and video: as JSON blocks and as
    Markdown, with local files copied beside the page."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-media-")
        self.src = os.path.join(self.dir, "notes")
        png(os.path.join(self.src, "shots", "before.png"), 4, 3)
        png(os.path.join(self.src, "shots", "after.png"), 6, 5, (40, 120, 200))
        with open(os.path.join(self.src, "clip.mp4"), "wb") as fh:
            fh.write(b"\x00\x00\x00\x18ftypmp42")
        with open(os.path.join(self.src, "secret.txt"), "w") as fh:
            fh.write("not media")
        self.folder = os.path.join(self.dir, "page.assets")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def assets(self):
        return herald.Assets(self.src, self.folder, "page.assets/")

    def test_stats_tiles_from_a_fence_and_a_block(self):
        fence = markdown.render("```stats\n14 of 20 | boards cut | 70 percent\n3 days | on site\n\n```")
        self.assertEqual(fence, '<div class="stats">'
                         '<div class="stat"><div class="stat-value">14 of 20</div>'
                         '<div class="stat-label">boards cut</div><div class="stat-note">70 percent</div></div>'
                         '<div class="stat"><div class="stat-value">3 days</div>'
                         '<div class="stat-label">on site</div></div></div>')
        page, _ = herald.build({"blocks": [{"type": "stats", "items": [
            {"value": "14 of 20", "label": "boards cut", "note": "70 percent"}, ["3 days", "on site"]]}]})
        self.assertIn(fence, page)
        self.assertIn(".stat-value {", page)
        # A label puts the tiles in a card.
        page, _ = herald.build({"blocks": [{"type": "stats", "label": "Progress", "items": [["1", "x"]]}]})
        self.assertIn('<span class="label">Progress</span>', page)
        self.assertIn('<div class="card-pad"><div class="stats">', page)

    def test_compare_copies_both_images_with_their_size(self):
        assets = self.assets()
        with markdown.media(assets):
            out = markdown.render("```compare\nshots/before.png | Before: old\nshots/after.png\n```")
        self.assertEqual(sorted(n.split("-", 1)[1] for n in os.listdir(self.folder)),
                         ["after.png", "before.png"])
        imgs = re.findall(r'<img class="media" src="page\.assets/([0-9a-f]{8}-\w+\.png)\?v=\d+" '
                          r'alt="([^"]*)" width="(\d+)" height="(\d+)">', out)
        self.assertEqual([(i[1], i[2], i[3]) for i in imgs], [("Before: old", "4", "3"), ("After", "6", "5")])
        self.assertIn("<figcaption>Before: old</figcaption>", out)
        self.assertIn("<figcaption>After</figcaption>", out)
        self.assertTrue(out.startswith('<div class="compare"><figure class="compare-pane">'))

    def test_a_compare_block_and_a_media_block(self):
        page, _ = herald.build({"blocks": [
            {"type": "compare", "label": "Header", "items": [
                {"src": "shots/before.png", "caption": "Old"}, ["shots/after.png", "New"]]},
            {"type": "image", "src": "shots/after.png", "caption": "The *new* one"},
            {"type": "video", "src": "clip.mp4", "caption": "Walkthrough"}]}, assets=self.assets())
        self.assertIn('<span class="label">Header</span>', page)
        self.assertEqual(page.count('<figure class="compare-pane">'), 2)
        self.assertIn('alt="The new one"', page)
        self.assertIn("<figcaption>The <em>new</em> one</figcaption>", page)
        self.assertRegex(page, r'<video class="media" src="page\.assets/[0-9a-f]{8}-clip\.mp4\?v=\d+" '
                               r'aria-label="Walkthrough" controls preload="metadata"></video>')

    def test_images_and_video_in_markdown(self):
        md = ("# Shots\n\n## 2026-10-01 Before and after\n\n![Old header](shots/before.png)\n\n"
              "A clip: ![Demo](clip.mp4)\n\n![Notes](secret.txt) and ![Gone](shots/gone.png)\n")
        (page, _), _, _ = quiet(herald.build_notes, md, assets=self.assets())
        self.assertRegex(page, r'<p><img class="media" src="page\.assets/[0-9a-f]{8}-before\.png\?v=\d+" '
                               r'alt="Old header" width="4" height="3"></p>')
        self.assertIn('aria-label="Demo" controls', page)
        # Anything else is never copied, and says so; a missing file says that.
        self.assertIn('<span class="media-missing">Not an image or video, so not copied: '
                      'secret.txt</span>', page)
        self.assertIn('<span class="media-missing">Image not found: shots/gone.png</span>', page)
        self.assertFalse(any("secret" in n for n in os.listdir(self.folder)))
        self.assertIn("img.media, video.media {", page)

    def test_relative_paths_read_from_the_markdown_files_folder(self):
        notes = os.path.join(self.src, "n.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write("# N\n\n![x](shots/after.png)\n")
        os.makedirs(os.path.join(self.dir, "home"))
        page_path = os.path.join(self.dir, "home", "page.html")
        # Run from another folder: the path is the Markdown file's, not the cwd's.
        res = subprocess.run([sys.executable, os.path.join(SKILL, "herald.py"), notes,
                              "--out", page_path], capture_output=True, text=True, cwd=self.dir,
                             env=dict(os.environ, HERALD_HOME=os.path.join(self.dir, "lh")))
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(page_path, encoding="utf-8") as fh:
            page = fh.read()
        name = re.search(r'src="\.herald/page\.assets/([^"?]+)\?v=', page).group(1)
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "home", ".herald", "page.assets", name)))

    def test_a_changed_image_changes_the_page_and_unused_copies_go(self):
        first = self.assets()
        with markdown.media(first):
            a = markdown.render("![x](shots/before.png)")
        first.prune()
        os.utime(os.path.join(self.src, "shots", "before.png"), (1, 2_000_000_000))
        again = self.assets()
        with markdown.media(again):
            b = markdown.render("![x](shots/before.png)")
        again.prune()
        self.assertNotEqual(a, b)
        # A render that points at nothing leaves no assets folder behind.
        none = self.assets()
        with markdown.media(none):
            markdown.render("no pictures")
        none.prune()
        self.assertFalse(os.path.exists(self.folder))

    def test_a_symlink_is_judged_by_its_target(self):
        os.symlink(os.path.join(self.src, "secret.txt"), os.path.join(self.src, "leak.png"))
        os.symlink(os.path.join(self.src, "shots", "after.png"), os.path.join(self.src, "pic.png"))
        assets = self.assets()
        with markdown.media(assets):
            out = markdown.render("![x](leak.png) ![y](pic.png)")
        self.assertIn('<span class="media-missing">Not an image or video, so not copied: '
                      'leak.png</span>', out)
        self.assertEqual([n.split("-", 1)[1] for n in os.listdir(self.folder)], ["after.png"])
        self.assertIn('alt="y" width="6" height="5"', out)

    def test_a_nul_in_a_path_is_not_found_not_a_crash(self):
        with markdown.media(self.assets()):
            out = markdown.render("![x](a%00.png)")
        self.assertIn('<span class="media-missing">Image not found: a%00.png</span>', out)

    def test_an_unreadable_directory_or_vanished_media_is_not_found_not_a_crash(self):
        locked = os.path.join(self.src, "locked.png")
        shutil.copy(os.path.join(self.src, "shots", "after.png"), locked)
        os.chmod(locked, 0)
        os.mkdir(os.path.join(self.src, "dir.png"))
        try:
            with markdown.media(self.assets()):
                out = markdown.render("![a](locked.png) ![b](dir.png)")
        finally:
            os.chmod(locked, 0o600)
        for name in ("locked.png", "dir.png"):
            self.assertIn('<span class="media-missing">Image not found: %s</span>' % name, out)
        # A file that goes between the stat and the copy.
        with unittest.mock.patch("shutil.copy2", side_effect=FileNotFoundError):
            with markdown.media(self.assets()):
                out = markdown.render("![v](shots/after.png)")
        self.assertIn('<span class="media-missing">Image not found: shots/after.png</span>', out)

    def test_only_paths_become_media_and_web_images_stay_links(self):
        out = markdown.render("![a](https://example.com/a.png) ![b](data:image/png;base64,xx) "
                              "![c](javascript:alert(1)) ![d](file:///etc/x.png) "
                              "![](http://example.com/v.mp4)")
        # The page makes no network request: a web image is its alt and URL.
        self.assertNotIn("<img", out)
        self.assertNotIn("<video", out)
        self.assertIn('<span class="media-missing">Web image, not loaded: a '
                      '<a href="https://example.com/a.png" target="_blank" '
                      'rel="noopener noreferrer">https://example.com/a.png</a></span>', out)
        self.assertIn('<span class="media-missing">Web video, not loaded: '
                      '<a href="http://example.com/v.mp4"', out)
        # Any other scheme leaves only the alt text.
        self.assertIn("</span> b c) d <span", out)
        for scheme in ("data:", "javascript:", "file:"):
            self.assertNotIn(scheme, out)

    def test_emphasis_never_reaches_into_an_image_path(self):
        out = markdown.render("![shot](my_new_shot_1.png) and _this_")
        self.assertIn('src="my_new_shot_1.png"', out)
        self.assertIn("<em>this</em>", out)
        self.assertEqual(markdown.plain("see ![the shot](a.png) here"), "see the shot here")

    def test_pages_without_media_carry_no_media_css(self):
        page, _ = herald.build({"blocks": [{"type": "doc", "body": "plain"}]})
        self.assertNotIn(".stat-value", page)
        self.assertNotIn("img.media", page)

    def test_image_size_reads_png_gif_and_jpeg_headers(self):
        path = os.path.join(self.dir, "x.png")
        png(path, 7, 9)
        self.assertEqual(herald.image_size(path), (7, 9))
        gif = os.path.join(self.dir, "x.gif")
        with open(gif, "wb") as fh:
            fh.write(b"GIF89a" + struct.pack("<HH", 11, 13) + b"\x00" * 8)
        self.assertEqual(herald.image_size(gif), (11, 13))
        jpg = os.path.join(self.dir, "x.jpg")
        with open(jpg, "wb") as fh:
            fh.write(b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"ab"
                     + b"\xff\xc0" + struct.pack(">HBHH", 11, 8, 21, 17) + b"\x00" * 6)
        self.assertEqual(herald.image_size(jpg), (17, 21))
        with open(path, "wb") as fh:
            fh.write(b"nope")
        self.assertIsNone(herald.image_size(path))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ExtensionTrace(unittest.TestCase):
    def test_the_tab_group_worker(self):
        res = subprocess.run(["node", os.path.join(HERE, "extension_trace.mjs")],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(res.stdout.rstrip().endswith("ok"), res.stdout)


def reeve_test_browser(pick_file=None):
    """The executable a reeve household picked (REAL_REEVE_PICK), when it is
    an absolute path to a runnable file, else None. Read, never written."""
    try:
        with open(pick_file or REAL_REEVE_PICK, encoding="utf-8") as fh:
            path = fh.read().strip()
    except (OSError, ValueError):
        return None
    if os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK):
        return path
    return None


def headless_browser(pick_file=None):
    """A Chromium browser to run pages in headless, whether it is Windows
    Chrome reached from WSL (paths then go through wslpath), and where it came
    from: HERALD_TEST_BROWSER, else a reeve household's browser pick, else one
    found installed. Its profile is a throwaway folder, so it never touches a
    browser the user has open."""
    if os.environ.get("HERALD_TEST_BROWSER"):
        return os.environ["HERALD_TEST_BROWSER"], False, "HERALD_TEST_BROWSER"
    picked = reeve_test_browser(pick_file)
    if picked:
        return (picked, picked.lower().endswith(".exe") and bool(shutil.which("wslpath")),
                "the reeve browser pick in %s" % (pick_file or REAL_REEVE_PICK))
    windows = next((p for p in herald.CHROME_PATHS if os.path.isfile(p)), None)
    if windows and shutil.which("wslpath"):
        return windows, True, "Windows Chrome, found installed"
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium"):
        if os.path.isfile(path):
            return path, False, "found installed"
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name), False, "found on PATH"
    return None, False, None


CHROME, ON_WINDOWS, CHROME_SOURCE = headless_browser()


class HeadlessBrowserChoice(unittest.TestCase):
    """The headless tests' binary: HERALD_TEST_BROWSER, else the reeve pick
    when it is a runnable file, else one found installed. Only temp files."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="herald-headless-")
        self.pick = os.path.join(self.dir, "browser-chrome")
        self.exe = os.path.join(self.dir, "chromium")
        with open(self.exe, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(self.exe, 0o755)
        self.saved = os.environ.pop("HERALD_TEST_BROWSER", None)

    def tearDown(self):
        if self.saved is not None:
            os.environ["HERALD_TEST_BROWSER"] = self.saved
        shutil.rmtree(self.dir)

    def write_pick(self, text):
        with open(self.pick, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_the_variable_then_the_reeve_pick(self):
        self.write_pick(self.exe + "\n")
        self.assertEqual(headless_browser(self.pick),
                         (self.exe, False, "the reeve browser pick in %s" % self.pick))
        os.environ["HERALD_TEST_BROWSER"] = "/custom/chrome"
        self.assertEqual(headless_browser(self.pick),
                         ("/custom/chrome", False, "HERALD_TEST_BROWSER"))

    def test_a_missing_or_bad_pick_falls_through_to_discovery(self):
        found = headless_browser(os.path.join(self.dir, "none"))
        os.chmod(self.exe, 0o644)
        for text in ("", "chromium", os.path.join(self.dir, "gone"), self.exe):
            self.write_pick(text)
            self.assertEqual(headless_browser(self.pick), found, text)


@unittest.skipUnless(CHROME, "no headless Chromium browser found: no HERALD_TEST_BROWSER, no "
                     "runnable reeve browser pick in %s, no Chrome or Chromium installed; set "
                     "HERALD_TEST_BROWSER" % REAL_REEVE_PICK)
class Headless(unittest.TestCase):
    """The timeline as the browser builds it: order, days, latest, click to scroll."""

    @classmethod
    def setUpClass(cls):
        # One line, so a run says which engine the assertions ran on.
        print("\nheadless tests: %s (%s)" % (CHROME, CHROME_SOURCE), file=sys.stderr)

    def setUp(self):
        with_tracker(self)

    PROBE = """<script>
setTimeout(function () {
  var rows = [].map.call(document.querySelectorAll('#herald-timeline .tl-item'), function (a) {
    return [a.closest('.tl-day').querySelector('time').getAttribute('datetime'),
            a.querySelector('.tl-label').textContent, a.getAttribute('href'), a.parentNode.className];
  });
  var heads = [].map.call(document.querySelectorAll('#herald-timeline .tl-when'), function (w) {
    return [w.querySelector('time').textContent, w.querySelectorAll('.tl-age').length];
  });
  var sum = document.querySelector('#herald-timeline summary');
  var latest = sum.querySelector('.tl-latest').textContent;
  sum.focus();
  sum.click();
  var rail = {tabIndex: sum.tabIndex, open: sum.parentNode.open};
  var link = document.querySelectorAll('#herald-timeline .tl-item')[1];
  var el = document.getElementById(link.getAttribute('href').slice(1));
  link.click();
  setTimeout(function () {
    var cur = document.querySelectorAll('#herald-timeline .is-current .tl-item');
    var head = document.querySelector('header.page').getBoundingClientRect();
    document.body.setAttribute('data-probe', JSON.stringify({
      rows: rows, heads: heads, latest: latest, rail: rail, flash: el.classList.contains('tl-flash'),
      current: [].map.call(cur, function (a) { return a.getAttribute('href'); }),
      top: Math.round(el.getBoundingClientRect().top), hash: location.hash,
      head: [Math.round(head.top), Math.round(head.bottom)], scrolled: window.scrollY}));
  }, 1200);
}, 200);
</script></body>"""

    # --dump-dom runs no animation frames, and the scrollspy waits on one.
    # Some headless builds (Edge on macOS) never advance a smooth scroll under
    # virtual time either, so a smooth scroll lands at once: where it lands is
    # what the tests check, not how it gets there.
    RAF = """<script>window.requestAnimationFrame = function (f) { return setTimeout(f, 16); };
var heraldSiv = Element.prototype.scrollIntoView;
Element.prototype.scrollIntoView = function (o) {
  return heraldSiv.call(this, o && typeof o === 'object' ? Object.assign({}, o, {behavior: 'auto'}) : o);
};</script>"""

    KEYS = """<script>
setTimeout(function () {
  var nav = document.getElementById('herald-timeline');
  var rail = {right: Math.ceil(nav.getBoundingClientRect().right), inner: window.innerWidth,
              view: document.documentElement.clientWidth, position: getComputedStyle(nav).position};
  var row = document.querySelector('#herald-timeline .tl-item');
  row.focus();
  row.click();
  setTimeout(function () {
    row.dispatchEvent(new KeyboardEvent('keydown', {key: 'End', bubbles: true}));
    window.scrollTo(0, document.documentElement.scrollHeight);
    setTimeout(function () {
      var cur = document.querySelector('#herald-timeline .is-current .tl-item');
      document.body.setAttribute('data-probe', JSON.stringify({
        rail: rail, current: cur && cur.getAttribute('href')}));
    }, 300);
  }, 1200);
}, 200);
</script></body>"""

    NARROW = """<script>
setTimeout(function () {
  window.scrollTo(0, 1500);
  setTimeout(function () {
    var head = document.querySelector('header.page').getBoundingClientRect();
    var bar = document.getElementById('herald-timeline').getBoundingClientRect();
    document.body.setAttribute('data-probe', JSON.stringify({
      scrolled: window.scrollY, head: [Math.round(head.top), Math.round(head.bottom)],
      bar: Math.round(bar.top)}));
  }, 300);
}, 200);
</script></body>"""

    # Scroll down the page 10px at a time; at each stop, where the highlighted
    # section starts and ends against the bottom of the pinned header and bar.
    SPY = """<script>
setTimeout(function () {
  var stops = [], y = 0;
  function step() {
    var cur = document.querySelector('#herald-timeline .is-current .tl-item');
    var cover = document.querySelector('header.page').getBoundingClientRect().bottom;
    var nav = document.getElementById('herald-timeline');
    if (getComputedStyle(nav).position !== 'fixed') { cover = Math.max(cover, nav.getBoundingClientRect().bottom); }
    var el = cur && document.getElementById(cur.getAttribute('href').slice(1));
    var r = el && el.getBoundingClientRect();
    // Unrounded: a section a fraction of a pixel below the cover still shows.
    stops.push([window.scrollY, cur && cur.getAttribute('href'),
                r ? r.bottom : null, cover, r ? Math.round(r.top) : null]);
    y += 10;
    if (y > document.documentElement.scrollHeight) {
      document.body.setAttribute('data-probe', JSON.stringify({stops: stops}));
      return;
    }
    go();
  }
  // --dump-dom fires no scroll event of its own.
  function go() { window.scrollTo(0, y); window.dispatchEvent(new Event('scroll')); setTimeout(step, 20); }
  go();
}, 200);
</script></body>"""

    # Click the row of the first dated section on the page, then scroll a
    # little by hand: which row is highlighted.
    FIRST = """<script>
setTimeout(function () {
  var id = document.querySelector('.wrap [data-date][id]').id;
  var row = document.querySelector('#herald-timeline .tl-item[href="#' + id + '"]');
  row.click();
  setTimeout(function () {
    document.body.dispatchEvent(new WheelEvent('wheel', {bubbles: true}));
    window.scrollBy(0, 5);
    window.dispatchEvent(new Event('scroll'));
    setTimeout(function () {
      var cur = document.querySelector('#herald-timeline .is-current .tl-item');
      document.body.setAttribute('data-probe', JSON.stringify({
        clicked: row.getAttribute('href'), current: cur && cur.getAttribute('href')}));
    }, 300);
  }, 1200);
}, 200);
</script></body>"""

    TIPS = """<script>
setTimeout(function () {
  var tip = document.getElementById('herald-tip');
  var tips = [].map.call(document.querySelectorAll('#herald-timeline .tl-when'), function (w) {
    w.focus();
    var shown = tip.classList.contains('is-shown');
    w.blur();
    return [w.querySelector('time').textContent, tip.textContent, shown, tip.classList.contains('is-shown')];
  });
  var head = document.querySelector('#herald-timeline .tl-when');
  head.dispatchEvent(new MouseEvent('mouseenter'));
  var hover = tip.classList.contains('is-shown');
  head.dispatchEvent(new MouseEvent('mouseleave'));
  document.body.setAttribute('data-probe', JSON.stringify({
    tips: tips, hover: [hover, tip.classList.contains('is-shown')], tabIndex: head.tabIndex,
    rowTitle: document.querySelector('#herald-timeline .tl-item').title}));
}, 200);
</script></body>"""

    # Every copy button on the page, clicked in turn, against a clipboard that
    # records what it is handed (headless Chrome cannot read the real one).
    # Each code block is also scrolled sideways: its button must not move.
    COPY = """<script>
var copied = [];
Object.defineProperty(navigator, 'clipboard', {value: {writeText: function (t) {
  copied.push(t); return Promise.resolve(); }}});
var exec = document.execCommand.bind(document);
document.execCommand = function (cmd) {
  if (cmd === 'copy') { copied.push(document.activeElement.value); return true; }
  return exec.apply(null, arguments);
};
setTimeout(function () {
  var blocks = [].map.call(document.querySelectorAll('.code-block'), function (wrap) {
    var btn = wrap.querySelector('button'), pre = wrap.querySelector('pre');
    var code = pre.querySelector('code').getBoundingClientRect();
    var before = btn.getBoundingClientRect();
    pre.scrollLeft = 400;
    var after = btn.getBoundingClientRect(), box = pre.getBoundingClientRect();
    btn.focus();
    return {label: btn.getAttribute('aria-label'), focused: document.activeElement === btn,
            scrolled: pre.scrollLeft, moved: [after.left - before.left, after.top - before.top],
            inside: after.right <= box.right && after.top >= box.top,
            corner: [Math.round(box.right - after.right), Math.round(after.top - box.top)],
            clear: after.bottom <= code.top};
  });
  var btns = document.querySelectorAll('[data-copy]');
  // An icon button reads as its tooltip and the icon it shows.
  function label(b) {
    if (!b.querySelector('svg')) { return b.textContent; }
    var shown = [].filter.call(b.querySelectorAll('svg'), function (svg) {
      return getComputedStyle(svg).display !== 'none'; });
    return [b.title].concat(shown.map(function (svg) { return svg.getAttribute('class'); }));
  }
  [].forEach.call(btns, function (b) { b.click(); });
  setTimeout(function () {
    var labels = [].map.call(btns, label);
    setTimeout(function () {
      document.body.setAttribute('data-probe', JSON.stringify({blocks: blocks, copied: copied,
        labels: labels, after: [].map.call(btns, label)}));
    }, 1500);
  }, 300);
}, 200);
</script></body>"""

    # The header's title as wrapped: its Copy button on the same line as the
    # title's last word, and the header no wider than the window.
    HEAD = """<script>
setTimeout(function () {
  var head = document.querySelector('header.page'), btn = head.querySelector('h1 button');
  var range = document.createRange();
  range.selectNodeContents(btn.previousSibling);
  var rects = range.getClientRects(), last = rects[rects.length - 1];
  var b = btn.getBoundingClientRect();
  document.body.setAttribute('data-probe', JSON.stringify({
    sameLine: b.top < last.bottom && b.bottom > last.top, fits: head.scrollWidth <= head.clientWidth,
    page: document.documentElement.scrollWidth <= document.documentElement.clientWidth}));
}, 200);
</script></body>"""

    # The code box as the browser draws it, wherever the fence landed:
    # boxed, scrolling sideways inside its card, its button fixed in the corner.
    BOX = """<script>
setTimeout(function () {
  var blocks = [].map.call(document.querySelectorAll('.code-block'), function (wrap) {
    var btn = wrap.querySelector('button'), pre = wrap.querySelector('pre');
    var st = getComputedStyle(pre), card = wrap.closest('.card').getBoundingClientRect();
    var before = btn.getBoundingClientRect();
    pre.scrollLeft = 400;
    var after = btn.getBoundingClientRect(), box = pre.getBoundingClientRect();
    return {overflow: st.overflowX, background: st.backgroundColor, border: st.borderTopWidth,
            wide: pre.scrollWidth > pre.clientWidth, scrolled: pre.scrollLeft,
            moved: [after.left - before.left, after.top - before.top],
            inside: after.right <= box.right && after.top >= box.top,
            inCard: box.right <= card.right && box.left >= card.left};
  });
  document.body.setAttribute('data-probe', JSON.stringify({blocks: blocks}));
}, 200);
</script></body>"""

    # No clipboard at all: the button says Ctrl+C and leaves the code selected.
    NOCOPY = """<script>
Object.defineProperty(navigator, 'clipboard', {value: {writeText: function () {
  return Promise.reject(new Error('denied')); }}});
document.execCommand = function () { return false; };
setTimeout(function () {
  var btn = document.querySelector('.code-block button');
  btn.click();
  setTimeout(function () {
    document.body.setAttribute('data-probe', JSON.stringify({label: btn.textContent,
      selected: String(window.getSelection())}));
  }, 300);
}, 200);
</script></body>"""

    LONG = "SELECT id, data_listing FROM orders WHERE " + " AND ".join(
        "col_%d = 'x'" % n for n in range(30)) + ";"
    SQL = ("-- DB: orders listing | <prod> & \"quoted\"\n" + LONG +
           "\n\n    UPDATE orders SET a = 1  \n  WHERE id = 7;")

    # Undated sections between dated ones, as a ticket's notes often have.
    GAPS = """# ABC-2 Gaps

**Outcome:** Asked the supplier 2026-09-29.

## Detail

Nothing new from the supplier.

## 2026-10-05 Follow-up

Nothing new from the supplier.

## Ticket

Nothing new from the supplier.

## What is going on

Nothing new from the supplier.

## 2026-10-02 Verification

Nothing new from the supplier.

## Caveats

Nothing new from the supplier.

## 2026-10-06 Asked the roofer

Nothing new from the supplier.

## 2026-10-07 Second follow-up

Nothing new from the supplier.
"""

    TIMED = """# ABC-1 Times

## 2026-09-30 9:05 AM Asked the supplier

## 2026-09-28 Investigation

## 2026-09-29 18:19 Escalated

## 2026-09-30 14:05 Replied
"""

    def probe(self, probe, size="1440,900", md=NOTES, budget=5000, page=None):
        tmp = tempfile.mkdtemp(prefix="herald-chrome-")
        try:
            filler = "\n\n".join(["Filler paragraph."] * 60)
            md = md.replace("Nothing new from the supplier.", filler).replace(
                "Date last, still a dated section.", filler)
            if page is None:
                (page, _), _, _ = quiet(herald.build_notes, md)
            path = os.path.join(tmp, "probe.html")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(page.replace("</body>", self.RAF + probe))

            def win(p):
                if not ON_WINDOWS:
                    return p
                return subprocess.run(["wslpath", "-w", p], capture_output=True,
                                      text=True, check=True).stdout.strip()

            url = ("file:" + win(path).replace("\\", "/")) if ON_WINDOWS else "file://" + path
            # HOME is a scratch folder for the run, so Chromium finds no login
            # keychain and macOS puts up a "Keychain Not Found" dialog on the
            # user's screen: a mock keychain and a plain password store keep
            # it off the keychain entirely.
            dom = subprocess.run(
                [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
                 "--no-default-browser-check", "--use-mock-keychain", "--password-store=basic",
                 "--user-data-dir=" + win(os.path.join(tmp, "profile")),
                 "--window-size=" + size, "--virtual-time-budget=%d" % budget, "--dump-dom", url],
                capture_output=True, text=True, timeout=90,
                cwd="/mnt/c" if ON_WINDOWS else None).stdout
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        found = re.search(r'data-probe="([^"]*)"', dom)
        self.assertIsNotNone(found, "probe did not run")
        return json.loads(html.unescape(found.group(1)))

    def test_timeline_in_chrome(self):
        probe = self.probe(self.PROBE)
        self.assertEqual(probe["rows"], [
            ["2026-09-28", "Investigation", "#2026-09-28-investigation", "tl-event"],
            ["2026-09-29", "Asked the supplier (roofing)",
             "#2026-09-29-asked-the-supplier-roofing", "tl-event"],
            ["2026-10-01", "Relayed the answer, message 819692",
             "#2026-10-01-relayed-the-answer-message-819692", "tl-event"],
            ["2026-10-01", "Relayed the answer, message 819692",
             "#2026-10-01-relayed-the-answer-message-819692-2", "tl-event"],
            ["2026-10-05", "Follow-up drafted", "#2026-10-05-follow-up-drafted",
             "tl-event is-newest"],
        ])
        # Same-day events share one date, written once. Under it, the year
        # once 2026 is past, and how long ago only for the newest day.
        past = int(datetime.date.today().year != 2026)
        self.assertEqual(probe["heads"], [["28 Sep", past], ["29 Sep", past], ["1 Oct", past],
                                          ["5 Oct", past + 1]])
        self.assertTrue(probe["latest"].startswith("Latest: Follow-up drafted, "), probe["latest"])
        # The clicked row is the one the scrollspy highlights.
        self.assertEqual(probe["current"], ["#2026-09-29-asked-the-supplier-roofing"])
        self.assertTrue(probe["flash"])
        # The header stays pinned at the top, and the section lands just clear of it.
        self.assertGreater(probe["scrolled"], 0)
        self.assertEqual(probe["head"][0], 0)
        self.assertLess(abs(probe["top"] - probe["head"][1] - 24), 4)
        self.assertEqual(probe["hash"], "")
        # Wide, the rail's summary is a title: not tabbable, and a click does not fold it.
        self.assertEqual(probe["rail"], {"tabIndex": -1, "open": True})

    def test_a_scroll_key_unpins_and_the_rail_fits_just_past_the_breakpoint(self):
        # The window frame takes up to 16px (Windows), so innerWidth is just
        # past 1360, the rail's first width.
        probe = self.probe(self.KEYS, size="1376,900")
        rail = probe["rail"]
        self.assertTrue(1360 <= rail["inner"] <= 1376, rail)
        self.assertEqual(rail["position"], "fixed")
        self.assertLessEqual(rail["right"], rail["view"] - 16)
        # Focus is still on the clicked row; End scrolls the page all the same.
        self.assertEqual(probe["current"], "#2026-10-01-relayed-the-answer-message-819692-2")

    def test_narrow_the_bar_sticks_just_below_the_pinned_header(self):
        probe = self.probe(self.NARROW, size="900,900")
        self.assertGreater(probe["scrolled"], 0)
        self.assertEqual(probe["head"][0], 0)
        self.assertLess(abs(probe["bar"] - probe["head"][1]), 2)

    def test_short_and_narrow_the_highlight_is_never_hidden_under_the_header(self):
        # GAPS is the page that hides it at 500x705, NOTES at 884x405.
        for md, size in itertools.product((NOTES, self.GAPS), ("500,705", "884,405")):
            stops = self.probe(self.SPY, size=size, md=md, budget=60000)["stops"]
            self.assertTrue(any(s[1] for s in stops), size)
            for scrolled, href, bottom, cover, top in stops:
                if href:
                    self.assertGreater(bottom, cover, (md[:8], size, scrolled, href))

    def test_in_an_undated_stretch_nothing_is_highlighted(self):
        stops = self.probe(self.SPY, md=self.GAPS, budget=60000)["stops"]
        # The next dated section is never taken while it is still well down
        # the window: only in the gap just after the one above slid away.
        for scrolled, href, bottom, cover, top in stops:
            if href:
                self.assertLessEqual(top, 200, (scrolled, href))
        # Reading "Ticket" or "Caveats", nothing; each dated section, its row.
        hrefs = [s[1] for s in stops]
        runs = [h for i, h in enumerate(hrefs) if i == 0 or h != hrefs[i - 1]]
        self.assertEqual(runs, [None, "#2026-10-05-follow-up", None, "#2026-10-02-verification", None,
                                "#2026-10-06-asked-the-roofer", "#2026-10-07-second-follow-up"])

    def test_narrow_a_clicked_first_section_stays_highlighted_after_a_hand_scroll(self):
        for size in ("500,705", "884,405"):
            probe = self.probe(self.FIRST, size=size)
            self.assertEqual(probe["current"], probe["clicked"], size)

    def test_a_date_shows_its_full_date_and_time_on_hover_or_focus(self):
        probe = self.probe(self.TIPS, md=self.TIMED)
        age = r"(today|yesterday|tomorrow|in \d+ days?|\d+ (day|week|month|year)s? ago)"
        tips = probe["tips"]
        self.assertEqual([t[0] for t in tips], ["28 Sep", "29 Sep", "30 Sep"])
        # Shown while focused, hidden once focus leaves.
        self.assertEqual([t[2:] for t in tips], [[True, False]] * 3)
        # No time in the heading: the full date, no invented time.
        self.assertRegex(tips[0][1], r"^Monday, 28 September 2026 · %s$" % age)
        # One time: written in, as in the notes.
        self.assertRegex(tips[1][1], r"^Tuesday, 29 September 2026, 18:19 · %s$" % age)
        # Different times on one day: each time and label on its own line.
        self.assertRegex(tips[2][1], r"^Wednesday, 30 September 2026 · %s\n"
                                     r"09:05 Asked the supplier\n14:05 Replied$" % age)
        self.assertEqual(probe["hover"], [True, False])
        self.assertEqual(probe["tabIndex"], 0)
        # The row keeps its own tooltip.
        self.assertRegex(probe["rowTitle"], r"^Investigation\nMon 28 Sep(, | 2026, )")

    def check_copy(self, probe, expected, icons=0):
        self.assertEqual(probe["copied"], expected)
        # The header's icons turn to a check, the rest say Copied; then each
        # goes back, the icons to the copy icon and their own tooltip.
        self.assertEqual(probe["labels"][:icons], [["Copied", "icon-done"]] * icons)
        self.assertEqual(probe["labels"][icons:], ["Copied"] * (len(expected) - icons))
        self.assertEqual(probe["after"][:icons],
                         [["Copy the title", "icon-copy"], ["Copy the ticket link", "icon-copy"]][:icons])
        self.assertEqual(probe["after"][icons:], ["Copy"] * (len(expected) - icons))
        for b in probe["blocks"]:
            self.assertEqual((b["label"], b["focused"], b["inside"], b["clear"]),
                             ("Copy code", True, True, True), b)
            self.assertEqual(b["moved"], [0, 0], b)
            self.assertLess(max(b["corner"]), 12, b)
        # The long line really scrolls, and its button stayed put through it.
        self.assertGreater(probe["blocks"][0]["scrolled"], 0)

    def test_a_code_blocks_button_copies_its_exact_text(self):
        md = ("# ABC-3 Copy\n\n## 2026-10-01 Queries\n\n```sql\n%s\n```\n\n"
              '```draft label="Reply"\nHi,\n\nsee below\n```\n\n~~~\nsecond\n~~~\n' % self.SQL)
        probe = self.probe(self.COPY, md=md)
        # The header's two first: no card around them, so each copies its data-raw.
        self.check_copy(probe, ["ABC-3 Copy", TRACKER + "ABC-3",
                                self.SQL, "Hi,\n\nsee below", "second"], icons=2)

    def test_the_title_wraps_with_its_copy_button_and_never_overflows(self):
        # At 836 the last word ends the line, where a plain break would leave
        # the button alone below; 500 is the narrowest headless Chrome goes.
        long = "ABC-9 Broken link https://example.com/a/very/long/path/that/never/breaks/x"
        for title, size in (("ABC-1099 Example Garden Centre: Site traffic shows 0 returning "
                             "visitors", "836,800"), (long, "500,800"), (long, "836,800")):
            probe = self.probe(self.HEAD, size=size, md="# %s\n\n## 2026-10-01 x\n\ny\n" % title)
            self.assertTrue(probe["sameLine"], (size, title, probe))
            self.assertTrue(probe["fits"] and probe["page"], (size, title, probe))

    def test_a_payload_pages_code_copies_the_same(self):
        page, _ = herald.build({"title": "Plan", "blocks": [
            {"type": "doc", "label": "Queries", "body": "```sql\n%s\n```" % self.SQL},
            {"label": "Reply", "body": "Hi"},
        ]})
        probe = self.probe(self.COPY, page=page)
        self.check_copy(probe, [self.SQL, "Hi"])

    def test_a_fence_in_a_step_detail_is_boxed_and_scrolls(self):
        page, _ = herald.build({"title": "Plan", "blocks": [{"type": "steps", "items": [
            {"title": "Run it", "detail": "```sql\n%s\n```" % self.LONG}]}]})
        blocks = self.probe(self.BOX, page=page)["blocks"]
        self.assertEqual(len(blocks), 1)
        b = blocks[0]
        self.assertEqual(b["overflow"], "auto", b)
        self.assertNotIn(b["background"], ("rgba(0, 0, 0, 0)", "transparent"), b)
        self.assertEqual(b["border"], "1px", b)
        self.assertTrue(b["wide"] and b["scrolled"] > 0, b)
        self.assertEqual(b["moved"], [0, 0], b)
        self.assertTrue(b["inside"] and b["inCard"], b)

    def test_without_a_clipboard_the_code_is_left_selected(self):
        md = "# ABC-4 Copy\n\n## 2026-10-01 Query\n\n```sql\n%s\n```\n" % self.SQL
        probe = self.probe(self.NOCOPY, md=md)
        self.assertEqual(probe, {"label": "Press Ctrl+C", "selected": self.SQL})


class GraphFooter(unittest.TestCase):
    BLOCK = {"type": "graph", "label": "G", "groups": True, "nodes": [
        {"id": "a", "title": "A", "group": "You"}, {"id": "b", "title": "B", "group": "Brain"}],
        "edges": [{"from": "a", "to": "b"}]}

    def render(self, block):
        page, _ = herald.build({"title": "T", "blocks": [block]})[:2]
        return page

    def test_hint_sits_inside_the_view_stage_not_over_the_legend(self):
        page = self.render(self.BLOCK)
        self.assertIn("gchip", page)
        stage = re.search(r'<div class="graph-stage">(.*?)<div class="graph-tools">', page, re.S)
        self.assertIsNotNone(stage)
        self.assertIn('class="graph-hint"', stage.group(1))
        # the legend comes after the stage, outside it
        self.assertLess(page.index('class="graph-stage"'), page.index('class="graph-legend"'))
        self.assertNotIn("graph-hint", page[page.index('class="graph-legend"'):].split("</section>")[0])
        # the hint is positioned against the stage, which ends above the legend
        self.assertRegex(page, r"\.graph-stage \{ position: relative; \}")

    def test_hint_is_never_positioned_against_the_wrap(self):
        page = self.render(self.BLOCK)
        self.assertNotRegex(page, r'class="graph-wrap"[^>]*>(?:(?!graph-stage).)*graph-hint')

    def test_no_legend_still_has_the_hint(self):
        block = dict(self.BLOCK, nodes=[{"id": "a", "title": "A"}], edges=[])
        page = self.render(block)
        self.assertNotIn('class="graph-legend"', page)
        self.assertIn('class="graph-hint"', page)


def graph_block(label, nodes, pairs, tag="then"):
    """A graph block from (id, title, rows) nodes and (from, to) pairs."""
    return {"type": "graph", "label": label,
            "nodes": [{"id": i, "title": t, "rows": r} for i, t, r in nodes],
            "edges": [{"from": a, "to": b, "label": tag} for a, b in pairs]}


def graph_chain(n):
    return graph_block("Chain", [("n%d" % i, "Step %d" % i, ["does thing %d" % i]) for i in range(n)],
                       [("n%d" % i, "n%d" % (i + 1)) for i in range(n - 1)])


def graph_tree():
    ids = ["root", "a", "b", "c", "a1", "a2", "b1", "c1", "c2", "c3"]
    return graph_block("Tree", [(i, i.upper(), ["node " + i]) for i in ids],
                       [("root", "a"), ("root", "b"), ("root", "c"), ("a", "a1"), ("a", "a2"),
                        ("b", "b1"), ("c", "c1"), ("c", "c2"), ("c", "c3")], tag="has")


def graph_diamond():
    return graph_block("Diamond", [("in", "Input", ["a request"]), ("l", "Left path", ["fast check"]),
                                   ("r", "Right path", ["slow check", "with a cache"]),
                                   ("out", "Merge", ["one answer"])],
                       [("in", "l"), ("in", "r"), ("l", "out"), ("r", "out"), ("in", "out")],
                       tag="split")


def graph_dense():
    pairs = [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5), (2, 5), (2, 6), (3, 6), (3, 7), (4, 8),
             (5, 8), (5, 9), (6, 9), (6, 10), (7, 10), (7, 11), (8, 11), (0, 9), (1, 10), (2, 11),
             (4, 9), (3, 5)]
    return graph_block("Dense", [("d%d" % i, "Service %d" % i, ["port %d" % (8000 + i)])
                                 for i in range(12)],
                       [("d%d" % a, "d%d" % b) for a, b in pairs], tag="calls")


def graph_before():
    """The diagram from the report that started this: an edge ran under a box,
    labels sat on lines and borders."""
    return graph_block("Before", [
        ("you", "You", ["ask for work"]),
        ("reeve", "Reeve", ["sends jobs out", "remembers this", "conversation only"]),
        ("worker", "Worker", ["builds, reviews,", "researches"]),
        ("job", "Job folder", ["errands/<job>/", "instructions, status log,", "report",
                               "kept forever, 1,506 of them"]),
        ("copy", "Worker's local copy", ["screenshots, CSVs, pages", "saved here mostly"]),
        ("cleanup", "Cleanup after landing", ["copy removed"]),
        ("done", "Done this session list", ["lives in the chat", "gone when session ends"]),
        ("recall", "Finding past work", ["must know the job name", "open folders one by one",
                                         "no keywords, no timeline"])],
        [("you", "reeve"), ("reeve", "worker"), ("reeve", "job"), ("worker", "job"),
         ("worker", "copy"), ("copy", "cleanup"), ("reeve", "done"), ("job", "recall")],
        tag="status + report")


def graph_saved():
    """The second diagram from that report: one wrapped edge ran along the
    view's hint, and wrapped edges went the long way round."""
    return {"type": "graph", "label": "Saved", "nodes": [
        {"id": "you", "title": "You", "rows": ["ask for work"]},
        {"id": "reeve", "title": "Reeve", "rows": ["sends jobs out"]},
        {"id": "scripts", "title": "Household scripts",
         "rows": ["send, finish, land, push", "write memory by themselves", "never rely on my recall"]},
        {"id": "worker", "title": "Worker", "rows": ["builds, reviews,", "researches"]},
        {"id": "job", "title": "Job folder",
         "rows": ["errands/<job>/", "instructions, status log, report", "files/  screenshots, CSVs, pages"]},
        {"id": "card", "title": "Job note",
         "rows": ["brain/jobs/<job>.md", "project, date, type, outcome", "keywords, links to files"]},
        {"id": "timeline", "title": "Project timeline",
         "rows": ["brain/projects/<project>.md", "one dated line per event:", "sent, finished, landed, pushed"]},
        {"id": "index", "title": "Search index",
         "rows": ["brain/index.sqlite", "built from the notes", "rebuildable any time"]},
        {"id": "backfill", "title": "One-time backfill", "rows": ["1,506 past job folders", "turned into notes once"]}],
        "edges": [{"from": a, "to": b, "label": t} for a, b, t in [
            ("you", "reeve", "asks"), ("reeve", "scripts", "sends job"), ("scripts", "worker", "launches"),
            ("worker", "job", "report + files"), ("scripts", "card", "writes + updates"),
            ("scripts", "timeline", "adds a line"), ("job", "card", "summary, keywords"),
            ("backfill", "card", "past jobs"), ("card", "index", "indexed"), ("timeline", "index", "indexed")]]}


def graph_cycle():
    return graph_block("Cycle", [(c, c.upper() + " stage", ["step " + c]) for c in "abcde"],
                       [("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "a"), ("b", "d")], tag="next")


def graph_fan(n=14):
    return graph_block("Fan", [("hub", "Hub", ["sends to all"])] +
                       [("s%d" % i, "Spoke %d" % i, ["leaf"]) for i in range(n)],
                       [("hub", "s%d" % i) for i in range(n)], tag="feeds")


def graph_tree15():
    return graph_block("Tree15", [("t%d" % i, "Node %d" % i, ["leaf %d" % i]) for i in range(15)],
                       [("t%d" % ((i - 1) // 2), "t%d" % i) for i in range(1, 15)], tag="has")


def graph_loose():
    return graph_block("Loose", [("d%d" % i, "Part %d" % i, ["row %d" % i]) for i in range(10)], [])


def graph_parallel(pairs, tags):
    return {"type": "graph", "label": "Parallel " + "/".join(tags),
            "nodes": [{"id": "a", "title": "Alpha", "rows": ["one side"]},
                      {"id": "b", "title": "Beta", "rows": ["other side"]}],
            "edges": [{"from": x, "to": y, "label": t} for (x, y), t in zip(pairs, tags)]}


def graph_fanwrap(n=12, jumps=(5, 8, 11)):
    """A chain of n that wraps onto rows, plus jumps from its first box."""
    nodes = [("n%d" % i, "Node %d" % i, ["does thing %d" % i]) for i in range(n)]
    pairs = [("n%d" % i, "n%d" % (i + 1)) for i in range(n - 1)] + [("n0", "n%d" % j) for j in jumps]
    block = graph_block("Fanwrap%d" % n, nodes, pairs)
    for e in block["edges"]:
        if e["from"] == "n0" and int(e["to"][1:]) in jumps:
            e["label"] = "jump %s" % e["to"][1:]
    return block


def graph_fwback():
    nodes = [("n%d" % i, "Node %d" % i, ["does thing %d" % i]) for i in range(14)]
    return graph_block("Fwback", nodes, [("n%d" % i, "n%d" % (i + 1)) for i in range(13)]
                       + [("n13", "n0"), ("n12", "n1")])


def graph_r243():
    """Fitted by width on the cards from 561px to about 610px, where the
    drawing sits at the card's left edge and shrinks with it."""
    def node(i, title, rows):
        return {"id": "v%d" % i, "title": "N" * title, "rows": ["r" * k for k in rows]}

    nodes = [node(1, 17, (12, 8, 11)), node(2, 3, ()), node(3, 14, ()), node(4, 9, (25, 21)),
             node(5, 23, ()), node(6, 4, (8, 23, 12, 21)), node(7, 4, (29,)),
             node(8, 10, (6, 17, 25, 7, 5)), node(9, 23, ()), node(10, 6, ()), node(11, 6, ()),
             node(13, 17, (20, 29)), node(14, 3, (8,)), node(15, 12, ())]
    pairs = [(2, 9), (5, 13), (8, 10), (10, 5), (11, 14), (13, 3), (15, 5)]
    return {"type": "graph", "label": "R243", "nodes": nodes,
            "edges": [{"from": "v%d" % a, "to": "v%d" % b, "label": "x" * 7} for a, b in pairs]}


def graph_web(n=60, m=98, cols=27, span=8):
    """A big, dense diagram: n boxes over `cols` columns, each fed from the
    column before, plus edges reaching up to `span` columns on, picked by a
    fixed pseudo-random sequence so the payload never changes."""
    state = [7]

    def pick(k):
        state[0] = (state[0] * 1103515245 + 12345) % 2 ** 31
        return (state[0] >> 8) % k

    layer = sorted(i % cols for i in range(n))
    by = {}
    for i, c in enumerate(layer):
        by.setdefault(c, []).append(i)
    pairs = set()
    for i, c in enumerate(layer):
        if c:
            pairs.add((by[c - 1][pick(len(by[c - 1]))], i))
    while len(pairs) < m:
        a = pick(n)
        if layer[a] < cols - 1:
            c = min(cols - 1, layer[a] + 1 + pick(span))
            pairs.add((a, by[c][pick(len(by[c]))]))
    return graph_block("Web", [("v%d" % i, "Node %d" % i, ["row %d" % i]) for i in range(n)],
                       [("v%d" % a, "v%d" % b) for a, b in sorted(pairs)], tag="uses")


class GraphLayout(unittest.TestCase):
    """Geometry of the computed layout, read back from the rendered SVG."""

    FIXTURES = (graph_before, graph_tree, graph_diamond, lambda: graph_chain(10), graph_dense)
    LABEL_H = 16.0

    @staticmethod
    def sample(d):
        toks = re.findall(r"[MLCQ]|-?\d+(?:\.\d+)?", d)
        pts, i, cmd, pen = [], 0, None, (0.0, 0.0)
        while i < len(toks):
            if toks[i] in "MLCQ":
                cmd = toks[i]
                i += 1
                continue
            take = {"M": 2, "L": 2, "C": 6, "Q": 4}[cmd]
            v = [float(t) for t in toks[i:i + take]]
            i += take
            ctrl = [pen] + [(v[j], v[j + 1]) for j in range(0, take, 2)]
            if cmd != "M":
                for k in range(1, 41):
                    t = k / 40.0
                    pts_ = ctrl
                    while len(pts_) > 1:  # de Casteljau, any degree
                        pts_ = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                                for a, b in zip(pts_, pts_[1:])]
                    pts.append(pts_[0])
            else:
                pts.append(ctrl[-1])
            pen = ctrl[-1]
        return pts

    def parse(self, block):
        svg = herald.render_graph(block)
        ids = [n["id"] for n in block["nodes"]]
        boxes = [tuple(float(v) for v in m) for m in re.findall(
            r'<rect class="gbody" x="([\d.-]+)" y="([\d.-]+)" width="([\d.-]+)" height="([\d.-]+)"',
            svg)]
        paths = [self.sample(d) for d in re.findall(r'<path class="gedge" d="([^"]+)"', svg)]
        labels = [tuple(float(v) for v in m) for m in re.findall(
            r'<rect class="gcard-bg" x="([\d.-]+)" y="([\d.-]+)" width="([\d.-]+)" height="([\d.-]+)"',
            svg)]
        size = [float(v) for v in re.search(r'data-gw="([\d.]+)" data-gh="([\d.]+)"', svg).groups()]
        self.assertEqual(len(boxes), len(ids))
        return svg, dict(zip(ids, boxes)), paths, labels, size

    @staticmethod
    def crosses(p, q, r):
        """Whether the straight piece p-q passes through rectangle r."""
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

    @staticmethod
    def fit(w, h):
        return min(780.0 / w, 380.0 / h)

    @staticmethod
    def inside(p, r, pad=0.5):
        return r[0] + pad < p[0] < r[0] + r[2] - pad and r[1] + pad < p[1] < r[1] + r[3] - pad

    @staticmethod
    def overlap(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]

    def test_no_edge_runs_through_a_box_it_does_not_join(self):
        for make in self.FIXTURES:
            block = make()
            _, boxes, paths, _, _ = self.parse(block)
            self.assertEqual(len(paths), len(block["edges"]))
            for e, pts in zip(block["edges"], paths):
                for nid, r in boxes.items():
                    if nid in (e["from"], e["to"]):
                        continue
                    hit = [p for p in pts if self.inside(p, r)]
                    self.assertFalse(hit, "%s: %s->%s crosses %s at %s"
                                     % (block["label"], e["from"], e["to"], nid, hit[:1]))

    def test_no_label_sits_on_a_box_or_another_label(self):
        for make in self.FIXTURES:
            block = make()
            _, boxes, _, labels, _ = self.parse(block)
            self.assertEqual(len(labels), len(block["edges"]), block["label"])
            for lb in labels:
                for nid, r in boxes.items():
                    self.assertFalse(self.overlap(lb, r), "%s: label %s on %s" % (block["label"], lb, nid))
            for i, a in enumerate(labels):
                for b in labels[i + 1:]:
                    self.assertFalse(self.overlap(a, b), "%s: labels %s and %s" % (block["label"], a, b))

    def test_boxes_never_overlap(self):
        for make in self.FIXTURES:
            block = make()
            _, boxes, _, _, _ = self.parse(block)
            items = list(boxes.items())
            for i, (a, ra) in enumerate(items):
                for b, rb in items[i + 1:]:
                    self.assertFalse(self.overlap(ra, rb), "%s: %s and %s" % (block["label"], a, b))

    def test_a_label_sits_on_its_halo_over_the_lines(self):
        svg, _, _, labels, _ = self.parse(graph_before())
        self.assertEqual(svg.count('class="gcard-bg"'), svg.count('class="gcard"'))
        self.assertRegex(svg, r'<rect class="gcard-bg"[^>]*/><text class="gcard"')
        # every line first, then the labels, then the boxes
        self.assertLess(svg.rindex('class="gedge"'), svg.index('class="gcard-bg"'))
        self.assertLess(svg.rindex('class="gcard"'), svg.index('class="gnode"'))
        page, _ = herald.build({"title": "T", "blocks": [graph_before()]})[:2]
        self.assertIn(".gcard-bg { fill: var(--sunken); }", page)
        self.assertIn("#graph-overlay .gcard-bg { fill: var(--bg); }", page)

    def test_a_long_chain_wraps_onto_rows_and_fits_the_card(self):
        _, boxes, _, _, (w, h) = self.parse(graph_chain(10))
        rows = sorted({round(r[1]) for r in boxes.values()})
        self.assertGreater(len(rows), 1)
        self.assertLessEqual(w / h, 2.5 * 1.2)
        self.assertGreater(min(780.0 / w, 380.0 / h), 0.6)
        # the flow still reads left to right inside each row
        for i in range(9):
            a, b = boxes["n%d" % i], boxes["n%d" % (i + 1)]
            if abs(a[1] - b[1]) < 1:
                self.assertLess(a[0], b[0])

    def test_a_short_diagram_stays_on_one_row(self):
        _, boxes, _, _, _ = self.parse(graph_diamond())
        mid = {nid: r[0] + r[2] / 2 for nid, r in boxes.items()}
        self.assertAlmostEqual(mid["l"], mid["r"], delta=0.5)
        self.assertLess(boxes["in"][0] + boxes["in"][2], boxes["l"][0])
        self.assertLess(boxes["r"][0] + boxes["r"][2], boxes["out"][0])

    def test_an_edge_spanning_columns_gets_a_lane_of_its_own(self):
        # in -> out skips a column holding two boxes; it must pass between or
        # around them, never under either.
        _, boxes, paths, _, _ = self.parse(graph_diamond())
        for nid in ("l", "r"):
            self.assertFalse([p for p in paths[4] if self.inside(p, boxes[nid])], nid)

    def test_a_cycle_terminates_and_points_the_payload_way(self):
        block = graph_block("Cycle", [("a", "A", []), ("b", "B", []), ("c", "C", [])],
                            [("a", "b"), ("b", "c"), ("c", "a")])
        svg, boxes, paths, _, _ = self.parse(block)
        self.assertEqual(svg.count('marker-end="url(#gtip)"'), 2)
        self.assertEqual(svg.count('marker-start="url(#gtip)"'), 1)
        # the flipped edge c -> a is drawn from a, so its arrow (at the start) is at a
        start = paths[2][0]
        a = boxes["a"]
        self.assertAlmostEqual(start[0], a[0] + a[2], delta=1.0)
        self.assertTrue(a[1] <= start[1] <= a[1] + a[3])

    def test_the_same_payload_draws_the_same_picture(self):
        for make in self.FIXTURES:
            self.assertEqual(herald.render_graph(make()), herald.render_graph(make()))
        code = ("import sys, json, hashlib; sys.path.insert(0, %r); import herald; "
                "print(hashlib.sha1(herald.render_graph(json.loads(sys.argv[1])).encode()).hexdigest())"
                % SKILL)
        arg = json.dumps(graph_dense())
        seen = {subprocess.run([sys.executable, "-c", code, arg], capture_output=True, text=True,
                               env=dict(os.environ, PYTHONHASHSEED=seed), check=True).stdout
                for seed in ("1", "2", "3")}
        self.assertEqual(len(seen), 1, seen)

    def test_nothing_is_drawn_where_the_hint_sits(self):
        # The hint covers the bottom 28px and the left ~230px of the card's
        # 780 x 380 view; 36px and 240px are kept clear. At the scale the
        # drawing is fitted at, whatever is drawn over the hint's width must
        # end above that band.
        for make in self.FIXTURES + (graph_saved, graph_fan, graph_cycle, graph_tree15,
                                     graph_loose):
            block = make()
            _, boxes, paths, labels, (w, h) = self.parse(block)
            s = self.fit(w, h)
            ox, oy = (780.0 - w * s) / 2, (380.0 - h * s) / 2
            marks = [p for pts in paths for p in pts]
            marks += [(r[0], r[1] + r[3]) for r in labels + list(boxes.values())]
            over = [y for x, y in marks if ox + x * s < 240.0]
            if over:
                self.assertLessEqual(oy + max(over) * s, 380.0 - 36.0 + 0.1,
                                     "%s: lowest %.1f of %.1f" % (block["label"], max(over), h))

    def test_nothing_is_drawn_where_the_hint_sits_on_a_narrow_card(self):
        # A drawing fitted by height moves left as the card narrows, so its
        # bottom-left box can reach the hint; one fitted by width sits at the
        # left edge and shrinks with the card, so a box low in it can be in
        # the hint on cards in between and on neither end. Keep 8px clear at
        # every width.
        def pairs(n, rows):
            nodes = [("%s%d" % (c, i), "Box %s%d" % (c, i), ["row %d" % r for r in range(rows)])
                     for i in range(n) for c in "ab"]
            return graph_block("Pairs%d" % n, nodes, [("a%d" % i, "b%d" % i) for i in range(n)])

        for block in [pairs(8, 3)] + [pairs(n, 2) for n in (4, 5, 6)] + [graph_r243()]:
            _, boxes, paths, labels, (w, h) = self.parse(block)
            if block["label"] == "R243":
                # it fills the view exactly on a card between the two ends
                self.assertTrue(561 < w * 380.0 / h < 780, w * 380.0 / h)
            marks = [p for pts in paths for p in pts]
            marks += [(r[0], r[1] + r[3]) for r in labels + list(boxes.values())]
            for card in range(561, 781):
                s = min(card / w, 380.0 / h)
                ox, oy = (card - w * s) / 2, (380.0 - h * s) / 2
                over = [y for x, y in marks if ox + x * s < 240.0]
                if over:
                    self.assertLessEqual(oy + max(over) * s, 380.0 - 36.0 + 0.1,
                                         "%s at card %d" % (block["label"], card))

    def test_a_wrapped_edge_that_skips_a_row_does_not_hook_round_its_source(self):
        # Node 0 is alone in its column, the target is to its right but two
        # rows down: it leaves from the bottom, not out of the right side and
        # back under itself to the margin.
        block = graph_fanwrap()
        _, boxes, paths, _, _ = self.parse(block)
        k = [(e["from"], e["to"]) for e in block["edges"]].index(("n0", "n11"))
        src = boxes["n0"]
        self.assertAlmostEqual(paths[k][0][1], src[1] + src[3], delta=0.5)
        self.assertLess(paths[k][1][0], src[0] + src[2])
        self.assertGreater(paths[k][1][1], src[1] + src[3])

    def test_two_edges_never_run_down_one_line(self):
        # A top entry under a drop out of the box above, as Node 7's drop to
        # Node 8 over "jump 11"'s entry into Node 11, would join into one
        # line that wires Node 7 straight to Node 11. No two edges run down
        # within 6px of each other where both go.
        def downs(d):
            toks = re.findall(r"[MLCQ]|-?\d+(?:\.\d+)?", d)
            out, i, cmd, pen = [], 0, None, None
            while i < len(toks):
                if toks[i] in "MLCQ":
                    cmd, i = toks[i], i + 1
                    continue
                take = {"M": 2, "L": 2, "C": 6, "Q": 4}[cmd]
                end = (float(toks[i + take - 2]), float(toks[i + take - 1]))
                i += take
                if cmd == "L" and abs(end[0] - pen[0]) < 0.05:
                    out.append((end[0], min(pen[1], end[1]), max(pen[1], end[1])))
                pen = end
            return out

        for block in (graph_fanwrap(), graph_fanwrap(20, (5, 8, 11, 14, 17, 19)), graph_fwback()):
            svg = herald.render_graph(block)
            lines = [downs(d) for d in re.findall(r'<path class="gedge" d="([^"]+)"', svg)]
            self.assertEqual(len(lines), len(block["edges"]))
            for i, a in enumerate(lines):
                for j in range(i + 1, len(lines)):
                    for x1, top1, end1 in a:
                        for x2, top2, end2 in lines[j]:
                            self.assertFalse(abs(x1 - x2) < 6.0 and min(end1, end2) > max(top1, top2),
                                             "%s: edges %d and %d both run down x %.1f"
                                             % (block["label"], i, j, x1))

    def test_the_hint_band_is_kept_only_where_the_hint_is(self):
        # A narrow, tall drawing is centred well clear of the hint, so it
        # keeps the ordinary foot and the fit that goes with it.
        for make in (graph_fan, graph_tree15, graph_loose):
            block = make()
            _, boxes, paths, labels, (w, h) = self.parse(block)
            lowest = max([p[1] for pts in paths for p in pts]
                         + [r[1] + r[3] for r in labels + list(boxes.values())])
            self.assertAlmostEqual(h - lowest, 40.0, delta=0.1, msg=block["label"])

    def test_a_wrapped_edge_takes_a_short_way_round(self):
        # Down beside its source, along the channel, in just left of its
        # target: not out round the margins of the whole drawing.
        for make in (graph_before, graph_saved, graph_cycle, lambda: graph_chain(10)):
            block = make()
            _, boxes, paths, _, _ = self.parse(block)
            self.assertGreater(len({round(r[1]) for r in boxes.values()}), 1, block["label"])
            for e, pts in zip(block["edges"], paths):
                a, b = boxes[e["from"]], boxes[e["to"]]
                apart = math.hypot(a[0] + a[2] / 2 - b[0] - b[2] / 2, a[1] + a[3] / 2 - b[1] - b[3] / 2)
                length = sum(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(pts, pts[1:]))
                self.assertLessEqual(length / apart, 2.5, "%s: %s->%s goes %.2fx as far as its ends are"
                                     % (block["label"], e["from"], e["to"], length / apart))

    def test_a_wrapped_edge_under_or_left_of_its_source_drops_straight_down(self):
        # Not out of the right side and back round the source in a U: out of
        # its bottom into the channel, and into the top of a target with no
        # box above it.
        def ends(block, a, b):
            _, boxes, paths, _, _ = self.parse(block)
            k = [(e["from"], e["to"]) for e in block["edges"]].index((a, b))
            return boxes[a], boxes[b], paths[k]

        for block, a, b in ((graph_saved(), "scripts", "card"), (graph_saved(), "timeline", "index")):
            src, dst, pts = ends(block, a, b)
            self.assertAlmostEqual(pts[0][1], src[1] + src[3], delta=0.5)
            self.assertAlmostEqual(pts[-1][1], dst[1], delta=0.5)
            # one straight drop, as long as the space between the boxes
            self.assertLess(max(p[0] for p in pts) - min(p[0] for p in pts), 1.0, (a, b))
            length = sum(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(pts, pts[1:]))
            self.assertAlmostEqual(length, dst[1] - src[1] - src[3], delta=1.0)
        for b in ("worker", "done"):
            src, dst, pts = ends(graph_before(), "reeve", b)
            self.assertAlmostEqual(pts[0][1], src[1] + src[3], delta=0.5, msg=b)
            self.assertTrue(src[0] < pts[0][0] < src[0] + src[2], b)
            self.assertLess(max(p[0] for p in pts), src[0] + src[2], b)

    def test_parallel_labelled_edges_stagger_their_labels(self):
        # Edges side by side between the same two boxes run 12px apart, less
        # than a label is tall: their labels have to stagger along the gap.
        for pairs, tags in (([("a", "b")] * 3 + [("b", "a")], ["one", "two", "three", "back"]),
                            ([("a", "b")] * 2 + [("b", "a")] * 2,
                             ["asks", "answers", "sends jobs", "reports back"])):
            block = graph_parallel(pairs, tags)
            rounds = []
            geometry = herald._graph_geometry

            def count(ctx, bands):
                if not ctx.get("draft"):
                    rounds.append(ctx.get("rounds", 0))
                return geometry(ctx, bands)

            with unittest.mock.patch.object(herald, "_graph_geometry", count):
                herald._graph_layout(block["nodes"], block["edges"])
            # the gap widens once, by enough room for all of them
            self.assertEqual(rounds, [0, 1], tags)
            _, boxes, _, labels, _ = self.parse(block)
            self.assertEqual(len(labels), 4)
            for i, x in enumerate(labels):
                for y in labels[i + 1:]:
                    self.assertFalse(self.overlap(x, y), "%s: %s and %s" % (tags, x, y))
                for r in boxes.values():
                    self.assertFalse(self.overlap(x, r), tags)

    def test_a_label_hides_no_other_line(self):
        # A label's halo hides whatever line runs under it, which then looks
        # broken. One spot in the dense fixture has no way out: two edges
        # meet the same box side by side.
        allowed = {"Before": 0, "Saved": 0, "Tree": 0, "Fan": 0, "Dense": 1}
        for make in (graph_before, graph_saved, graph_tree, graph_fan, graph_dense):
            block = make()
            _, _, paths, labels, _ = self.parse(block)
            self.assertEqual(len(labels), len(paths), block["label"])
            under = [(k, j) for k, lb in enumerate(labels) for j, pts in enumerate(paths)
                     if j != k and any(self.crosses(p, q, lb) for p, q in zip(pts, pts[1:]))]
            self.assertLessEqual(len(under), allowed[block["label"]], "%s: %s" % (block["label"], under))

    def test_a_big_dense_diagram_still_wraps(self):
        # On one row its 27 columns could never fit better than about 0.13.
        block = graph_web()
        _, boxes, paths, labels, (w, h) = self.parse(block)
        self.assertGreater(len({round(r[1]) for r in boxes.values()}), 1)
        self.assertGreater(self.fit(w, h), 0.18)
        for e, pts in zip(block["edges"], paths):
            for nid, r in boxes.items():
                if nid not in (e["from"], e["to"]):
                    self.assertFalse([p for p in pts if self.inside(p, r)], "%s->%s crosses %s"
                                     % (e["from"], e["to"], nid))

    def test_a_long_label_is_cut_short_and_keeps_its_text_on_hover(self):
        long = "a rather long edge label that keeps on going for a bit"
        nodes = [("a", "Alpha", ["one"]), ("b", "Beta", ["two"]), ("c", "Gamma", ["three"])]
        svg, _, _, labels, (w, h) = self.parse(graph_block("Long", nodes, [("a", "b"), ("b", "c"), ("a", "c")],
                                                          tag=long))
        self.assertEqual(svg.count("<title>%s</title>" % long), 3)
        shown = re.findall(r'<text class="gcard"[^>]*><title>[^<]*</title>([^<]*)</text>', svg)
        self.assertEqual(len(shown), 3)
        for text in shown:
            self.assertLessEqual(len(text), 28)
            self.assertTrue(text.endswith("\u2026") and long.startswith(text[:-1]), text)
        self.assertGreater(self.fit(w, h), 0.8)
        # A label that fits is drawn whole, with no tooltip.
        svg = herald.render_graph(graph_block("Fits", nodes, [("a", "b")], tag="x" * 28))
        self.assertIn(">%s</text>" % ("x" * 28), svg)
        self.assertNotIn("<title>", svg)
        self.assertNotIn("gfull", svg)

    def test_a_cut_label_reads_whole_with_a_tap_in_the_expanded_view(self):
        # No mouse, no tooltip: in the expanded view, the way to read a
        # diagram on a phone, a tap on a cut label shows it whole, on top of
        # the boxes.
        long = "a rather long edge label that keeps on going for a bit"
        nodes = [("a", "Alpha", ["one"]), ("b", "Beta", ["two"]), ("c", "Gamma", ["three"])]
        block = graph_block("Long", nodes, [("a", "b"), ("b", "c")], tag=long)
        svg, _, _, labels, (w, h) = self.parse(block)
        self.assertEqual(re.findall(r'<g class="gcut" data-cut="(\d+)">', svg), ["0", "1"])
        full = re.findall(r'<g class="gfull" data-cut="(\d+)"><rect class="gfull-bg" x="([\d.-]+)" '
                          r'y="[\d.-]+" width="([\d.-]+)"[^>]*/><text class="gfull-text"[^>]*>([^<]*)</text></g>',
                          svg)
        self.assertEqual([f[0] for f in full], ["0", "1"])
        for _, x, fw, text in full:
            self.assertEqual(text, long)
            self.assertGreaterEqual(float(x), 0.0)
            self.assertLessEqual(float(x) + float(fw), w)
        self.assertGreater(svg.index('class="gfull"'), svg.rindex('class="gnode"'))
        self.assertEqual(svg.count("<title>%s</title>" % long), 2)
        page = herald.build({"title": "T", "blocks": [block]})[0]
        self.assertIn(".gfull { display: none; }", page)
        self.assertIn("#graph-overlay .gfull.is-open { display: inline; }", page)
        self.assertIn("closest('.gcut')", page)

    def test_edges_without_labels_and_odd_payloads_still_draw(self):
        cases = [
            graph_block("One", [("a", "A", [])], []),
            graph_block("Loose", [(c, c.upper(), []) for c in "abcd"], []),
            graph_block("Self", [("a", "A", [])], [("a", "a")]),
            graph_block("Twice", [("a", "A", []), ("b", "B", [])], [("a", "b"), ("a", "b"), ("b", "a")]),
            graph_block("Dangling", [("a", "A", [])], [("a", "zz")]),
        ]
        for block in cases:
            svg, boxes, paths, _, (w, h) = self.parse(block)
            self.assertGreater(w, 0)
            self.assertGreater(h, 0)
            for r in boxes.values():
                self.assertTrue(0 <= r[0] and r[0] + r[2] <= w and 0 <= r[1] and r[1] + r[3] <= h)
        unlabelled = dict(graph_diamond(), edges=[{"from": "in", "to": "l"}])
        svg = herald.render_graph(unlabelled)
        self.assertNotIn("gcard", svg)


if __name__ == "__main__":
    unittest.main()
