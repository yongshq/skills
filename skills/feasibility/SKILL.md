---
name: feasibility
description: Stress-test a proposed idea or implementation before building it — give an honest feasibility verdict, surface caveats and risks, always offer alternatives, and end with a decisive recommendation (their idea or one of the alternatives). Use when the user asks "can I / should I build X", "is it feasible to...", "would it work if...", or otherwise floats an idea and wants it pressure-tested rather than rubber-stamped.
user-invocable: true
allowed-tools:
  - Read
  - Grep
  - Glob
  - WebSearch
  - WebFetch
---

# /feasibility — Grill the idea before building it

Read `feasibility.md` in this skill's folder and apply that method to the user's
idea. That file is the portable, agent-agnostic source of truth; this file is
only the Claude Code wrapper around it.

The idea to evaluate (may be empty — if so, use the surrounding conversation or
ask what to evaluate): `$ARGUMENTS`

Grounding tools in this environment: use `Read`/`Grep`/`Glob` to inspect the
codebase and `WebSearch`/`WebFetch` to verify external facts (API limits,
pricing, library capabilities) instead of trusting memory.
