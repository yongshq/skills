---
name: handoff
description: Produce or resume a detailed cross-session handoff of the current topic — a richer alternative to /compact for when the context window is nearly full and you want to continue the same work in a fresh session without losing the goal, the files involved, the decisions made, or the next steps. Use when the user says "hand this off", "/handoff", "write a handoff", "save context for a new session", or "resume" a prior handoff — or asks what handoffs exist, which are still live, or whether one is stale/already implemented ("/handoff list").
user-invocable: true
allowed-tools:
  - Read
  - Write
  - Edit
  - Grep
  - Glob
  - Bash
---

# /handoff — Detailed cross-session handoff

A better `/compact` for continuing work in a fresh session. `/compact` summarizes
the *conversation*; a handoff captures the *working state* — the goal, the files
and why each matters, the decisions and their rationale, the dead ends, and the
exact next steps — so a brand-new session can resume with zero re-discovery.

Handoffs are written to `~/.claude/handoffs/<project>-<YYYY-MM-DD-HHMM>.md`.

Argument (may be empty): `$ARGUMENTS`

## Mode selection

Look at `$ARGUMENTS`:

- `list`, `ls`, or `status` (optionally followed by a project name) → **LIST mode**.
- Starts with `resume` (optionally followed by a path, filename, or list number) → **RESUME mode**.
- Anything else (empty, or a topic hint like `/handoff the auth refactor`) → **WRITE mode**. Any text is a hint about which thread of the conversation to hand off, useful when the session covered several topics.

---

## LIST mode — show every handoff and its real status

Goal: one glance that answers "what have I got, and is any of it still live?"

### 1. Print the table

```sh
~/.claude/skills/handoff/scripts/handoff-status.sh            # everything, newest first
~/.claude/skills/handoff/scripts/handoff-status.sh <project>  # one exact project
```

It prints a numbered block per handoff: title, project, when written and how long
ago, the self-reported `Status`, the **measured drift** (commits in that repo
since the handoff's `Base commit`), any `Superseded by`, and the full path.

Show the script's output to the user as-is — it is already formatted, and the
numbering is what they will refer back to. Don't re-render it as a markdown
table; that costs tokens and loses the alignment.

**If the script isn't there** (skill installed somewhere other than
`~/.claude/skills/handoff/`, or the file removed), build the listing by hand —
the drift column is the product, so a listing without it isn't worth printing:

- Enumerate `~/.claude/handoffs/*.md`, sort by the `YYYY-MM-DD-HHMM` **inside
  the filename** (not the whole filename — that groups by project prefix).
- Read each file's **header only**, ~20 lines. Deciding *whether* to read a
  handoff is the entire job; reading them all to list them defeats it.
- Drift is `git -C "<CWD>" rev-list --count <base>..HEAD`. If that fails, say
  which of these it was — cwd missing, not a git repo, base sha unresolvable, no
  base commit recorded — per the table below. Never as `0`, never as blank.
- Say that the listing was built by hand, since it may differ from the script's.

The drift column is the load-bearing one, and the reason this is a script rather
than a `find`: `Status` is what a past session *claimed*, drift is what git
*knows*. Read them together:

| What you see | What it means |
|---|---|
| `in-progress` + `0 commits since` | Genuinely live. Safe to resume as written. |
| `in-progress` + `N commit(s) since` | **Suspect.** The repo moved and nobody updated the doc. Triage before trusting a word of it. |
| `done` / `superseded` | Closed. Offer to delete rather than resume. |
| `? no base commit` | Written before the triage fields existed — unverifiable, judge by hand. |
| `? cwd missing` / `? not a git repo` | The project moved or was deleted. Almost certainly dead weight. |

### 2. Add the one line the script can't

After the table, give a short read of it in your own words — which one you'd
resume and why, and call out anything whose Status and drift disagree. The script
reports facts; the judgement is yours.

### 3. Let them choose, cheaply

Invite a reply by **number** from the listing (`2`), and say that a project name,
a filename, or "the newest" works too. Then act on it:

- a live one → **RESUME mode**, starting at the staleness triage.
- a closed or clearly dead one → offer to delete it, and delete only on a yes.
- no reply / nothing relevant → stop here. Listing is a complete answer on its own.

Never resume, edit, or delete anything in LIST mode without being asked — this
mode reports.

---

## WRITE mode — produce the handoff

Goal: write a document detailed enough that *you, with none of this conversation
in context*, could pick up the work and continue correctly. Optimize for the
reader who knows nothing. Be concrete: real paths, real symbol names, real
commands, real numbers — never "the file we edited" or "the usual command".

