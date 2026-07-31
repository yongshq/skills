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
