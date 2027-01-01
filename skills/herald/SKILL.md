---
name: herald
description: Put agent output in front of the user as a styled local HTML page in their browser, rendered from a markdown file (or a JSON block list), with a floating timeline of the file's dated sections, editable draft boxes with copy buttons, facts, stat tiles, before and after images, and video. Re-rendering refreshes the already-open tab instead of opening a new one. Several files or a folder render as a booklet: each file's page with a sidebar listing them all, newest first. Use when the user says "herald this", "herald it", "open the herald page for this", "/herald", "show me", "open that in the browser", "herald these", "herald this folder", "herald X's reports", when you have written drafts they will paste elsewhere, or when a plan or writeup is long enough that scrolling the terminal for it would be awkward. Also opens a local dev server for the user to test in the herald browser, inside a tab group named after the project: use it, never a bare `open`, when the user says "open the dev server", "run and show the dev server", "show me the app in the browser", "open it in a tab group" or "tab group".
user-invocable: true
allowed-tools:
  - Read
  - Write
  - Edit
  - Grep
  - Glob
  - Bash
---

# /herald: Show the work as a page

Read `herald.md` in this skill's folder and apply that method. That file is the
portable, agent-agnostic source of truth; this file is only the Claude Code
wrapper around it.

What to herald (may be empty; if so, use the markdown file the current work is
tracked in, per the method): `$ARGUMENTS`

## Running the renderer

```sh
python3 ~/.claude/skills/herald/herald.py <file.md>          # render
python3 ~/.claude/skills/herald/herald.py <file.md> --open   # render and show it
python3 ~/.claude/skills/herald/herald.py a.md b.md --open   # a booklet of several files
python3 ~/.claude/skills/herald/herald.py <folder> --open    # a folder's booklet
python3 ~/.claude/skills/herald/herald.py --open-url http://localhost:5173/#/ --group Chamberlain  # a dev server, in a tab group
```

"Herald these", "herald this folder" or "herald X's reports" is a booklet: pick
the files that answer it and pass them all (or the folder) in one run, with
`--title` when the folder name would not say what they are. Each booklet has
its own page of each file, with a sidebar listing the booklet's files; the
booklet's own page shows the newest. Re-rendering one
file on its own keeps its lone page as ever and also refreshes its page in any
booklet that holds it, so there is no need to re-render the booklet for it.

Pass `--open` only when the user asked to see the page ("herald this", "herald
it", "open the herald page for this", "the herald html page" or "herald
artifact" for something, "show me"). "Herald this" always means render and
open. If the skill is installed somewhere other than `~/.claude/skills/herald/`,
use `herald.py` from this skill's folder instead. For a quick JSON page, write
the payload to the session scratchpad and pass its path.

A dev server the user wants to test always opens with `--open-url URL --group
<project>`, never a bare `open`: see "A dev server for the user to test" in
`herald.md`. It keeps one tab per dev server, with or without `--group`: a
tab already open on the same local origin is reused and sent to the URL, so
another screen of an open app is the same command with that screen's URL,
never a second tab. A URL on any other host always opens a new tab.

Use `Write`/`Edit` to update the markdown and `Bash` to run `herald.py`. Never
write or edit the generated HTML.
