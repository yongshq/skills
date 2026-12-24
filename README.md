# yong-skills

My personal collection of AI agent skills. Each skill is a **portable,
agent-agnostic method** (plain markdown) plus a thin **per-agent adapter**, so
the same skill works in Claude Code, Codex, and other agents from one source of
truth.

## Layout

```
skills/<name>/
├── SKILL.md        # Claude Code adapter (frontmatter + points at the method)
├── <name>.md       # the portable method — no tool names, no vendor syntax
└── README.md       # what it does + how to use it in other agents
```

`.claude-plugin/plugin.json` lists every skill so the set can be installed as a
Claude Code plugin.

## Skills

| Skill | Invoke | What it does |
|-------|--------|--------------|
| `feasibility` | `/feasibility <idea>` | Stress-tests an idea before you build it — honest verdict, prioritized caveats/risks, suggestions, always-on alternatives, and a decisive recommendation. |
| `parallel-work` | `/parallel-work <task>` | Starts parallel work — creates a fresh `type/kebab-name` branch in an isolated linked git worktree before touching any files, sets it up (deps, env), and hands off. |
| `finance-audit` | `/finance-audit <target>` | Audits a money-handling app as an accounting/consumer-finance expert — is every number *true* (identity, integer money, interest, date buckets, idempotent recurrence), and does the model survive a real household's year? Ranked findings with triggering scenarios; never edits source. |
| `handoff` | `/handoff` · `/handoff list` · `/handoff resume` | Writes a cross-session handoff richer than `/compact` — goal, files, decisions, dead ends, next steps — anchored to a base commit so a later session can *measure* whether the work already landed instead of redoing it. Lists every handoff with its drift; prunes old ones. |
| `herald` | `/herald` · "herald this" | Renders a markdown work file (or a JSON block list) as one consistent HTML page in the browser: a floating timeline of its dated sections, editable draft boxes with copy buttons, facts, stat tiles, before/after images, and video. Re-rendering refreshes the already-open tab instead of opening a new one; on macOS pages open in Microsoft Edge Dev. Python 3 standard library only, no install. |

## Install

### Local (symlink) — active on this machine
Each skill folder is symlinked into `~/.claude/skills/`, so edits in this repo
are live immediately:

```sh
ln -s "$PWD/skills/feasibility" ~/.claude/skills/feasibility
```

### As a Claude Code plugin (any machine)
Once this repo is on GitHub:

```sh
# in Claude Code
/plugin marketplace add yongshq/skills
/plugin install yong-skills@yongshq
```

Install at user scope (the default) to make every skill available in all
projects and future sessions.

### Other agents (Codex, Gemini CLI, Cursor, …)
The method files (`skills/<name>/<name>.md`) are pure markdown with no
vendor-specific syntax. Point the agent's rules/context at them, or paste them
in. See each skill's own `README.md` for per-agent recipes, and `AGENTS.md` for
repo-level context.

## Adding a new skill

1. `mkdir skills/<name>` and write `<name>.md` (the portable method).
2. Add a thin `SKILL.md` adapter that reads `<name>.md`.
3. Add a row to the table above.

Anything under `skills/` is auto-discovered by the plugin — no manifest edit
needed.