### 1. Gather ground truth (don't rely on memory)

Run these to anchor the handoff in fact, not recollection:

```sh
pwd
git rev-parse --abbrev-ref HEAD 2>/dev/null   # current branch
git rev-parse HEAD 2>/dev/null                # FULL base sha — record verbatim
git log --oneline -5 2>/dev/null              # recent commits
git status --short 2>/dev/null                # what's in flight (uncommitted)
git diff --stat 2>/dev/null                   # scope of unstaged changes
```

The full `git rev-parse HEAD` sha is not decoration: it is the anchor a future
session diffs against to decide whether this handoff is still live or describes
work that has since landed. Record it exactly, on its own header line.

If not in a git repo, skip the git parts and note the working directory only.
For every file you're about to list as "involved", confirm it still exists and
re-read the relevant part if you're unsure of its current state — the handoff
must reflect reality at write time, not a stale mental model.

### 2. Derive the filename

- `project` = basename of `pwd` (e.g. `myapp`). If not in a project, use `session`.
- `timestamp` = output of `date +%Y-%m-%d-%H%M`.
- Full path: `~/.claude/handoffs/<project>-<timestamp>.md` (expand `~` to the real home path when writing).

### 3. Write the document

Use the template below. Fill every section; if a section genuinely doesn't
apply, write `_None._` rather than deleting it (its presence tells the reader you
considered it). Keep prose tight and skimmable — bullets and tables over
paragraphs. The **Files involved** table and **Decisions & rationale** section
are the highest-value parts and what `/compact` loses; invest the most there.

```markdown
# Handoff: <one-line topic title>

- **Written:** <YYYY-MM-DD HH:MM> · **Project:** <project> · **CWD:** <absolute path>
- **Branch:** <branch> · **Base commit:** `<full 40-char sha from git rev-parse HEAD>`
- **Updated:** _Never — as written._
- **Status:** in-progress
- **Superseded by:** _None._
- **Resume with:** `/handoff resume` (from this directory)

## Objective
<What we are ultimately trying to accomplish and why. The goal behind the task,
not just the task. 2–5 sentences. Include the definition of done.>

## Current state
<Where things stand right now. What works, what's half-done, what's broken.
Be honest about incompleteness. If mid-edit, say exactly where.>

## Files involved
| Path | Role / why it matters | State |
|------|----------------------|-------|
| `src/foo.ts` | Entry point; holds the X we're changing | modified, uncommitted |
| `src/bar.ts:42` | Where the new call must be wired in | not yet touched |
| `test/foo.test.ts` | Covers the behavior; currently 2 failing | failing |
<List every file a fresh session must read or edit. Include line anchors where
they pinpoint the work. Mark state: created / modified-uncommitted / needs-work /
reference-only / failing.>

## Decisions & rationale
<The decisions already made and WHY — so the next session doesn't relitigate
them. This is the memory /compact throws away. e.g. "Chose polling over webhooks
because the vendor's webhook auth is broken (confirmed in their docs). Do not
revisit unless that changes.">

## Tried & rejected (dead ends)
<Approaches attempted that did NOT work, and why — so they aren't repeated.
_None._ if nothing was ruled out yet.>

## Next steps
1. <Ordered, concrete, actionable. First thing to do on resume, then the next.>
   — **done when:** `<falsifiable check>`
2. ...
<Each step specific enough to act on without re-deriving. Reference file:line.

Every step MUST carry a `done when:` predicate — something a fresh session can
evaluate mechanically, with no judgment, to learn whether that step is already
finished. This is the load-bearing anti-loop device in the whole document: it is
what stops a later session from re-implementing work that shipped in the
meantime. Prefer, in this order:
  - a grep that hits: `rg 'persisted\(' src/lib/adapters/web/durability.ts`
  - a test that passes: `pnpm test -- schedule.test.ts` (names the new case)
  - a file that exists: `src/lib/ui/Notice.svelte` present
  - a commit touching a path: `git log --oneline -- src/lib/domain/loans.ts`
"Looks right", "the UI feels correct", or "reviewed" are not predicates. If a
step genuinely cannot be checked mechanically, write
`— **done when:** _manual — <exactly what to look at and what verdict means done>_`
so the reader knows the check is weak rather than assuming it is missing.>

## Gotchas & constraints
<Env quirks, non-obvious requirements, user preferences that bind this task
(e.g. "user said never commit without asking", "build needs NODE_OPTIONS=…",
"the flaky test is unrelated — ignore it").>

## Open questions
<Unresolved things needing a decision or user input. _None._ if all clear.>

## How to resume & verify
<Exact command(s) to get back to a working state, plus a quick check to confirm
the environment is as described — e.g. "run `npm test`; expect 2 failures in
foo.test.ts, everything else green". So the new session can detect drift.>
```

