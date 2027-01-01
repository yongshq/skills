# Herald: show the work as a page

A herald announces news to the court. This method does that for agent work:
agent output put in front of the user as one local HTML page in their browser,
instead of left in terminal scrollback.

The page is built from a fixed set of components by `herald.py`, so every page
looks the same. It is a plain file on disk: no server, no network, no CDN.
Rendering the same source again rewrites the page, and a tab already showing it
reloads itself within about two seconds. Pages from a Markdown file carry a
floating **timeline** of their dated sections.

## When to herald

Apply this when the user says "herald this", "herald it", "open the herald page
for this", "show me", "open that in the browser", or asks to see the plan,
status, log or a draft as a page. For several files at once ("herald these",
"herald this folder", "herald X's reports"), make a booklet (below).

Without being asked, two things earn a page:

1. **Drafts.** Text the user will send or paste somewhere else (a message, an
   email, a ticket comment, a reply to a client), where they are the last check.
2. **Working detail they need to read properly.** The plan for the task in
   hand, an investigation writeup, findings, options weighed against each
   other. Anything with real structure that the terminal flattens.

What does not earn one: ordinary answers, short explanations, code changes, a
status line, a single sentence. A page the user has to switch to is worse than
a paragraph already in front of them. Rough line: one short draft, or under a
screen of prose, stays in the terminal.

## A dev server for the user to test

When you run a project's dev server and the user wants to try it ("open the
dev server", "show me the app in the browser", "open it in a tab group"),
open it with herald, always, never with a bare `open`, `xdg-open` or `start`
(those land in the system default browser, which may not be the one the user
develops in):

```sh
python3 <skill folder>/herald.py --open-url http://localhost:5173/#/ledger --group Chamberlain
```

- It opens in the herald browser (the same choice as pages, below), never the
  system default: if that browser cannot open it, it fails and says so.
- One tab per dev server. For a local dev server's URL (the hosts listed
  below), with or without `--group`, when the herald browser is the debug one
  and its port answers, a tab already open on the same origin (scheme, host
  and port; any path, query or hash) is reused: brought forward and, when it
  shows another URL, sent to the one asked for (marker included). Among
  several such tabs, one on that very URL comes first, then one carrying the
  same `herald-group` name, then any. No second tab opens, and herald prints
  that it reused the tab and the URL it had before (with `--group`, then the
  same extension line as for a new tab). `localhost` and `127.0.0.1` are
  different origins. So to show another screen of an app already open, run
  `--open-url` with that screen's URL: never open one tab per screen. Any
  other host is never reused: its URL opens a new tab, so a tab the user has
  open on, say, a code host is never sent elsewhere. When no tab is on that
  origin, the port does not answer, or the navigation fails, a new tab opens
  as before. A page holding a "Leave site?" dialog may hold up the navigation
  past its timeout, and then herald opens a new tab. Under WSL NAT networking
  herald cannot reach the port to navigate, so a tab on another URL is never
  sent there and a new tab always opens.
- `--group NAME` names the tab group, usually the project ("Chamberlain"). The
  tab group extension puts the tab in that group, one group per name with its
  own fixed colour, and a tab just opened on an origin the group already shows
  is closed: the tab already there is brought forward and sent to the new
  tab's route. Tabs you open from the app's page (Cmd/middle-click,
  `window.open`) are kept, as is a tab you navigated; a tab with no opener
  (herald's own, a bookmark, a closed tab reopened outside the group) on a
  server the group already shows is merged into the open tab; a closed tab
  reopened into its group is kept. A group with that
  name that already exists is always used, in whatever window it is, and that
  window comes to the front. A new
  group is made in the user's most recently focused normal window, never the
  herald pages window, or in a new window when there is no other. Right after
  the extension is reloaded it has no focus order yet, and then picks the
  window whose tabs were used last.
- The name rides on the URL as a `herald-group=NAME` query parameter, placed
  before the hash, so a hash route like `#/ledger` keeps working. It stays in
  the address bar; the app and its dev server ignore it.
- Only local servers are grouped: `localhost`, `127.0.0.1`, `[::1]`,
  `*.localhost` and `*.test`. Any other host opens ungrouped, with no
  parameter added.
- Without the extension, or with an installed copy older than this one
  (versions compare as numbers), the tab still opens, ungrouped, and herald
  prints one line saying how to install it or, if it is loaded already, to
  press its reload icon on the browser's extensions page (`edge://extensions`
  for Edge, `brave://extensions` for Brave, `chrome://extensions` otherwise).
  Pass that on; installing and reloading it are the user's steps.

