# loupe

Markdown in, one consistent HTML page out, shown in the browser. The agent keeps
a markdown file up to date (plan, status, log); `loupe render` turns it into a
page built from a fixed set of components, with a floating timeline rail on the
right. Rendering the same file again refreshes the tab that is already open,
keeping its scroll position, instead of opening a new one.

## Files

- **`loupe.md`**: the portable method. Pure markdown, no vendor syntax. This is
  the source of truth for when and how to loupe.
- **`SKILL.md`**: thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`bin/loupe`**, **`src/`**: the renderer and the local page server. Node 22
  or newer, ESM, no build step.
- **`test/`**: `node:test` suite.

## Setup

```sh
pnpm install --dir skills/loupe
```

One dependency, [`marked`](https://marked.js.org), pinned to an exact version,
parses the markdown. It was chosen over a hand-written subset parser because
"unknown markdown renders as plain prose, never breaks" is only true with a full
CommonMark and GFM parser underneath; loupe's own components are marked
extensions and renderer overrides on top. `node_modules/` is gitignored.

## Commands

```sh
bin/loupe render <file.md> [--no-open]   # render, then refresh the open tab or open one
bin/loupe render <file.md> --open        # same, but always open a tab too
bin/loupe serve [--port <n>]             # run the page server in the foreground
bin/loupe list                           # pages, source files, open tab counts, browser
bin/loupe stop                           # stop the page server
```

Environment:

| Variable | Default | Meaning |
|----------|---------|---------|
| `LOUPE_PORT` | `47800` | Port of the local page server (127.0.0.1 only). |
| `LOUPE_BROWSER` | see below | App to open pages with (`open -a`). On other systems, a command; falls back to `xdg-open`. |
| `LOUPE_HOME` | `~/.loupe` | Where pages, server state, and `config.json` live. |

Browser choice, first match wins:

1. `LOUPE_BROWSER`.
2. `"browser"` in `$LOUPE_HOME/config.json`, for example
   `{"browser": "Microsoft Edge Dev"}`. A file that is not valid JSON is
   warned about and ignored.
3. On macOS, `Microsoft Edge Dev` when `Microsoft Edge Dev.app` is in
   `/Applications` or `~/Applications`, else `Microsoft Edge` when that is
   installed, else the system default (`open <url>`). Elsewhere, the system
   default.

`loupe list` prints the browser that will be used and which of these chose it.
If opening in the chosen app fails, the page opens in the system default.

## How it works

- **Pages.** Each markdown file gets a stable slug: its readable name plus a
  short hash of its absolute path. The page is written to
  `~/.loupe/pages/<slug>/index.html` with all CSS and JS inline (no CDN). Local
  images and videos (by extension: png jpg jpeg gif webp avif svg mp4 webm mov)
  are copied into `assets/` beside it, from wherever they are on disk, and
  copied again only when their size or modification time changes; images
  get their pixel size so the layout does not shift as they load. Other local
  files are never copied. Assets are served with byte ranges, so videos seek,
  and with a `sandbox` content security policy, so an SVG opened on its own
  cannot run script. Links and images with a scheme other than `http(s)`,
  `mailto`, or `tel` render as plain text.
- **Change tracking.** A snapshot of the markdown is kept as `source.md` beside
  the page. Each render compares sections (by H2 heading and content, then by id:
  `notes`, `notes-2`) with that snapshot;
  changed and new sections get a badge, and an entry goes into `history.json`
  (capped at 50; renders that changed nothing are not recorded).
- **Timeline rail.** List entries from the markdown's `## Timeline` and `## Log`
  sections, merged with the change entries, oldest first. Non-list content in
  those sections stays in the body as a card. Docked on wide screens
  and collapsible, a drawer at tablet widths, a bottom sheet on phones. The
  All / Log / Changes filter and the collapsed state are remembered per browser.
- **Live refresh.** `render` starts `loupe serve` detached if it is not running
  (state in `~/.loupe/server.json`; a stale file is detected and replaced). Each
  page holds an EventSource to `/__loupe/events/<slug>`. After writing the page,
  `render` notifies the server, which reports how many tabs are connected:
  - one or more: they reload in place and nothing is opened;
  - none: the page is opened in the browser.
  A tab that is mid-reload is waited for briefly so it is not mistaken for a
  closed one.
- **Fallback.** If the server cannot start, the page is still written and opened
  once as a `file://` URL, with a warning; it will not refresh itself. Later
  renders print the URL instead of opening it again; `--open` reopens it. If
  `LOUPE_PORT` is held by a program that is not loupe, render says so and falls
  back at once instead of trying to start a server there.
- **Scroll restore.** Before a live reload the tab saves which card the reader
  is in and how far into it, then returns there after the reload, and again as
  images and videos above finish loading, until the reader scrolls.

Limits worth knowing: a browser that puts background tabs to sleep drops their
connection, so the next render opens a fresh tab. Sections match by heading
and content first, then by the id made from the heading text, so renaming a
heading reads as one section removed and one added.

## Markdown conventions

See `loupe.md`. In short: H1 + first paragraph (or frontmatter `title`,
`subtitle`, `date`) for the header; H2 per section card; ` ```stats ` tiles
(`value | label`); `> [!NOTE]` / `> [!WARN]` / `> [!DONE]` callouts;
`[status: done|active|blocked|todo]` pills; task lists; tables; code; images;
` ```compare ` before and after (`path | caption`, two lines);
`## Timeline` lines like `- 2026-10-25 14:10 | text`.

## Tests

```sh
pnpm --dir skills/loupe test
```

## Using it with other agents

The method lives in `loupe.md`. Any agent that can run a shell command can use
it: feed `loupe.md` to the agent as rules (Cursor rule, `AGENTS.md`, pasted
prompt) and make sure `bin/loupe` is reachable. In Claude Code it is wired via
`SKILL.md`; run `/loupe` or say "loupe it".