### 4. Close the loop on this project's older handoffs

A directory where every handoff reads `in-progress` forever is worse than having
no status field at all: it invites a future session to resume work that shipped
weeks ago. Writing a new handoff is the natural moment to reconcile the old ones,
because you have the current state in context right now.

```sh
~/.claude/skills/handoff/scripts/handoff-status.sh "$(basename "$PWD")"
```

That lists this project's handoffs with their measured drift, which is most of
the evidence you need. For each handoff older than the one you just wrote and still marked
`in-progress`, read its header, Objective and Next steps, then decide:

- **Its work has landed** (visible in `git log`, or its `done when:` predicates
  now hold) → set `**Status:** done` and add
  `**Closed:** <YYYY-MM-DD> — landed in <sha(s)/short description>.`
  **A closure with no resolvable sha is not a closure** — RESUME's triage will
  rightly refuse to honour it, so if you cannot name the commit, leave the
  handoff `in-progress` rather than stamping an unverifiable `done`.
- **Its thread continues in the handoff you just wrote** → set
  `**Status:** superseded` and fill `**Superseded by:** <new filename>`.
- **Still genuinely open on a different thread** → leave it untouched.
- **Can't tell cheaply** → leave it untouched and mention it when you report
  back. Guessing `done` is the one dangerous error here; guessing costs more
  than asking.

In **this** step, edit only those header fields. You are sweeping handoffs you
did not work on, so you know their state from the outside; rewriting a body you
only half understand corrupts a record you cannot reconstruct. Bringing a live
handoff's body up to date is a different act with different knowledge behind it —
that belongs to RESUME step 5, where the session doing the work makes the edit.

### 5. Report back

Print to the user:
- The absolute path written.
- A 2–3 line summary of what the handoff captures.
- Any older handoffs you stamped `done` or `superseded` (one line each), and any
  you couldn't classify.
- The exact resume instruction:
  > In a fresh session, from this directory, run `/handoff resume` — or point any session at the file: `read <path> and continue`.

Do **not** compact or clear the session yourself — that's the user's call.

### 6. Prune old handoffs (retention)

After writing the new handoff, opportunistically clean up stale ones so the
directory doesn't accumulate forever. The files are tiny (~5–10 KB), so this is
about clutter, not disk. Policy:

- Delete handoffs **older than 30 days**…
- …but **always keep the most recent handoff per project**, regardless of age,
  so `resume` never breaks for a long-dormant project.

