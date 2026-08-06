# parallel-work

An agent-agnostic "start parallel work" method. Given a task, it creates a fresh
branch — named with the commitlint `type/kebab-description` convention — in an
isolated linked git worktree **before any files are touched**, sets the worktree
up (deps, gitignored env files), and hands off so the work proceeds without
disturbing whatever is checked out in the main directory.

It covers the other end of the cycle too: each run prunes dead worktree metadata
and reports what has piled up — merged worktrees, never-used spin-ups, branches
whose worktree is already gone — and asking it to `cleanup` runs that pass on its
own. Removal is always offered, never automatic, and anything holding uncommitted
work is left alone.

## Files

- **`parallel-work.md`** — the portable method. Pure markdown, no vendor syntax.
  This is the source of truth. Everything else just points at it.
- **`SKILL.md`** — thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`README.md`** — this file.

## Using it with other agents

The method lives in `parallel-work.md` for portability. To use it elsewhere,
feed that file's contents to the agent however it expects rules:

- **Claude Code** — already wired via `SKILL.md`; run `/parallel-work <task>`.
- **Cursor** — copy `parallel-work.md` to `.cursor/rules/parallel-work.mdc` (add
  Cursor's `---` frontmatter if you want auto-attach), or paste it into a chat.
- **Codex CLI / Gemini CLI / generic** — append its contents to your `AGENTS.md`
  (or the agent's rules file), or paste inline: "Apply this parallel-work
  method, then start work on: <task>".
- **Any chatbot** — paste `parallel-work.md`, then your task.

Because `parallel-work.md` names no tools and no argument placeholder, it works
as a plain prompt anywhere. Edit that one file to change the method everywhere.
