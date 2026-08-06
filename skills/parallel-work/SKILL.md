---
name: parallel-work
description: Start parallel work in an isolated git worktree — create a fresh branch (commitlint `type/kebab-name` convention) in a linked worktree BEFORE touching any files, so new work proceeds without disturbing what's checked out in the main directory. Use when the user wants to work on a feature/fix in parallel, spin up a worktree, or branch off without switching branches in place. Prefer over stashing, in-place branch switches, or cloning. Also handles the other end of the cycle — use when the user wants to clean up, tidy, or prune worktrees and merged branches that piled up from earlier parallel work.
user-invocable: true
allowed-tools:
  - Bash
  - Read
  - Grep
  - Glob
  - EnterWorktree
---

# /parallel-work — Spin up an isolated worktree + branch for new work

Read `parallel-work.md` in this skill's folder and apply that method. That file
is the portable, agent-agnostic source of truth; this file is only the Claude
Code wrapper around it.

The task/branch the worktree is for (may be empty — if so, use the surrounding
conversation, or ask one short question to name it): `$ARGUMENTS`

**Cleanup mode.** If those arguments ask for tidying rather than new work —
`cleanup`, `tidy`, `prune`, "clean up the worktrees" and the like — don't create
anything. Run the method's *Cleanup on its own* section instead: take the
inventory, present the removable worktrees and branches grouped by category, and
act only on what the user picks. Then stop; there is no branch to create and no
worktree to enter.

Grounding tools in this environment: use `Bash` to run the `git worktree` and
setup commands, `Read`/`Grep`/`Glob` to infer the repo's package manager and
which gitignored files (env, deps) need carrying into the fresh worktree, and
`EnterWorktree` to move the session into the worktree once it exists.

Create the branch and worktree **first**, before any task files are touched.

## Enter the worktree (this manual invocation)

Don't just report the path — move this session into the worktree so the rest of
the work happens there. **`cd` does not do this.** A `cd` in a `Bash` call
changes that shell only; the *session's* working directory is unchanged, so
every later `Read`/`Edit`/`Write` still resolves against the main checkout and
each one prompts for permission as an out-of-scope path. Use the `EnterWorktree`
tool, which switches the session itself:

1. Create the worktree with `Bash` exactly as the method describes — `git -C
   <repo-root> worktree add <repo-parent>/<repo-name>.worktrees/<name> -b
   <type>/<name> <base>`. Keep this step in `Bash` so the sibling
   `<repo>.worktrees/<name>` layout and the `<type>/<name>` branch name are
   preserved; `EnterWorktree`'s own *creation* mode ignores both (it makes its
   own worktree under `.claude/worktrees/`), so never use it to create one here.
2. Call `EnterWorktree` with **`path`** set to the absolute worktree path just
   created — `path` enters an existing worktree, and the fresh `git worktree
   add` guarantees it appears in `git worktree list`, which is what `path`
   requires. Do not pass `name`.
3. `git worktree add -b` already creates **and checks out** the new branch there,
   so the branch is current on entry. Confirm with `git branch --show-current`,
   and only run `git checkout <type>/<name>` if it somehow isn't.

Do this **before** the setup step (deps, env files) so setup also runs inside the
worktree, and continue the actual task from there.

If `EnterWorktree` is unavailable or refuses, say so plainly rather than
pretending `cd` substitutes for it: report the absolute path, tell the user the
session is still rooted in the main checkout, and let them decide whether to
open the worktree in a fresh session.

## What the cleanup step cannot reach

Removing a worktree does not retract it from a session that has it open. If a
removed path was ever added to a session's working directories, it lingers there
as a dead entry — that list is live session state, not a file on disk, so
nothing here can prune it. When cleanup removes a worktree that this session had
open, say so and note that the stale entry clears on restarting the session.
Don't go hunting through `~/.claude.json` for it; it isn't there.