Run the bundled script — do **not** hand-roll this. It is the only destructive
step in the skill, and the retention rules have sharp edges it already handles:
exact-project keying (`app` must never collide with `app-server`), no reliance on
`ls` (commonly aliased to `eza`, where `-t` is not time-sort and would yield an
empty "newest", deleting a project's only handoff), and age taken from the date
**in the filename** rather than mtime — stamping an old handoff `done` in step 4
touches its mtime, and an mtime-based rule would then keep closed handoffs forever
while ageing out live ones.

```sh
~/.claude/skills/handoff/scripts/handoff-prune.sh --dry-run   # preview
~/.claude/skills/handoff/scripts/handoff-prune.sh             # apply (30 days)
~/.claude/skills/handoff/scripts/handoff-prune.sh --days 60   # different window
```

It prints each file removed plus a one-line summary, and never touches a file
whose name doesn't match `<project>-YYYY-MM-DD-HHMM.md` — an unparseable name
can't be dated or attributed, so it is never a deletion candidate.

Pass the summary on to the user (one line). If the script is missing, **skip
pruning** and say so; letting the directory grow is harmless, while improvising a
delete loop is how an archive gets destroyed. If the user prefers a different
window, or no pruning at all, treat 30 days as the default rather than a rule.

---

## RESUME mode — reload a handoff in a fresh session

Goal: rehydrate the working state so you can continue as if you'd never lost context.

### 1. Locate the handoff

- If `$ARGUMENTS` names a path or filename after `resume`, use that (expand `~`;
  if only a filename, look in `~/.claude/handoffs/`).
- Otherwise **always run the listing** — never pick silently:

  ```sh
  ~/.claude/skills/handoff/scripts/handoff-status.sh "$(basename "$PWD")"
  ```

  Show it. If it holds one row, that's the handoff — say which you're taking and
  go on to triage. If it holds several, ask which. Auto-picking the newest is
  right often enough to be a trap: the newest may be closed while an older one is
  the live thread, which the `Status` and drift columns show at a glance.

  Don't hand-roll this lookup — the script already does exact-project matching
  (`app` never picks up `app-server`) and sorts on the in-filename timestamp,
  and a second implementation here would be a fourth copy of the same regex.
  If the script is missing, follow the by-hand spec in LIST mode step 1.
- If nothing matches this project, run it unfiltered, say which handoff you
  picked and that it belongs to another project. If the directory is empty, say
  so and stop.
- **A bare number always refers to the most recent listing shown in this
  session.** Never leave two differently-numbered listings live — if you showed
  an unfiltered listing in LIST mode and then a project-filtered one here, the
  filtered one is now the referent, so say so when you print it.

### 2. Staleness triage — BEFORE rehydrating or touching anything

Read the handoff document in full, then establish whether it still describes
reality. A handoff is a snapshot of a moving repo; the failure this step exists
to prevent is a fresh session cheerfully re-implementing work that already
shipped, because the document still says "in-progress". Run all four checks —
they are cheap, and none of them requires judgment.

1. **Status field — a hint, never a gate.** `superseded` may short-circuit: it
   is a pointer, not a claim about work, so verify the `Superseded by:` file
   exists, then send the user there. `done` may **not** short-circuit on its own
   word. Self-reported status is a cache of a measurement, and a cache with no
   staleness check is a lie with a timestamp — this whole triage exists because
   that field cannot be trusted, so it cannot also be the thing that ends the
   triage. Verify its receipt: a legal `done` carries `Closed: … landed in
   <sha>`, and `git cat-file -e <sha>^{commit}` must resolve. Receipt verified →
   report it closed and stop. Missing or unresolvable receipt → treat it as
   **suspect closure**, say so, and run checks 2–4 anyway. A wrongly-stamped
   `done` is precisely the error step 4 warns is the dangerous one; it is caught
   here or nowhere.

2. **Commit delta.** Take `Base commit:` from the header (on older handoffs
   without that field, fall back to the short sha in the `Branch:` line):

   ```sh
   base=<sha from the handoff>
   git log --oneline "$base"..HEAD 2>/dev/null | cat        # what landed since
   git diff --stat "$base"..HEAD -- <each path in Files involved> | cat
   ```

   An empty log means the repo has not moved and the handoff is current. Commit
   subjects that match the Objective, or a diffstat touching the Files involved,
   are strong evidence the work landed without the document being updated.

3. **Path existence.** Confirm every path in the Files involved table still
   exists. A missing one means the tree was refactored under the handoff — its
   line anchors and next steps are suspect *wholesale*, not just on that row.

4. **`done when:` predicates.** Evaluate the predicate on each Next step, in
   order. This is the direct test for "already implemented" — a step whose
   predicate already holds is finished, no matter who finished it.

Then classify the handoff and **say the verdict out loud** before anything else:

| Verdict | Signal | What to do |
|---|---|---|
| **Current** | No commits since base; paths exist; no predicate holds | Rehydrate (step 3) and continue as written. |
| **Drifted** | Repo moved, but the objective's predicates are still unmet | Rehydrate, then re-derive the affected steps against the current tree before acting. State what moved. |
| **Partly done** | Some predicates hold, some don't | Resume from the first unmet step. State explicitly which steps you are skipping and the evidence for each. |
| **Already implemented** | All predicates hold, or a commit plainly delivers the objective | **Stop.** Report the evidence (shas + subjects), do not start work, and ask the user whether anything remains. Then **stamp it closed here** — see below. |
| **Unverifiable** | No base sha, no predicates (pre-triage handoff), or not a git repo | Say so plainly, fall back to reading the files and judging by hand, and warn the user the check was weak. |

Never resolve an ambiguous verdict by starting work. The cost of asking is one
message; the cost of redoing work that already landed is a whole session — and
if the handoff is then rewritten from that session, the loop repeats.

**RESUME is the right place to close a handoff, and the only place that can do it
from evidence.** On an **Already implemented** verdict you are holding the shas
and the satisfied predicates, so offer to stamp `**Status:** done` +
`**Closed:** <YYYY-MM-DD> — landed in <sha>` right here. Once closed the document
is frozen — it stops describing a present and becomes a record, so step 5's
updating no longer applies. WRITE step 4 is the opportunistic sweep for handoffs nobody
resumed; without this, a project whose work simply finished is never revisited
and its docs read `in-progress` forever — the very failure this design exists to
end, merely narrowed.

### 3. Rehydrate

- **Re-read the files** listed in "Files involved" (at least the ones marked
  modified / needs-work / failing) so their *current* contents are in context —
  the handoff describes them but you must load the real thing.
- Run the "How to resume & verify" check and compare against the described
  state. Also confirm the git branch matches the handoff's `Branch:` line.

### 4. Brief the user, then stand ready

- Lead with the triage verdict and any drift: a differing branch, files changed
  since the base commit, predicates that already hold, or a verify check that
  disagrees with "Current state".
- Then give a short briefing: the objective, where things actually stand now,
  and the first *unmet* next step. Ask for a go-ahead (or just proceed if that
  step is unambiguous, non-destructive, and the verdict was **Current**).

### 5. Keep the handoff current as you work

**A handoff you are actively working is a live document — update it.** Writing a
whole new handoff for the same thread just to record progress is the wrong move:
it splits one thread across two files, and the reader then has to work out which
is authoritative. Update in place, and write a fresh handoff only when the topic
genuinely changes.

Do this when you finish a work session on it, when a next step lands, or when a
decision is made — not after every edit.

**Re-anchor the header** (this is what keeps triage honest):

- `**Base commit:**` → the current `git rev-parse HEAD`. Without this, drift is
  measured from a commit the doc no longer describes and grows forever; with it,
  drift means "moved since anyone last looked", which is the question triage asks.
- `**Updated:** <YYYY-MM-DD HH:MM> — <one line on what changed>`.
- `**Branch:**` if it moved.

**Bring these sections up to date** — they describe the present, and a stale
present is the whole disease:

- **Current state** — what is true now, not what was true when written.
- **Files involved** — add what you touched, re-anchor line numbers that moved,
  update the `State` column, drop what turned out irrelevant.
- **Next steps** — delete completed steps, or mark them `— DONE <sha>`. Re-derive
  the rest against the tree as it stands. Add steps the work surfaced.
- **Open questions** — remove answered ones (record the answer under Decisions),
  add new ones.

**Add to these, don't overwrite them** — they are the memory `/compact` throws
away, and their value is cumulative:

- **Objective** — only if scope genuinely changed, and say that it changed.
- **Decisions & rationale** — append. A decision that was reversed gets a line
  saying so and why; deleting it invites relitigating the same argument.
- **Tried & rejected** — append only. A dead end deleted is a dead end someone
  walks into again.

The distinction throughout: **sections describing the present get corrected;
sections recording the past accrete.** A handoff whose Next steps still list
finished work is exactly the failure this skill exists to prevent — and it fails
the same way whether the staleness came from nobody updating it or from a rule
against updating it.

---

## Notes

- Two scripts, both honouring `HANDOFF_DIR` (which is how to test them against
  fixtures instead of the real archive), both assuming the skill is reachable at
  `~/.claude/skills/handoff/` — clone the repo anywhere and symlink it there:
  `handoff-status.sh [project]` is the read-only listing behind LIST mode, RESUME
  step 1 and WRITE step 4; `handoff-prune.sh [--days N] [--dry-run]` is the
  retention policy behind WRITE step 6.
- **Executable logic belongs in `scripts/`, never in a fenced block in this file.**
  Slash-command argument substitution rewrites a `$` followed by a digit inside
  this document (a positional token) with the invocation's own arguments before
  the agent ever reads it — which is why this sentence spells it out rather than
  writing one. Shell here must also be re-transcribed into a tool call rather
  than executed byte-exact. A file in `scripts/` is immune to both and can be
  tested against fixtures. Keep what remains inline short, positional-free and
  non-destructive: the next `rm` that lands in this document is the next archive
  wipe.
- **Read a handoff as a claim about the past; maintain it as a description of the
  present.** Those are two stances, not a contradiction. A reader must never
  trust it without testing — that is what `Base commit:`, the `done when:`
  predicates and RESUME's triage are for. A session actually working the thread
  must keep it true (RESUME step 5), re-anchoring `Base commit:` as it goes.
  Once `Status` is `done` or `superseded` it stops being a present and freezes
  into a record.
  Whenever you touch this skill, keep those three in sync — a predicate-less
  handoff is one a future session cannot tell apart from unfinished work, and a
  `Status` accepted without its `Closed:` sha is the same failure wearing a
  label.
- Handoffs written before the triage fields existed have no `Base commit:` and no
  predicates. Treat them as **Unverifiable**, fall back to the short sha on the
  `Branch:` line, and tell the user the check was weak.
- This is not a substitute for the user's own review — a handoff records state,
  it doesn't commit, push, or change anything in the repo.
