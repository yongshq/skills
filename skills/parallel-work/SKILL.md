---
name: parallel-work
description: Start parallel work in an isolated git worktree — create a fresh branch (commitlint `type/kebab-name` convention) in a linked worktree BEFORE touching any files, so new work proceeds without disturbing what's checked out in the main directory. Use when the user wants to work on a feature/fix in parallel, spin up a worktree, or branch off without switching branches in place. Prefer over stashing, in-place branch switches, or cloning.
user-invocable: true
allowed-tools:
  - Bash
  - Read
  - Grep
  - Glob
---

# /parallel-work — Spin up an isolated worktree + branch for new work

Read `parallel-work.md` in this skill's folder and apply that method. That file
is the portable, agent-agnostic source of truth; this file is only the Claude
Code wrapper around it.

The task/branch the worktree is for (may be empty — if so, use the surrounding
conversation, or ask one short question to name it): `$ARGUMENTS`

Grounding tools in this environment: use `Bash` to run the `git worktree` and
setup commands, and `Read`/`Grep`/`Glob` to infer the repo's package manager and
which gitignored files (env, deps) need carrying into the fresh worktree.

Create the branch and worktree **first**, before any task files are touched.

## Enter the worktree (this manual invocation)

Because `/parallel-work` runs in an interactive session with a shell whose
working directory persists across `Bash` calls, don't just report the path — move
this session into the worktree so the rest of the work happens there:

- After `git worktree add … -b <type>/<name> <base>` succeeds, `cd` into the new
  worktree with its absolute path: `cd <repo-parent>/<repo-name>.worktrees/<name>`.
  This reroots every later `Bash` call into the worktree.
- `git worktree add -b` already creates **and checks out** the new branch in that
  directory, so the branch is current the moment you `cd` in. Confirm it with
  `git branch --show-current`, and only run `git checkout <type>/<name>` if for
  some reason it isn't already the checked-out branch.

Do this **before** the setup step (deps, env files) so setup also runs inside the
worktree, and continue the actual task from there.
