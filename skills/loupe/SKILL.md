---
name: loupe
description: Show the current work as a consistent HTML page in the browser, rendered from a markdown file, with a floating timeline of progress and changes. Re-running on the same file refreshes the already-open tab instead of opening a new one. Use when the user says "loupe it", "loupe this", "/loupe", "show it in loupe", or asks to see the plan, status, or log as a page.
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

The renderer lives in this skill's folder:

```sh
~/.claude/skills/loupe/bin/loupe render <file.md>
~/.claude/skills/loupe/bin/loupe list
~/.claude/skills/loupe/bin/loupe stop
```

If it exits with `dependencies missing`, run the install it prints
(`pnpm install --dir ~/.claude/skills/loupe`) once, then render again. If the
skill is installed somewhere other than `~/.claude/skills/loupe/`, use
`bin/loupe` from this skill's folder instead.

Add `--open` to force a new tab (for example after the user closed it), or
`--no-open` when no browser may be opened.

Use `Write`/`Edit` to update the markdown and `Bash` to run `loupe render`.
Never write or edit the generated HTML.
