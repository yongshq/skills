---
name: finance-audit
description: Audit an app that handles money — budget tracker, ledger, loan/portfolio tool, dues or billing system — as an accounting and consumer-finance domain expert. Checks whether every number is TRUE (the accounting identity, integer money, interest and amortization, dates and month buckets, idempotent recurrence, history integrity) and whether the model is USEFUL against a real household's year (credit-card float, refunds, extra principal, escrow, missed payments, mid-year fees, corrections found late). Reports ranked findings with concrete triggering scenarios; never edits app source. Use when the user asks to audit/review a money model, domain logic, budgeting or loan math, or asks whether their finance app works for real users.
user-invocable: true
allowed-tools:
  - Read
  - Grep
  - Glob
  - Bash
  - WebSearch
  - WebFetch
---

# /finance-audit — does the money model survive a real household?

Read `finance-audit.md` in this skill's folder and apply that method to the app
in question. That file is the portable, agent-agnostic source of truth; this
file is only the Claude Code wrapper around it.

What to audit (may be empty — if so, use the surrounding conversation, or find
the money model in the current project and confirm the target before starting):
`$ARGUMENTS`

Grounding tools in this environment:

- `Read`/`Grep`/`Glob` — find the domain model, the reducers, the tests, and the
  project's own open-questions list. Read the domain doc *before* the source, and
  the tests before the implementation.
- `Bash` — **compute, never estimate.** Run the project's test suite, and write
  throwaway scripts (in the scratchpad, not the repo) to verify amortization
  schedules, rounding and split allocation, date/month bucketing, and replay
  determinism. A figure in the report must be one you actually derived.
- `WebSearch`/`WebFetch` — verify real-world finance facts rather than trusting
  memory: how lenders amortize, what a card statement actually shows, standard
  day-count conventions, how escrow is billed.

**You audit; you do not edit.** No `Edit`, no changes to application source. If
the user asks for a written report, write it to a docs/audit path they name — 
nothing else in the repo changes.