It prints the URL it opened, then, when the installed extension is current,
one line: `opened in <browser>, tab group '<name>' requested (a current copy
of the extension installed, loaded copy unconfirmed: if not reloaded since
installing, press its reload icon on <extensions page>)`. Nothing herald can
read says which version the browser has loaded, so relay it as requested,
never as done. With no current copy it prints `opened in <browser>; grouping
into '<name>' not confirmed` and the install line.

## Never hand-write the page

Do not write, edit or patch herald HTML, and do not style anything inline. The
renderer owns every visual decision. If something looks wrong, change the
source, not the output; the next render overwrites the page anyway. If a
component is missing, write it as plain prose and say so.

## Two kinds of source

- **A Markdown file** (preferred). The page is a view of the file, so the work
  lives in one place. It gets the timeline, the facts card, the Waiting on you
  card, draft cards and everything below.
- **A JSON payload**: a list of blocks, for a quick one-off page (a set of
  drafts, a comparison). No timeline. Schema further down.

### Which Markdown file

1. If the work already lives in a Markdown file (a plan, a status note, a log,
   a file the user pointed at), herald that file.
2. If the user names a file, use it.
3. Otherwise create one at `~/.herald/notes/<kebab-topic>.md` and keep using it
   for the same topic.

Update the file in place each time. The page is keyed to the file's absolute
path, so one file is one page and one tab; a copy under a new name is a new
page and a new tab.

### Several files: a booklet

