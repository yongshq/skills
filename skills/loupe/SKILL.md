---
name: loupe
description: Put agent output in front of the user as a styled local HTML page in their browser, rendered from a markdown file (or a JSON block list), with a floating timeline of the file's dated sections, editable draft boxes with copy buttons, facts, stat tiles, before and after images, and video. Re-rendering refreshes the already-open tab instead of opening a new one. Use when the user says "loupe it", "loupe this", "put this in loupe", "show me", "/loupe", "open that in the browser", when you have written drafts they will paste elsewhere, or when a plan or writeup is long enough that scrolling the terminal for it would be awkward.
user-invocable: true
allowed-tools:
  - Read
  - Write
  - Edit
  - Grep
  - Glob
  - Bash
---

# /loupe: Show the work as a page

Read `loupe.md` in this skill's folder and apply that method. That file is the
portable, agent-agnostic source of truth; this file is only the Claude Code
wrapper around it.

What to loupe (may be empty; if so, use the markdown file the current work is
tracked in, per the method): `$ARGUMENTS`

## Running the renderer

```sh
python3 ~/.claude/skills/loupe/loupe.py <file.md>          # render
python3 ~/.claude/skills/loupe/loupe.py <file.md> --open   # render and show it
```

Pass `--open` only when the user asked to see the page ("loupe it", "show
me"). If the skill is installed somewhere other than `~/.claude/skills/loupe/`,
use `loupe.py` from this skill's folder instead. For a quick JSON page, write
the payload to the session scratchpad and pass its path.

Use `Write`/`Edit` to update the markdown and `Bash` to run `loupe.py`. Never
write or edit the generated HTML.
