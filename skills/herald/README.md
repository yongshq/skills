# herald

Markdown in, one consistent HTML page out, shown in the browser. The agent keeps
a markdown file up to date (plan, status, log, drafts); `herald.py` turns it into
a page built from a fixed set of components, with a floating timeline of the
file's dated sections. Rendering the same file again rewrites the page and the
tab already showing it reloads itself, keeping its scroll position, instead of
a new tab opening. A JSON block list works too, for quick one-off pages.

## Files

- **`herald.md`**: the portable method. Pure markdown, no vendor syntax. This is
  the source of truth for when and how to herald.
- **`SKILL.md`**: thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`herald.py`**: the renderer and the browser opener. Python 3.9 or newer,
  standard library only, no install step.
- **`markdown.py`**: the small, dependency-free markdown subset it renders.
- **`extract.py`**: `--extract`, recovers markdown from an old JSON page.
- **`extension/`**: the optional tab group extension (Chromium MV3, so Edge
  and Chrome alike).
- **`tests/`**: `unittest` suite, plus a node trace of the extension.

## Commands

```sh
python3 skills/herald/herald.py notes.md [--open | --force-open] [--out PATH] [--force]
python3 skills/herald/herald.py a.md b.md ... [--title T] [--open | --force-open] [--force]
python3 skills/herald/herald.py FOLDER [--recursive] [--title T] [--open | --force-open] [--force]
python3 skills/herald/herald.py payload.json [--open] [--channel NAME] [--out PATH]
python3 skills/herald/herald.py --which-browser
python3 skills/herald/herald.py --install-extension [PATH]
python3 skills/herald/herald.py --open-url URL [--group NAME]
python3 skills/herald/herald.py --extract PAGE.html
```

Environment:

| Variable | Default | Meaning |
|----------|---------|---------|
| `HERALD_HOME` | `~/.herald` | Where pages (`pages/`), `config.json` and the extension copy live. |
| `HERALD_BROWSER` | see below | macOS: the app to open pages with (an AppleScript `open location`). Elsewhere: a browser command. |
| `HERALD_DEBUG_PORT` | `9222` on macOS, `9223` under WSL | DevTools port of the debug browser, asked for its tabs before opening; on macOS with Edge Dev, also the port `edge-debug` is told to open and the one every page goes in through. |
| `EDGE_DEBUG_PROFILE` | `~/.edge-debug-profile` | macOS with Edge Dev: the debug profile folder, the only one herald uses. |
| `REEVE_HOME` | `~/.reeve` | Where a reeve household keeps its browser pick (`config/browser-chrome`), followed ahead of herald's `config.json`. |
| `HERALD_PROFILE_DIR` | `%USERPROFILE%\ChromeDebug` | WSL only: the debug Chrome's profile folder. |
| `HERALD_TICKET_URL` | unset | Browse URL a ticket key in a page title is appended to, e.g. `https://example.atlassian.net/browse/`. Unset: no link. |

Browser choice on macOS, first match wins:

1. `HERALD_BROWSER`, a one-off override for a run.
2. A reeve household's browser pick, if one is recorded:
   `$REEVE_HOME/config/browser-chrome` (default `~/.reeve`), one line holding
   the browser's absolute executable path. The `.app` bundle that holds the
   path (symlinks followed) is opened by name. No file is normal; a file that
   cannot be read, is empty, or names a path that is not absolute, not there,
   or not inside a `.app` is warned about and ignored. Change it with
   `reeve-browser choose <name>`.
3. `"browser"` in `$HERALD_HOME/config.json`, for example
   `{"browser": "Microsoft Edge Dev"}`, for a machine with no reeve pick. When
   a pick exists it wins, and a `config.json` naming a different browser is
   warned about (both named) and ignored, so herald and the household never
   disagree. A file that is not valid JSON is warned about and ignored.
4. `Microsoft Edge Dev` when `Microsoft Edge Dev.app` is in `/Applications` or
   `~/Applications`, else `Microsoft Edge`, else the system default (below).

