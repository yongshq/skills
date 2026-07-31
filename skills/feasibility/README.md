# feasibility

An agent-agnostic "grill my idea" review method. Give it an idea and it returns
an honest feasibility verdict, prioritized caveats/risks, implementation
suggestions, alternatives (always, unasked), and a decisive recommendation —
either their idea or one of the alternatives.

## Files

- **`feasibility.md`** — the portable method. Pure markdown, no vendor syntax.
  This is the source of truth. Everything else just points at it.
- **`SKILL.md`** — thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`README.md`** — this file.

## Using it with other agents

The whole point of keeping the method in `feasibility.md` is portability. To use
it elsewhere, feed that file's contents to the agent however it expects rules:

- **Claude Code** — already wired via `SKILL.md`; run `/feasibility <idea>`.
- **Cursor** — copy `feasibility.md` to `.cursor/rules/feasibility.mdc` (add
  Cursor's `---` frontmatter with `description` + `globs` if you want
  auto-attach), or paste it into a chat.
- **Codex CLI / Gemini CLI / generic** — append its contents to your `AGENTS.md`
  (or the agent's system-prompt / rules file), or paste inline at the start of a
  chat: "Apply this feasibility-review method, then evaluate: <idea>".
- **Any chatbot** — paste `feasibility.md`, then your idea.

Because `feasibility.md` names no tools and no argument placeholder, it works as
a plain prompt anywhere. Edit that one file to change the method everywhere.
