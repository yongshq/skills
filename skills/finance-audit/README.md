# finance-audit

An agent-agnostic method for auditing an app that handles money — a budget
tracker, ledger, loan or portfolio tool, dues or billing system — from the
perspective of an accounting and consumer-finance domain expert rather than a
code reviewer.

It answers two questions the person who built the app can't easily ask of their
own work:

1. **Is it true?** Would an accountant, a lender, or the user's bank agree with
   every number the app shows?
2. **Is it useful?** Does a real household's real year survive contact with the
   model, and is the user better off for it?

Output is a ranked findings report — each finding carrying the concrete scenario
that triggers it, what a bank or lender would show instead, the fix, and the
test that should exist. Findings are explicitly marked **wrong** vs **simplified
on purpose**; telling those apart is the value the method adds over a linter.

The auditor never edits the code it judges.

## Files

- **`finance-audit.md`** — the portable method. Pure markdown, no vendor syntax.
  This is the source of truth. Everything else just points at it.
- **`SKILL.md`** — thin Claude Code wrapper (frontmatter + `$ARGUMENTS`).
- **`README.md`** — this file.

## Using it with other agents

The whole point of keeping the method in `finance-audit.md` is portability. To
use it elsewhere, feed that file's contents to the agent however it expects
rules:

- **Claude Code** — already wired via `SKILL.md`; run `/finance-audit <target>`.
  Also used as the method behind Chamberlain's project-scoped `accountant`
  subagent (`chamberlain/.claude/agents/accountant.md`), which layers that app's
  own domain model on top.
- **Cursor** — copy `finance-audit.md` to `.cursor/rules/finance-audit.mdc` (add
  Cursor's `---` frontmatter with `description` + `globs` if you want
  auto-attach), or paste it into a chat.
- **Codex CLI / Gemini CLI / generic** — append its contents to your `AGENTS.md`
  (or the agent's system-prompt / rules file), or paste inline at the start of a
  chat: "Apply this finance-audit method to the money model in `src/`".
- **Any chatbot** — paste `finance-audit.md`, then the code or schema to audit.

Because `finance-audit.md` names no tools and no argument placeholder, it works
as a plain prompt anywhere. Edit that one file to change the method everywhere.

## A note on grounding

The method insists the auditor **computes rather than recalls** — amortization
schedules, rounding and split allocation, month bucketing and replay
determinism get verified by running code, not by reasoning about them. In an
agent without execution, expect the correctness lens to be weaker and say so;
the real-world-scenario lens still works from reading alone.
