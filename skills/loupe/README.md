# loupe

Markdown in, one consistent HTML page out, shown in the browser. The agent keeps
a markdown file up to date (plan, status, log, drafts); `loupe.py` turns it into
a page built from a fixed set of components, with a floating timeline of the
file's dated sections. Rendering the same file again rewrites the page and the
tab already showing it reloads itself, keeping its scroll position, instead of
a new tab opening. A JSON block list works too, for quick one-off pages.

## Files

- **`loupe.md`**: the portable method. Pure markdown, no vendor syntax. This is
  the source of truth for when and how to loupe.
- **`SKILL.md`**: thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`loupe.py`**: the renderer and the browser opener. Python 3.9 or newer,
  standard library only, no install step.
- **`markdown.py`**: the small, dependency-free markdown subset it renders.
- **`extract.py`**: `--extract`, recovers markdown from an old JSON page.
- **`extension/`**: the optional tab group extension (Chromium MV3, so Edge
  and Chrome alike).
- **`tests/`**: `unittest` suite, plus a node trace of the extension.

## Commands

```sh
python3 skills/loupe/loupe.py notes.md [--open | --force-open] [--out PATH] [--force]
python3 skills/loupe/loupe.py payload.json [--open] [--channel NAME] [--out PATH]
python3 skills/loupe/loupe.py --which-browser
python3 skills/loupe/loupe.py --install-extension [PATH]
python3 skills/loupe/loupe.py --extract PAGE.html
```

Environment:

| Variable | Default | Meaning |
|----------|---------|---------|
| `LOUPE_HOME` | `~/.loupe` | Where pages (`pages/`), `config.json` and the extension copy live. |
| `LOUPE_BROWSER` | see below | macOS: the app to open pages with (`open -a`). Elsewhere: a browser command. |
| `LOUPE_DEBUG_PORT` | `9222` on macOS, `9223` under WSL | DevTools port of the debug browser, asked for its tabs before opening. |
| `LOUPE_PROFILE_DIR` | `%USERPROFILE%\ChromeDebug` | WSL only: the debug Chrome's profile folder. |
| `LOUPE_TICKET_URL` | unset | Browse URL a ticket key in a page title is appended to, e.g. `https://example.atlassian.net/browse/`. Unset: no link. |

Browser choice on macOS, first match wins:

1. `LOUPE_BROWSER`.
2. `"browser"` in `$LOUPE_HOME/config.json`, for example
   `{"browser": "Microsoft Edge Dev"}`. A file that is not valid JSON is warned
   about and ignored.
3. `Microsoft Edge Dev` when `Microsoft Edge Dev.app` is in `/Applications` or
   `~/Applications`, else `Microsoft Edge`, else the system default (`open`).

The app is named on every open, so the system default browser is never
changed. If opening in the chosen app fails, the page opens in the system
default. Under WSL, pages open in Windows Chrome, in the debug profile when the
debug Chrome is listening. `--which-browser` prints the choice and why, and
whether the debug port answers.

## How it works

- **Pages.** A markdown file's page is `~/.loupe/pages/md-<name>-<hash>.html`,
  the hash taken from the file's absolute path, so one file is one page and one
  tab. A JSON page goes to the agent session's channel. All CSS and JS are
  inline. Local images and videos are copied into `<page>.assets/` beside it
  (only by extension: png jpg jpeg gif webp avif svg mp4 webm mov), again only
  when they change; anything else is never copied. Pages untouched for 14 days
  are pruned on every render. Web images are shown as links, never loaded.
- **Hot reload.** Each render writes a `<page>.ver.js` marker after the page;
  an open tab loads it as a script every 1.5 s and reloads on a new version,
  unless a draft box has been edited, in which case it offers the reload.
- **Tab check.** `--open` asks the debug browser's DevTools endpoint
  (`/json/list`) whether the page is already open: if it is, the tab is brought
  forward (`/json/activate/<id>`) and nothing opens. When the port does not
  answer, the saved state is trusted.
- **Timeline.** Built in the browser from the page's dated sections: a rail on
  wide windows, a sticky expandable bar on narrow ones.

## Tests

```sh
python3 -m unittest discover -s skills/loupe/tests
```

Standard library only. The headless timeline tests run when a Chromium browser
is found (set `LOUPE_TEST_BROWSER` to its binary, for example Edge's
`/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge`) and skip
otherwise; they use a throwaway profile. The extension trace
(`node skills/loupe/tests/extension_trace.mjs`) runs with plain node and is
skipped without it.

## Using it with other agents

The method lives in `loupe.md`. Any agent that can run a shell command can use
it: feed `loupe.md` to the agent as rules (Cursor rule, `AGENTS.md`, pasted
prompt) and make sure `loupe.py` is reachable. In Claude Code it is wired via
`SKILL.md`; run `/loupe` or say "loupe it".
