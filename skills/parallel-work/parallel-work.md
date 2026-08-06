# Start parallel work in an isolated worktree

A method for spinning up an isolated working directory for a new piece of work —
a fresh branch in a linked git worktree — **before touching any files**, so a
task can proceed without disturbing whatever is checked out in the main
directory (e.g. another agent session mid-task on `main`).

Prefer this over stashing, switching branches in place, or cloning.

## What a worktree is (and why)

A worktree is a linked working directory that shares the one repository — **not a
new clone**. Branches, commits, and stashes are shared instantly; there is only
ever one `.git` object store. Git forbids checking out the same branch in two
worktrees at once — that rule is the collision guard between parallel sessions,
so lean on it.

## Procedure

Do these in order. **Create the branch and worktree first — do not touch files
for the actual task until the worktree exists.**

### 1. Confirm you're in a git repository and find its root

Resolve the repository root (the top level of the checkout you're currently in).
Everything below is relative to that root and its name. If the current directory
is not inside a git repository, stop and say so — offer to `git init` if that
seems intended.

### 2. Pick the base branch

Branch off `main` by default. Use a different base **only if the user explicitly
named one.** Verify the base branch exists. Optionally fetch/update it first so
the new branch starts from current work; mention it if you skip that.

### 3. Tidy the shelf

Worktrees accumulate. Before adding another, prune what's dead and take stock of
what's left — but **remove nothing that holds work**, and don't turn a request to
start work into a housekeeping session. Prune automatically; everything else is
reported and offered, not done.

First, the free one — this only drops metadata for worktrees whose directory is
already gone, so it is always safe:

```sh
git -C <repo-root> worktree prune
```

Then take the inventory and classify each worktree other than the main checkout:

```sh
git -C <repo-root> worktree list --porcelain
git -C <repo-root> branch --format='%(refname:short) %(worktreepath)'
git -C <path> status --porcelain          # per worktree: dirty?
git -C <repo-root> rev-list --count <base>..<branch>   # per branch: commits ahead
```

| State | Signal | Action |
| --- | --- | --- |
| **Active** | `status --porcelain` non-empty | Leave alone. Don't offer it. |
| **Live work** | clean, ahead > 0, not merged into base | Leave alone. Mention it exists. |
| **Merged** | clean, ahead > 0, merged into base | Offer to remove. |
| **Empty spin-up** | clean, ahead == 0 | Offer to remove — created, never used. |
| **Stale metadata** | directory missing | Already handled by `prune`. |
| **Stale branch** | merged into base, `%(worktreepath)` empty | Offer `git branch -d`. |

Two traps to respect:

- **"Merged into base" alone is not a removal signal.** A branch cut moments ago
  has zero commits, so it is trivially "merged" — and may be carrying a full set
  of uncommitted changes. Always pair the merged check with the ahead-count and
  the dirty check, in that order of authority: dirty wins over everything.
- **A squash-merged branch never looks merged by ancestry.** If the project
  squashes, `--merged` will miss branches whose work is fully landed. Being ahead
  but behind the base is the hint; confirm with the user rather than guessing.

Remove only what the user approves, with the non-destructive forms — `git
worktree remove <path>` and `git branch -d <branch>`, never `--force` or `-D`
unprompted. Both refuse to destroy unmerged work on their own; that refusal is a
safety net, so surface it rather than overriding it.

### 4. Derive the branch name

Follow the commitlint-style convention: `<type>/<short-kebab-description>`.

- **type** — pick the prefix matching the nature of the work:
  - `feat/` — a new feature or capability
  - `fix/` — a bug fix
  - `docs/` — documentation only
  - `refactor/` — restructuring without behavior change
  - `chore/` — tooling, deps, config, housekeeping
  - (also fine when they fit: `test/`, `perf`, `ci`, `build`, `style`)
- **short-kebab-description** — 2–4 words, lowercase, hyphen-separated, no
  trailing punctuation. Derive it from the task. Examples:
  `feat/oauth-login`, `fix/null-pointer-on-logout`, `docs/worktree-skill`.

If the task is too vague to name confidently, ask one short question rather than
guessing. If the user already gave a branch name or type, honor it.

### 5. Create the branch + worktree in one step

Layout: put worktrees in a **sibling** directory `<repo>.worktrees/<name>/`,
using a **flat** folder name — the kebab `<name>` only, with **no `<type>/`
prefix in the path**. A slash in the path would create a spurious nested `feat/`
directory on disk (e.g. `<repo>.worktrees/feat/oauth-login/`); keep the `type/`
prefix in the **branch name**, not the folder. So `feat/oauth-login` the branch
lives in `<repo>.worktrees/oauth-login/` the folder. Never nest a worktree
inside the checkout either — nesting confuses file watchers and tooling and
risks committing the worktree by accident.

Create it off the base branch in a single command — note the path uses the flat
`<name>` while `-b` gets the full `<type>/<name>` branch:

```sh
git -C <repo-root> worktree add <repo-parent>/<repo-name>.worktrees/<name> -b <type>/<name> <base>
```

If git refuses because the branch is already checked out in another worktree,
that's the collision guard working — surface it; don't force past it.

### 6. Set up the fresh worktree before working

A fresh worktree does **not** carry over gitignored files — installed
dependencies, build artifacts, or env files. It looks "broken" but just isn't
set up yet. Before starting the task:

- Install dependencies with the repo's own package manager (infer from the repo:
  `package.json` → npm/pnpm/yarn, `uv.lock`/`pyproject.toml` → uv/pip, etc.).
- Copy over any gitignored env files (`.env`, `.env.local`, …) from the main
  checkout.
- Run any other setup the repo's docs/scripts imply.

### 7. Report and hand off

Tell the user:
- the new branch name and base it was cut from,
- the absolute worktree path,
- how to enter it (e.g. `cd <path>`),
- what setup you ran (or that setup is still needed and why),
- anything step 3 turned up: what `prune` cleared, and any merged worktrees,
  empty spin-ups, or stale branches worth removing. Keep this to a short line or
  two — it's a footnote to the handoff, not the headline. Say nothing if the
  shelf was already clean.

Then continue the actual task **inside the worktree**, not the main checkout.

## Cleanup on its own

The same classification in step 3, run as the whole job rather than as a
prelude — for when the user asks to tidy worktrees rather than start work. Take
the inventory, present what's removable grouped by category with a one-line
reason each, and act only on what they pick.

- `git worktree list` — see all worktrees.
- `git worktree prune` — drop metadata for worktrees whose directory is gone.
- `git worktree remove <path>` — remove one. It refuses when the worktree is
  dirty; `--force` overrides that, so ask before reaching for it.
- `git branch -d <branch>` — delete a branch whose work is merged. It refuses
  unmerged branches; `-D` overrides that, so ask before reaching for it.

Removing a worktree does **not** delete its branch, and deleting a branch does
not remove its worktree — they are separate objects, and a tidy-up that only
does the first leaves the branch list growing. Do both when the work is done.
