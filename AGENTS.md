# AGENTS.md — yong-skills

This repo is a collection of agent skills. Each skill lives in `skills/<name>/`
and has a portable method file (`skills/<name>/<name>.md`) written in plain,
vendor-neutral markdown — that file is the source of truth.

If you are an agent working in a repo that has installed one of these skills,
apply the relevant method file when its trigger matches. Currently available:

- **feasibility** (`skills/feasibility/feasibility.md`) — when the user floats an
  idea and wants it pressure-tested ("can I build X", "is it feasible to…"),
  apply the feasibility-review method: honest verdict, prioritized caveats/risks,
  implementation suggestions, always-on alternatives, and a decisive
  recommendation (their idea or one of the alternatives). Grill, don't cheerlead.
- **herald** (`skills/herald/herald.md`): when the user says "herald this",
  "herald it", "open the herald page for this" or "show me", or wants the
  current work shown as a page, keep the work's markdown file up to date and run
  `python3 skills/herald/herald.py <file.md>` (add `--open` when they asked to
  see it; "herald this" always asks to see it). It renders one consistent HTML
  page with a timeline of the file's dated sections and refreshes the
  already-open tab on re-render. Several files or a folder render as a booklet
  ("herald these", "herald this folder", "herald X's reports"): pass them all
  in one run. Never hand-write the HTML. To open a dev server for the user to
  test ("open the dev server", "show me the app in the browser", "tab group"),
  run `python3 skills/herald/herald.py --open-url URL --group <project>`,
  never a bare `open`.