When the user wants several files at once ("herald these", "herald this
folder", "herald X's reports"), pass every file, or the folder, in one run. You
pick the files: the ones named, or the ones that answer the request. The result
is a **booklet**: a page of each file, every one with a **sidebar** on the left
listing the whole booklet, like the navigation of a documentation site. The
booklet opens as one tab on its own page, which shows the newest file. A tab
already open on that page never turns into another file under the reader:
when another file becomes the newest, the tab moves to the booklet's page of
the file it was showing, at the same place, its sidebar in the new order. If
that file has left the booklet, the tab reloads as the booklet's own page
instead, and a tab on the departed file's page goes there too.

- the sidebar has the booklet's title at the top, then one link per file,
  **newest first**: its title, its date beneath, its first line of prose as the
  link's tooltip. The file on the page is highlighted;
- the date is a date in its `# ` heading, else its newest dated section (a
  living file's latest entry, whichever way its sections run), else a `date:`
  in its frontmatter, else the file's modified time (shown fainter);
- the title is its `# ` heading, else a `title:` in its frontmatter, else its
  file name;
- the summary is its first line of prose: not a heading, list, table, quote,
  picture, code or block-level HTML line (`<details>`, `<div>`, a closing tag,
  a comment); a prose line that opens with an inline tag (`<b>Status:</b>
  shipped`) is prose, its tags dropped;
- each link opens that file's page in this booklet, and a link from one file
  to another in the booklet (`./x.md`, `../y/report.md`, an absolute path)
  goes to that file's page in this booklet, not the raw Markdown. A link to a
  Markdown file outside the booklet stays as it is;
- on a wide window the sidebar is a column of its own that scrolls by itself,
  with the timeline's rail on the right of the page; on a narrow one (under
  about 900px) it folds into a **Contents** toggle above the header, closed,
  naming the file on the page.

A folder takes the `.md` files directly in it; `--recursive` takes its
subfolders' too. `--title` names the booklet, at the top of its sidebar
(default: the folder's name). The booklet's own page is keyed to the folder,
or to the set of files, so herald the same set again and the same tab
refreshes. A tab the reader moved onto another of the booklet's pages still
counts as the booklet's tab: `--open` brings it forward instead of opening
another.

Each booklet has its own page of each file: the page a lone render of that
file gives, plus the sidebar and the links within this booklet. So a file in
two booklets has two pages, and each one's sidebar lists its own booklet. A
lone render of the file (`herald.py x.md`) still writes its own page, exactly
as ever, and also refreshes that file's page in every booklet that holds it,
and its entry in every page's sidebar there (re-rendering the booklet's other
pages from their files when its title, date, summary or place changed), so an
open booklet tab stays current; it never adds a file to a booklet or drops
one. Another file whose dated sections are out of order keeps its page there
as it was, with a note on stderr, as its own render would refuse it. When no
tab shows the lone page but a booklet tab is on that file's page there (never
the booklet's own page, which may show another file), `--open` brings
that tab forward instead of opening a second one; a render that names its
own page with `--out` or `--channel` opens that page instead.
Herald keeps which files each booklet holds under `~/.herald`, never beside the
files. A folder's file that is not UTF-8 is skipped with a note; a file named
outright that is not UTF-8 is refused. One file on its own is never a booklet.

## Run it

The renderer is `herald.py` in the folder that holds this file (the skill
folder). It needs Python 3.9 or newer and nothing else.

```
python3 <skill folder>/herald.py <file.md>            # render a Markdown file
python3 <skill folder>/herald.py <file.md> --open     # and show it
python3 <skill folder>/herald.py a.md b.md c.md --open           # a booklet
python3 <skill folder>/herald.py <folder> --title "Reports" --open  # a folder's booklet
python3 <skill folder>/herald.py payload.json --open  # a JSON payload
```

It prints the page's path (a booklet's own page, then each file's page),
then one line saying what happened, and, when the file is also in a booklet,
`also refreshed its page in booklet '<name>'` for each:

- `written, not opened`: the page exists; nothing was shown.
- `updated in place; the open tab refreshes within ~2s`: a tab is showing it.
- `opened in <browser>`: a new tab was opened.
- `tab already open ... brought it forward`: the debug browser already had a
  tab for this page, so it was brought to the front instead of opened again.

Then tell the user, in one line, what is on the page and what changed. Do not
also paste the content into the terminal: that defeats the point of the page.

### Never open a browser the user did not ask for

The script does not launch a browser unless you pass `--open`.

- **The user asked to see it** in the message you are answering ("herald
  this", "herald it", "open the herald page for this", "the herald html
  page" or "herald artifact" for something, "show me", "open it in the
  browser"): pass `--open`. "Herald this" always means render and open.
- **You decided a page was worth building** on your own: no `--open`. Write it,
  give the path in one line, and let them open it.
- **A page already open**: no flag needed; it reloads itself.

When in doubt, leave it closed. An unopened page costs nothing; a window
stealing focus mid-thought does.

### Flags

| Situation | Flag |
|---|---|
| Revising a page whose tab is open | none; it hot-reloads |
| First render, and the user asked to see it | `--open` |
| The user closed the tab and wants it back | `--force-open` |
| A page that should live at a path of its own | `--out PATH` |
| A file whose name does not end in `.md` | `--from FILE` |
| A booklet's title, atop its sidebar | `--title T` |
| A folder's booklet, its subfolders included | `--recursive` |
| Two pages from one session at once (JSON only) | `--channel <name>` |
| Migrating an old JSON page into Markdown | `--extract PAGE` |
| Which browser opens pages, and why | `--which-browser` |
| Copy the tab group extension for loading | `--install-extension` |
| A dev server for the user to test, in a tab group | `--open-url URL --group NAME` |

A Markdown page's channel is derived from the file's path; a JSON page's
channel is the agent session (from `CLAUDE_CODE_SESSION_ID`, else `session`),
so parallel sessions never overwrite each other. Revise, do not republish: a
change to an open page is a re-render of the same source, said in one line.

`--out PATH` writes the page there instead and behaves the same way otherwise;
its version marker, state and assets go in a hidden `.herald/` folder beside it.
Pass it from the very first render, or the user gets two pages of one thing.

### Which browser, and the tab check

On macOS a page opens in `Microsoft Edge Dev` when
`Microsoft Edge Dev.app` is in `/Applications` or `~/Applications`, else
`Microsoft Edge`, else the system default. The app is named on every
open, so the system default browser is never changed. The URL goes to the app
by AppleScript `open location`, through `osascript`, never `open -a`: that
drops the `#herald` of a file URL, and the extension then leaves the tab
ungrouped. The same script then `activate`s the app, so the browser comes to
the front with or without the extension. The system default (only when the
chosen app fails or none is installed) gets the same `open location`, told by
the bundle id LaunchServices records for https; plain `open` is the last
resort, and it loses the marker. The browser comes from, first match wins:
the `HERALD_BROWSER` environment variable (a one-off override); a reeve
household's browser pick, if one is recorded,
`$REEVE_HOME/config/browser-chrome` (default `~/.reeve`), one absolute
executable path, opened as the `.app` that holds it, symlinks followed (off
macOS, as the browser command; under WSL only a Windows `.exe` pick, a Linux
one is warned about and skipped); `{"browser": "<app>"}` in
`~/.herald/config.json`, for a machine with no pick; then Edge Dev and Edge.
herald and the household share one choice: with a pick recorded, a
`config.json` naming another browser is warned about and ignored, and the
pick is changed with `reeve-browser choose <name>`. A pick that cannot be
used is warned about and skipped, never a failed render. `--which-browser`
says which source won.

`Microsoft Edge Dev` is the user's development browser, and herald uses it on
its debug profile only, never its everyday one (unless `HERALD_BROWSER` names
an app, which keeps the plain `open location` above). `open location` cannot
pick a profile: with no Edge Dev running it would start the everyday one,
where agents cannot see the tab. So every open first runs the user's launcher
`edge-debug` (on `PATH`, else `~/.local/bin`), port up or not. It starts Edge
Dev on `~/.edge-debug-profile` (`EDGE_DEBUG_PROFILE`, passed to it as set;
herald's own `ps` check normalises the trailing slash and `~`) with the port
open and waits for it, does nothing when its own
instance is already up, and refuses when another browser holds the port, so a
page never lands in a stray browser on 9222. The page then goes
in through that port as a new tab (`PUT /json/new`), its `#herald` or
`?herald-group=` marker intact, so the extension still groups it. An
everyday-profile Edge Dev that is already running is never quit and never
opened into; the `opened in` line names it as left alone. Only a windowed Edge
Dev with no `--user-data-dir`, or Edge Dev's default
`~/Library/Application Support/Microsoft Edge Dev`, counts as that: a
`--headless` one, or one on any other folder (the reeve's browser under
`$REEVE_HOME`, a profile started by hand), is not named. If `edge-debug` is
missing or fails, or the port refuses the tab, herald stops with the reason
and opens nothing: never a plain Edge Dev launch, never another browser. Say
that reason to the user; do not work around it with a bare `open`.

On WSL the page opens in Windows Chrome, into the debug profile
(`HERALD_PROFILE_DIR`, else `%USERPROFILE%\ChromeDebug`) when the debug Chrome
is listening on its port, so agents can see it. A Windows browser other than
`chrome.exe` (a pick, config.json or HERALD_BROWSER) opens without the debug
profile, so agents watching the debug port do not see it. After a Linux-side
pick is skipped, herald opens no Linux browser: only a config.json `.exe` or
Windows Chrome, else `--open` uses `wslview`, else the Windows default
browser (`cmd.exe /c start`), else opens nothing and prints how to fix it,
never `xdg-open`; `--open-url` opens nothing. The `wslview` and `cmd.exe`
openers get a bare path, so the tab has no `#herald` and is not grouped. On
plain Linux, Chrome or Chromium, else `xdg-open`.

Before opening, `--open` asks the debug browser for its tabs through its
DevTools HTTP endpoint, `http://127.0.0.1:<port>/json/list` (port
`HERALD_DEBUG_PORT`, default 9222 on macOS, 9223 under WSL). If the page is
already open there, that tab is brought forward and nothing new opens (with
the debug Edge Dev, only after `edge-debug` accepts the browser on the port;
if it refuses, herald stops with the reason and brings nothing forward); if it
is not, the page opens (and it says the tab was closed when the state file
thought otherwise). With the debug Edge Dev above, a port that does not answer
means that browser is not running, so the tab is gone: herald runs `edge-debug`,
opens the page again and corrects the state file, saying so. On every other
route (`HERALD_BROWSER`, plain Edge, the system default, WSL, Linux), and when
the port answers but too slowly to list its tabs, the state file is trusted:
if it says a tab is open, nothing opens, and it says so. Trusting it can be
wrong one way only: if the user closed the tab, nothing appears. Believe them
over the state file and use `--force-open`.

### The tab group extension (optional, the user's step)

Browsers have no command line flag for tab groups; only an extension can make
one. `extension/` is a small Chromium extension (Edge and Chrome alike) that
moves every page opened with the `#herald` marker into one window, in one tab
group titled "Herald Artifacts", and closes a duplicate tab of the same page.
It also puts each dev server opened with `--open-url URL --group NAME` into a
group titled NAME (see above for which window). Without it, pages
and dev servers open as ordinary tabs. Loading it is the user's step; never
drive their browser.

1. `python3 <skill folder>/herald.py --install-extension` copies it to
   `~/.herald/extension` (on WSL, `%LOCALAPPDATA%\herald\extension`) and prints
   the folder.
2. Open `edge://extensions` (`chrome://extensions` in Chrome,
   `brave://extensions` in Brave) and turn on **Developer mode**.
3. **Load unpacked**, and pick the folder from step 1.
4. In the extension's **Details**, turn on **Allow access to file URLs**.

After a change to `extension/`, rerun step 1 and press the extension's reload
icon. Dev server groups need version 1.4.4 or later (1.4.0 adds the window
choice and the `storage` permission for it, 1.4.1 the choice right after a
reload, 1.4.2 one tab per dev server origin, 1.4.3 keeping tabs the user
opened from the page, 1.4.4 also on the very same route); `--open-url --group` says so
when the installed copy is older,
comparing versions as numbers.

### What a reload does to the user's edits

Draft boxes are editable, and an edit is never discarded: if any draft has
been changed, a new version shows a **Reload** prompt in the corner instead of
reloading under the user. With nothing edited it reloads silently and keeps
the scroll position. Edits live only in that tab; nothing is written back to
disk, so if you need the final wording, ask the user to paste it back.

### Where pages live

Everything is under `~/.herald` (`HERALD_HOME` moves it): pages in
`~/.herald/pages/<channel>.html`, beside a `.ver.js` version marker, a
`.state.json` and an `.assets/` folder of copied images and videos; a booklet's
own page is `~/.herald/pages/book-<name>-<hash>.html`, its pages of each
file `book-<name>-<hash>--<file>-<hash>.html`, and which files it holds
`book-<name>-<hash>.book.json`. Nothing is written
beside the source files. A page not
rewritten for 14 days is deleted whole, checked on every render; a booklet's
pages live and go together, with its `.book.json` record, which every render
of the booklet or of a file in it rewrites, so no sidebar ever points at a
page already gone.
`~/.herald/config.json` holds the browser choice for a machine with no reeve
pick.

## Writing the Markdown

Plain Markdown works. These conventions map onto the components:

| In the file | On the page |
|---|---|
| `# Garden shed rebuild` | The page title. Without one, a frontmatter `title:`, else the file name. YAML frontmatter is otherwise dropped. |
| Leading `**Key:** value` lines, before anything else | A facts card. A `**Status:**` that opens with `READY`, `BLOCKED` or `WAITING` becomes a banner across its top: green, red, grey. |
| `## Waiting on you`, right after the facts | A card under the facts, off the timeline: the user's own manual steps, numbered, the first one not `[done]` marked now. |
| `## 2026-10-05 Ordered the timber`, or `## Ordered the timber 2026-10-05 (agent)` | A **dated section**: it gets an anchor and a timeline entry. The date may come first or after the event. |
| `## 2026-10-05 14:10 Framed the walls` | A dated section with its time, shown as written. |
| `## Detail`, or any heading that names no day | An ordinary section, no timeline entry. |
| ```` ```draft label="To the supplier" meta="Email" note="One line on intent" ```` ... ```` ``` ```` | An editable draft card with Copy. The body is literal text, exactly as it will be sent. |
| `gate="After steps 1-2"` on a draft fence | A "Do first" banner on the draft card, linking back to Waiting on you, and its Copy marked gated. |
| ```` ```sent label="To the supplier" meta="Email" ```` ... ```` ``` ```` | A read-only record of a message already sent, with a Sent badge. Turn a `draft` fence into `sent` once it has gone out. |
| ```` ```stats ```` with lines `14 of 20 \| boards cut \| 70 percent` | Stat tiles: value, label, optional note. |
| ```` ```compare ```` with two lines `shots/before.png \| Before: old header` | Before and after, side by side (stacked on a phone). Captions default to Before and After. |
| `![Alt text](shots/after.png)` | An image. A video file the same way, `![Demo](clip.mp4)`, shows as a player. |
| ```` ```text ```` or a bare fence | Prose, boxed with its own Copy, wrapped in the draft font. |
| Any other fence | Code, boxed, with its own Copy. |
| `<!-- ... -->` | Dropped (guidance for the writer). |

Images and videos: paths are relative to the Markdown file's folder (absolute
paths and `~/` work too). Local images and videos (png, jpg, jpeg, gif, webp,
avif, svg, mp4, webm, mov) are copied beside the page, so it shows them from
anywhere; a changed file is copied again and the open tab reloads. Any other
local file is never copied and shows as a short note; a missing one says so.
`http` and `https` images and videos are never loaded: each shows as a link,
its alt text then the URL, so the page makes no network request.

Links become anchors only for `http`, `https`, `mailto`, `#section`, and paths
starting `/`, `./` or `../`. Anything else, and any image with another scheme
(`data:`, `file:`, `javascript:`), shows as plain text. Raw HTML is shown as
text, never rendered.

Other supported Markdown: `###` and deeper headings, paragraphs, nested lists,
GFM pipe tables, blockquotes, horizontal rules, inline `code`, **bold**,
*italic*, ~~strike~~. Anything else renders as literal text.

### The timeline

Every `##` heading that names a day (the first valid ISO date in it; a date
after "since" does not count) is a dated section. The timeline lists them in
date order, page order within a day, each day's date written once with the
newest day saying how long ago it was; hovering an entry shows its full label,
weekday and age, and hovering a date shows the full date with any times. The
section being read is marked. Clicking an entry scrolls there and briefly
highlights it. On a wide window it is a rail beside the page; narrower, a
sticky bar under the header that expands on click.

The entry is the heading without its date, the separator that joined it, or a
closing "(agent)": `## Round 3 - 2026-09-29: retry` reads "Round 3: retry".

Keep dated sections in one direction: oldest first, newest last (append new
ones at the end), or newest first throughout. A file that mixes them is
refused with the headings named, and nothing is written; move the sections
into order and render again. `--force` renders as is, with the warning; it is
for the user, never for an agent. Undated sections are not checked.

Add a dated section whenever something meaningful happens, using the current
local date (and time, if it helps).

### Waiting on you

Only the manual work the user must do before a draft can go out: a change in
some admin screen, a DNS edit, a query to run. Sending a draft and waiting on
someone else are not steps: the drafts say what goes out, and a `WAITING`
Status says who it waits on. Omit the section when nothing manual is owed.
One ordered list, in the order to do it, each item opening with its tag:

```markdown
## Waiting on you
1. [you] Site settings: switch the theme back, save.
2. [you] Run the two backfill calls (detail in the 09:12 section).
3. [done] Root cause found, kept for context.
```

`[you]` is a step the user owes (amber; an untagged step reads as `[you]`),
`[done]` is finished (green, struck through). Lines indented under an item
stay with it. Give a draft that depends on these steps a matching `gate`.
A `[send]` or `[wait: <who>]` step is left out of the card.

### A ticket key in the title

If the title names a ticket key (`# ABC-123 Fix the login`) and
`HERALD_TICKET_URL` is set (for example `https://example.atlassian.net/browse/`),
the key links to the ticket, with a copy button. Without it, nothing is linked.

## The JSON payload

Top level: `title`, `subtitle` (one line of context), `blocks` (rendered top
to bottom). Only `blocks` is required; a bare list is taken as the blocks. For
anything longer than a few lines, build it with a script and a JSON library
rather than by hand. Relative image paths read from the JSON file's folder.

| `type` | Keys | Renders |
|---|---|---|
| `draft` (the default) | `label`, `meta`, `note`, `gate`, `body` | An editable box with Copy. `body` is literal text, no Markdown. One recipient per block, in send order. |
| `doc` | `body` (Markdown), `label`, `meta`, `copyable` | Prose; a card with a label, flowing text without one. |
| `steps` | `items` of `{title, detail, status}` or strings, `label` | The plan. `status`: `done`, `now`, `blocked`, `skip`, `next`. |
| `facts` | `items` of `["Key", "value"]` or `{key, value}`, `label` | A key/value card; values take inline Markdown. |
| `stats` | `items` of `[value, label, note]` or `{value, label, note}`, `label` | Stat tiles. |
| `compare` | `items` of `[src, caption]` or `{src, caption}`, `label` | Before and after. |
| `image`, `video`, `media` | `src`, `caption`, `alt`, `label` | One image or video with its caption. |
| `graph` | `nodes` of `{id, title, rows, group}`, `edges` of `{from, to, card, label}`, `label` | A pannable diagram; layout is computed, never give coordinates. Edges route around boxes, labels sit on their edge (a long one is cut short, its full text on hover or on a tap in the expanded view), and a diagram too wide for the card wraps onto rows. |
| `note` | `body` | A muted aside. |

A plan page reads well as `facts` for the context, an unlabelled `doc` for what
and why, `steps` for the plan, and a closing `doc` for the decisions made on
the user's behalf and what still needs their answer.

`--extract PAGE` prints best-effort Markdown recovered from a page rendered
from JSON, to move it into a Markdown file (and so get the timeline). It
writes nothing; review the result and merge it by hand.

## Do not

- Do not write a new Markdown file per update; update the same one.
- Do not put secrets or credentials in the source; pages sit under `~/.herald`.
- Do not publish the page anywhere. Herald is local only.
- Do not use em dashes or en dashes in page text if the user's rules forbid
  them in your writing; page text is your writing too.

## Extending it

Blocks dispatch on `type` through `RENDERERS` in `herald.py`: write a
`render_<type>` function, register it, add its CSS, and document it here. A
heavy component's CSS and JS reach only the pages that use it (`GRAPH_CSS`,
`MEDIA_CSS`, `TIMELINE_CSS` are the precedents). `markdown.py` is a small,
dependency-free Markdown subset that escapes its input before parsing; extend
it there rather than reaching for a library, since the page must render with no
network. Hot reload loads a sibling `.ver.js` as a script every 1.5 seconds
(a `file://` page may load a script beside it but may not `fetch` it), and the
version is a digest of the rendered page. Tests: `python3 -m unittest discover
-s <skill folder>/tests`.