The app is named on every open, so the system default browser is never
changed. The URL goes to the app by AppleScript (`osascript`, `tell application
"<app>"` to `open location "<url>"` and then `activate`), which launches the
app when it is not running and brings it to the front. Not `open -a`: it
hands a file URL over as a plain file and drops its
`#herald`, so the extension never groups the tab. If opening in the chosen
app fails (or none is installed), the page opens in the system default, told
by bundle id the same way (`tell application id "<id>" to open location`,
the id read from LaunchServices' https handler) so `#herald` survives; plain
`open <url>` is the last resort, when no default is recorded or it refuses,
and then a file URL loses its marker and the tab opens ungrouped.

`Microsoft Edge Dev` (picked by step 2, 3 or 4, not by `HERALD_BROWSER`) is the
exception: it is used on its debug profile only, never its everyday one, and
never by `open location`, which cannot pick a profile. Every open first runs
the user's `edge-debug` launcher (on `PATH`, else `~/.local/bin/edge-debug`),
port up or not: it starts Edge Dev on `EDGE_DEBUG_PROFILE` (default
`~/.edge-debug-profile`) with the DevTools port open and waits for it, does
nothing when its own instance is already up, and exits 1 when another browser
holds the port. herald passes it `EDGE_DEBUG_PORT` set to its own port and
`EDGE_DEBUG_PROFILE` as you set it (unset stays unset, so `edge-debug`'s own
default applies). In `ps`, herald compares each `--user-data-dir` with that
profile normalised (`~` expanded, absolute, no trailing slash), so
`/x/profile/` and `/x/profile` are the same folder. Only after `edge-debug`
succeeds does
the URL go in through that port as a new tab (`PUT
/json/new?<url>`, the URL percent-encoded whole, so `#herald` and
`?herald-group=` arrive intact and the extension groups the tab), and the tab
is brought forward. An everyday-profile Edge Dev that is running is left alone
(never quit, never opened into) and the `opened in` line says so. If
`edge-debug` is missing or fails, or the port refuses the tab, herald stops
with the reason: no plain Edge Dev launch and no other browser. When a page's
saved state says its tab is open but the debug port does not answer, the debug
Edge Dev has quit and the tab with it, so `--open` runs `edge-debug`, opens the
page again and corrects the state, instead of trusting it as other routes do.

Under WSL, pages open in Windows Chrome, in the debug profile when the
debug Chrome is listening. Off macOS the same order holds, and a reeve
household's browser pick is used as the browser command. Under WSL only a
Windows `.exe` pick is followed: a Linux-side pick is warned about and
skipped, and herald then opens no Linux browser at all. Pages keep opening
in Windows, in a config.json `.exe` or Windows Chrome; with neither,
`--open` and render use `wslview`, else the Windows default browser
(`cmd.exe /c start`), else open nothing and print how to fix it (install
wslu, or pick a Windows `.exe`), never `xdg-open`; `--open-url` opens
nothing. The `wslview` and `cmd.exe` openers get a bare path, so the tab has no
`#herald` and is not grouped. A Windows browser other than `chrome.exe` (a
pick, config.json or HERALD_BROWSER) opens without the debug profile, so
agents watching the debug port do not see it. `--which-browser` prints the
choice and why, and whether the debug port answers.

## How it works

- **Pages.** A markdown file's page is `~/.herald/pages/md-<name>-<hash>.html`,
  the hash taken from the file's absolute path, so one file is one page and one
  tab. A JSON page goes to the agent session's channel. All CSS and JS are
  inline. Local images and videos are copied into `<page>.assets/` beside it
  (only by extension: png jpg jpeg gif webp avif svg mp4 webm mov), again only
  when they change; anything else is never copied. Pages untouched for 14 days
  are pruned on every render. Web images are shown as links, never loaded.
- **Booklets.** Several Markdown files, or a folder of them (`--recursive` for
  its subfolders), render as a booklet keyed by the folder or the sorted set
  of absolute paths. Each file renders to a page of its own in this booklet,
  `book-<name>-<hash>--<file>-<hash>.html`: its lone page plus a left sidebar,
  docs-site style, with links between files in the set pointing at this
  booklet's pages. The sidebar has the booklet's title, then one link per
  file, newest first: title, with the date beneath (a date in the `# `
  heading, else the newest dated section, else frontmatter `date:`, else
  mtime), and the first line of prose as its tooltip (block-level HTML lines
  skipped; inline tags on a prose line dropped, their text kept); the title
  is the `# ` heading, else frontmatter `title:`, else the file name. The file
  on the page is marked `aria-current`. The booklet's own page,
  `~/.herald/pages/book-<name>-<hash>.html`, shows the newest file; a tab
  open on it never turns into another file: when another becomes the newest,
  it moves to its booklet page of the file it showed (its marker names that
  file), at the same scroll position; when that file has left the booklet
  (the marker lists the pages it holds), it reloads as the booklet's own
  page. A booklet render turns a departed file's page in it into a step to
  the booklet's own page, so a tab there goes to it. On a wide
  window the sidebar is a fixed column that scrolls by itself and the
  timeline rail moves to the right of the column from 1200px; under 900px
  the sidebar folds into a Contents toggle above the header, closed. A file
  in two booklets has a page in each. A lone render of a file keeps writing
  its usual `md-<name>-<hash>.html`, unchanged, and also refreshes its page in
  every booklet that holds it (recorded in `book-<name>-<hash>.book.json`
  under `~/.herald/pages`, never beside the sources); when its sidebar entry
  changes, the booklet's other pages are rendered again from their files so
  every sidebar agrees (a file whose own render would refuse it for
  out-of-order sections keeps its old page, said on stderr), and the
  booklet's own page follows whenever it shows that file. `--open` counts a
  tab on any of the booklet's pages (matched by the files it records) as its
  tab, and a lone `--open` of a file counts a booklet tab on that file's
  page there as its tab, never one on the booklet's own page, which may show
  another file (not with `--out` or `--channel`:
  a named page opens itself). A booklet's pages are pruned together, on its
  `.book.json` record, which every render of the booklet or of a file in it
  rewrites. A folder's non-UTF-8 file is skipped with a note. One file
  is never a booklet.
- **Hot reload.** Each render writes a `<page>.ver.js` marker after the page;
  an open tab loads it as a script every 1.5 s and reloads on a new version,
  unless a draft box has been edited, in which case it offers the reload.
- **Tab check.** `--open` asks the debug browser's DevTools endpoint
  (`/json/list`) whether the page is already open: if it is, the tab is brought
  forward (`/json/activate/<id>`) and nothing opens. With the debug Edge Dev,
  `edge-debug` runs first here too, so a tab in another browser on the port is
  refused, not brought forward. When the port does not answer, the saved
  state is trusted (except with the debug Edge Dev, above).
- **Timeline.** Built in the browser from the page's dated sections: a rail on
  wide windows, a sticky expandable bar on narrow ones.
- **Dev servers.** `--open-url URL --group NAME` is how an agent opens a dev
  server for the user to test: always this, never a bare `open`. The URL opens
  in the same browser pages do, and never the system default: when that
  browser cannot open it, the command fails. One tab per dev server: for a
  local dev server's URL (the hosts below), with or without `--group`, when
  the herald browser is the debug one and its port answers, a tab already
  open on the URL's origin (scheme, host and port, explicit or the scheme's
  default; any path, query or hash, marker or not) is brought forward
  (`/json/activate`) and, when its URL differs, sent to the one asked for
  with `Page.navigate` over the tab's DevTools websocket (a minimal standard
  library client). Among several tabs on the origin, the one on that very
  URL wins, then one carrying the same `herald-group` name, then the first
  the port lists. No new tab opens, and the output says the tab was reused
  and what it showed before, then, with `--group`, the same extension line a
  new tab gets. `localhost` and `127.0.0.1` count as different origins. Any
  other host is never reused, so a user's tab there is never sent elsewhere.
  No tab on that origin, a port that does not answer, a navigation that
  fails, or a browser that is not the debug one: a new tab, as before. A
  page holding a "Leave site?" dialog may keep the navigation from answering
  before its timeout, and then a new tab opens. Under WSL NAT networking the
  navigation always fails (herald reads the port's tabs through `curl.exe`
  there, and the websocket has no such route), so a new tab opens there.
  With `--group`, a local URL
  (`localhost`, `127.0.0.1`, `[::1]`, `*.localhost`, `*.test`) gets a
  `herald-group=NAME` query parameter, placed before the hash
  (`http://localhost:5173/?herald-group=Chamberlain#/ledger`): dev apps route
  on the hash, so a hash marker like the pages' `#herald` would break the
  route. The parameter stays in the URL; apps and dev servers ignore unknown
  query parameters. The extension moves the tab into a group titled NAME,
  one group per name, its colour a hash of the name. A group with that title
  that already exists is always the one, in whatever window it is: the tab
  moves there and that window is focused. A new group is made in the most
  recently focused normal window that is not the one holding "Herald
  Artifacts" (the tab moves there when the browser put it in the herald
  window), or in a new window when there is no other; the extension keeps the
  order windows were focused in in `chrome.storage.session` for this. That
  storage is cleared when the extension is reloaded or updated, so until the
  user focuses a window again, the other normal windows are ranked by their
  tabs' `lastAccessed` (the last time a tab became active in each). It closes
  a new tab whose origin (scheme, host and port) a tab in the group already
  shows, bringing that one forward and sending it to the new tab's URL when
  its route differs (one tab per dev server). That origin rule takes only a
  tab with no opener: tabs you open from the app's page (Cmd/middle-click,
  `window.open`) are kept; a tab with no opener (herald's own, a
  bookmark, a closed tab reopened outside the group) on a server the group
  already shows is merged into the open tab; a closed tab reopened into its
  group is kept. A tab already in use that
  navigates onto such an origin is never closed, nor is one found on browser
  start or
  extension reload (a tab the user dragged out of the group comes back with
  the session). Another host opens ungrouped and unmarked. herald never
  claims the group as made: nothing it can read (the debug port lists the
  extension's worker, not its version) says which version the browser has
  loaded, and a copy installed but not yet reloaded looks the same as a
  loaded one. When the installed copy is this version or newer (versions
  compare as numbers), one line says `tab group 'NAME' requested`, that the
  loaded copy is unconfirmed, and to press the reload icon if not done since
  installing. Otherwise it says grouping is not confirmed, and one line says
  to run `--install-extension`, then Load unpacked the first time or press the
  extension's reload icon if it is loaded already. Both name the herald
  browser's own extensions page: `edge://extensions` for Edge,
  `brave://extensions` for Brave, `chrome://extensions` otherwise. The tab
  still opens. The
  extension needs `tabs` (every tab's URL), `tabGroups` and `storage` (the
  focus order), and no host permission for this.

## Migrating from loupe

This skill was called loupe until December 2026. herald.py never reads the old
names, so an install that predates the rename needs a one-time move:

1. Move `~/.loupe` (pages, notes, `config.json` and the extension copy) to
   `~/.herald`. Never plain `mv ~/.loupe ~/.herald` once `~/.herald` exists:
   `mv` then moves the old folder inside it as `~/.herald/.loupe`, and herald
   silently finds none of your notes. A render or an older test run may
   already have made an empty `~/.herald/pages`. This handles every case:
   it drops empty folders from `~/.herald` (if that empties it, the whole
   folder is moved), then moves each entry of `~/.loupe` across one by one
   and leaves any entry `~/.herald` already has for you to merge by hand:

   ```sh
   if [ -d ~/.loupe ]; then
     [ -d ~/.herald ] && find ~/.herald -depth -type d -empty -delete
     if [ ! -e ~/.herald ]; then
       mv ~/.loupe ~/.herald
     else
       find ~/.loupe -mindepth 1 -maxdepth 1 | while IFS= read -r entry; do
         name=$(basename "$entry")
         if [ -e ~/.herald/"$name" ]; then
           echo "kept ~/.loupe/$name: ~/.herald/$name exists, merge it by hand"
         else
           mv "$entry" ~/.herald/
         fi
       done
       rmdir ~/.loupe 2>/dev/null
     fi
   fi
   ```

   Under WSL also move `%LOCALAPPDATA%\loupe` to `%LOCALAPPDATA%\herald`,
   the same way if the target already exists.
2. Rename any `LOUPE_*` environment variables in your shell profile to
   `HERALD_*` (`HERALD_HOME`, `HERALD_BROWSER`, `HERALD_DEBUG_PORT`,
   `HERALD_PROFILE_DIR`, `HERALD_TICKET_URL`, `HERALD_TEST_BROWSER`).
3. Re-point the Claude Code skill link:
   `rm ~/.claude/skills/loupe && ln -s <repo>/skills/herald ~/.claude/skills/herald`.
4. If you use the tab group extension: run
   `python3 skills/herald/herald.py --install-extension`, then on
   `edge://extensions` (or `chrome://extensions`) remove "Loupe tab group" and
   Load unpacked the folder it printed, with Allow access to file URLs on. The
   new extension only gathers tabs marked `#herald`, into a "Herald Artifacts"
   group.
5. In repos where `--out` wrote pages, the hidden sidecar folder is now
   `.herald/` beside the page: update any `.loupe/` ignore rule, render each
   page again with herald, and only after that delete the old `.loupe/`
   folder. Until it is rendered again, the old page still loads its images
   and version marker from `.loupe/`.

Tabs still open on a loupe page stop live-reloading; render again and open the
new page.

## Tests

```sh
python3 -m unittest discover -s skills/herald/tests
```

Standard library only. The headless timeline tests run when a Chromium browser
is found: `HERALD_TEST_BROWSER` (its binary, for example Edge's
`/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge`), else a reeve
household's browser pick, if one is recorded and runnable, else a Chrome or
Chromium install. They print one line naming the binary and where it came
from, or skip with a reason saying what was looked for, and use a throwaway
profile and no system keychain, whichever binary runs. The browser choice
tests point `HERALD_HOME` and `REEVE_HOME` at temporary folders. The extension
trace (`node skills/herald/tests/extension_trace.mjs`) runs with plain node and
is skipped without it.

## Using it with other agents

The method lives in `herald.md`. Any agent that can run a shell command can use
it: feed `herald.md` to the agent as rules (Cursor rule, `AGENTS.md`, pasted
prompt) and make sure `herald.py` is reachable. In Claude Code it is wired via
`SKILL.md`; run `/herald` or say "herald it".
