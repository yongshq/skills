#!/usr/bin/env bash
# handoff-status — list every handoff doc with a machine-derived staleness signal.
#
# Prints one block per handoff: the header facts it declares about itself
# (project, when written, Status) plus the one fact it CANNOT declare — how far
# the repo has moved since its Base commit. That drift column is the whole point:
# a document says "in-progress" forever, but "47 commits since" is checkable.
#
# Deliberately alias-free and non-interactive: `ls` is commonly aliased (eza),
# and the agent's Bash tool cannot answer a prompt, so anything that blocks on a
# keystroke would hang. The caller picks from the numbering afterwards.
#
# Usage:  handoff-status.sh [project]        # optional exact-project filter
# Env:    HANDOFF_DIR (default ~/.claude/handoffs)

set -uo pipefail

DIR="${HANDOFF_DIR:-$HOME/.claude/handoffs}"
FILTER="${1:-}"
TAB=$'\t'

if [ ! -d "$DIR" ]; then
  echo "No handoffs directory at $DIR — nothing to list."
  exit 0
fi

# One awk pass over the directory emits "<stamp><TAB><path>", so the sort key is
# derived ONCE here and the render loop never re-parses it.
#
# Sort on the TIMESTAMP alone, not the whole filename: the leading project name
# would otherwise group by project and bury the genuinely newest handoff under an
# alphabetically-later project's old one. Stamps are zero-padded, so lexical
# order is chronological. Newest first — it is almost always the one wanted.
# A name that doesn't match the convention still lists, sorted last.
files=$(find "$DIR" -maxdepth 1 -name '*.md' -type f 2>/dev/null |
  awk -F/ '{
    n = $NF
    s = match(n, /-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}\.md$/) ? substr(n, RSTART + 1, 15) : "0000-00-00-0000"
    print s "\t" $0
  }' | sort -r)

if [ -z "$files" ]; then
  echo "No handoffs in $DIR — nothing to list."
  exit 0
fi

now=$(date +%s)

# Pull a header field's value: everything after "**<label>:**" on its first
# occurrence, cut at the "·" separator, with markdown/backticks stripped.
meta() {
  sed -n "s/.*\*\*$2:\*\*[[:space:]]*//p" "$1" 2>/dev/null | head -1 |
    sed 's/·.*//; s/`//g; s/\*\*//g; s/^[[:space:]]*//; s/[[:space:]]*$//'
}

# Days between a YYYY-MM-DD date and today. BSD date first (macOS), GNU second.
age_days() {
  local d="$1" when
  when=$(date -j -f '%Y-%m-%d' "$d" +%s 2>/dev/null) ||
    when=$(date -d "$d" +%s 2>/dev/null) || { echo "?"; return; }
  echo $(((now - when) / 86400))
}

# Truncate with an ellipsis. Pure bash on purpose: awk's substr() slices BYTES,
# so a title cut mid-UTF-8-sequence emits a dangling lead byte and renders as a
# corrupted glyph. Handoff titles are prose and routinely non-ASCII.
trunc() { # trunc <text> <width>
  if [ "${#1}" -gt "$2" ]; then printf '%s…' "${1:0:$(($2 - 1))}"; else printf '%s' "$1"; fi
}

n=0
printf '%s\n' "Handoffs in $DIR"
printf '%s\n' "────────────────────────────────────────────────────────────────────────────"

while IFS="$TAB" read -r stamp f; do
  [ -n "$f" ] || continue
  base_name=${f##*/} # builtin basename

  # A file not matching the naming convention still gets listed — it may be a
  # hand-written note worth seeing — but says so instead of rendering blanks.
  if [ "$stamp" = '0000-00-00-0000' ]; then
    project='(unnamed)'
    written='unknown — filename is not <project>-YYYY-MM-DD-HHMM.md'
  else
    project=${base_name%-"$stamp".md} # exact: `app` never picks up `app-server`
    date_part=${stamp%-*}
    time_part=${stamp##*-}
    written=$(printf '%s %s:%s (%sd ago)' "$date_part" "${time_part:0:2}" "${time_part:2:2}" "$(age_days "$date_part")")
  fi

  [ -n "$FILTER" ] && [ "$project" != "$FILTER" ] && continue

  title=$(sed -n '1s/^#[[:space:]]*Handoff:[[:space:]]*//p' "$f")
  [ -n "$title" ] || title=$(sed -n '1s/^#[[:space:]]*//p' "$f")
  [ -n "$title" ] || title="$base_name"

  status=$(meta "$f" 'Status')
  [ -n "$status" ] || status='(none declared)'
  superseded=$(meta "$f" 'Superseded by')

  # A live handoff is expected to be revised in place, so "written" alone
  # misreads its age: one written a month ago and updated today is current.
  updated=$(meta "$f" 'Updated')
  case "$updated" in '' | _Never*) updated='' ;; esac

  # Base commit, with a fallback to the short sha embedded in an older
  # pre-triage "Branch: main @ 3a82031" line.
  sha=$(meta "$f" 'Base commit' | grep -oE '[0-9a-f]{7,40}' | head -1)
  if [ -z "$sha" ]; then
    sha=$(meta "$f" 'Branch' | grep -oE '[0-9a-f]{7,40}' | head -1)
  fi

  cwd=$(meta "$f" 'CWD')
  cwd="${cwd/#\~/$HOME}"

  # The drift signal. Ask the real question FIRST and classify only on failure —
  # the happy path then pays for one git call instead of three, and the probes
  # that tell the failure states apart run only when there is a failure to tell
  # apart. Anything uncomputable says why: an unknown must never read as
  # "current", so the initialiser below is the deliberate last resort.
  drift='? unverifiable'
  if [ -z "$sha" ]; then
    drift='? no base commit'
  elif [ -z "$cwd" ] || [ ! -d "$cwd" ]; then
    drift='? cwd missing'
  elif count=$(git -C "$cwd" rev-list --count "${sha}..HEAD" 2>/dev/null); then
    if [ "$count" = "0" ]; then
      drift='0 commits since — repo unmoved'
    else
      drift="$count commit(s) since base"
    fi
  elif ! git -C "$cwd" rev-parse --git-dir >/dev/null 2>&1; then
    drift='? not a git repo'
  elif ! git -C "$cwd" cat-file -e "${sha}^{commit}" 2>/dev/null; then
    drift='? base sha unknown'
  fi

  n=$((n + 1))
  printf '\n [%d] %s\n' "$n" "$(trunc "$title" 68)"
  printf '     project %-14s written %s\n' "$project" "$written"
  printf '     status  %-30s drift %s\n' "$(trunc "$status" 30)" "$drift"
  [ -n "$updated" ] && printf '     updated %s\n' "$(trunc "$updated" 66)"
  [ -n "$superseded" ] && [ "$superseded" != "_None._" ] && printf '     superseded by %s\n' "$superseded"
  printf '     %s\n' "$f"
done <<<"$files"

printf '\n────────────────────────────────────────────────────────────────────────────\n'
if [ "$n" -eq 0 ]; then
  echo "No handoffs matched project '$FILTER'."
else
  printf '%d handoff(s). Drift is measured, Status is only self-reported —\n' "$n"
  printf 'a nonzero drift on an "in-progress" doc means run the staleness triage.\n'
fi
