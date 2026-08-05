#!/usr/bin/env bash
# handoff-prune — retention for the handoffs directory.
#
# Policy: delete handoffs older than N days (default 30), but ALWAYS keep the
# most recent handoff per exact project regardless of age, so `/handoff resume`
# never breaks for a long-dormant project. "Exact" matters: `app` must never be
# treated as the same project as `app-server`.
#
# This is the one destructive piece of the handoff skill, which is why it lives
# in a file rather than in SKILL.md. Shell fenced inside that document is subject
# to slash-command argument substitution — `/handoff list` once rewrote an awk
# `newest[p]=$0` into `newest[p]=list`, emptying the keep-list so that every aged
# handoff, including each project's newest, was deleted. A script is immune and
# can be tested against fixtures (see HANDOFF_DIR).
#
# Age comes from the DATE IN THE FILENAME, not the file's mtime. Handoff headers
# get stamped `done`/`superseded` long after they are written, and mtime-based
# retention would read that edit as "recently active" and keep a closed handoff
# forever, while a genuinely current one that nobody touched aged out.
#
# Alias-free by construction: no `ls` (commonly aliased to eza, where -t is not
# time-sort and silently returns nothing — which here would mean "no newest to
# keep", i.e. deleting a project's only handoff).
#
# Usage:
#   handoff-prune.sh [--days N] [--dry-run]
# Env:
#   HANDOFF_DIR   directory to prune (default ~/.claude/handoffs)

set -uo pipefail

DIR="${HANDOFF_DIR:-$HOME/.claude/handoffs}"
DAYS=30
DRY=0
TAB=$'\t'

usage() {
  sed -n '2,12p' "$BASH_SOURCE" | sed 's/^# \{0,1\}//'
  echo
  echo "Usage: $(basename "$BASH_SOURCE") [--days N] [--dry-run]"
}

while [ $# -gt 0 ]; do
  case "$1" in
    # Guard the arity: a bare trailing `--days` leaves only one argument, and
    # `shift 2` then fails WITHOUT shifting, so the loop would spin on the same
    # argument forever. A hang is the worst failure mode here — this script is
    # invoked by an agent whose shell cannot be interrupted.
    --days)
      [ $# -ge 2 ] || { echo "handoff-prune: --days needs a value" >&2; exit 2; }
      DAYS="$2"
      shift 2
      ;;
    --days=*) DAYS="${1#*=}"; shift ;;
    --dry-run | -n) DRY=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "handoff-prune: unknown option '$1'" >&2; exit 2 ;;
  esac
done

case "$DAYS" in
  '' | *[!0-9]*) echo "handoff-prune: --days needs a whole number (got '$DAYS')" >&2; exit 2 ;;
esac

[ -d "$DIR" ] || { echo "No handoffs directory at $DIR — nothing to prune."; exit 0; }

now=$(date +%s)

# YYYY-MM-DD -> epoch. BSD date (macOS) first, GNU second.
epoch_of() {
  date -j -f '%Y-%m-%d' "$1" +%s 2>/dev/null || date -d "$1" +%s 2>/dev/null
}

rows=$(mktemp)
trap 'rm -f "$rows"' EXIT INT TERM # no scratch left behind on any path
unnamed=0    # filename does not follow the convention
undateable=0 # follows the shape, but the date in it is not a real date

# Pass 1 — parse every candidate into "project<TAB>stamp<TAB>path".
# A filename that does not match the convention is NEVER a deletion candidate:
# it cannot be dated or attributed to a project, and guessing would risk
# destroying something hand-written.
while IFS= read -r f; do
  [ -n "$f" ] || continue
  b=$(basename "$f")
  stamp=$(echo "$b" | sed -nE 's/^.*-([0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4})\.md$/\1/p')
  if [ -z "$stamp" ]; then
    unnamed=$((unnamed + 1))
    continue
  fi
  proj=${b%-"$stamp".md}
  printf '%s%s%s%s%s\n' "$proj" "$TAB" "$stamp" "$TAB" "$f" >>"$rows"
done <<<"$(find "$DIR" -maxdepth 1 -name '*.md' -type f 2>/dev/null)"

if [ ! -s "$rows" ]; then
  echo "No dated handoffs in $DIR — nothing to prune."
  [ "$unnamed" -gt 0 ] && echo "($unnamed file(s) skipped: filename is not <project>-YYYY-MM-DD-HHMM.md)"
  exit 0
fi

# Pass 2 — walk the rows sorted by project ascending, stamp DESCENDING. That
# ordering makes the first row of each project group its newest, observable
# inline with one comparison, so the keep-list is never materialised: a separate
# temp file plus a `grep` per candidate would only re-derive what this sort has
# already computed. Stamps are zero-padded, so lexical order is chronological.
cutoff=$((now - DAYS * 86400))
prev=''
kept_newest=0
deleted=0
while IFS="$TAB" read -r proj stamp path; do
  [ -n "$path" ] || continue
  if [ "$proj" != "$prev" ]; then
    prev="$proj"
    kept_newest=$((kept_newest + 1))
    continue # a project's newest is kept at any age
  fi
  day=${stamp%-*}
  when=$(epoch_of "$day")
  if [ -z "$when" ]; then
    undateable=$((undateable + 1))
    continue
  fi
  if [ "$when" -lt "$cutoff" ]; then
    # Count only what actually went: a failed rm reported as a deletion would
    # tell the user their directory is tidier than it is.
    if [ "$DRY" -eq 1 ]; then
      echo "would delete  $path"
      deleted=$((deleted + 1))
    elif rm -- "$path"; then
      echo "deleted  $path"
      deleted=$((deleted + 1))
    else
      echo "handoff-prune: could not delete $path" >&2
    fi
  fi
done <<<"$(sort -t"$TAB" -k1,1 -k2,2r "$rows")"

if [ "$deleted" -eq 0 ]; then
  echo "Nothing to prune: no handoff is both older than ${DAYS}d and not its project's newest."
else
  verb=$([ "$DRY" -eq 1 ] && echo 'would be removed' || echo 'removed')
  echo "${deleted} handoff(s) $verb (older than ${DAYS}d)."
fi
echo "Kept: ${kept_newest} newest-per-project."
# Two distinct reasons, reported distinctly — telling someone their filename is
# malformed when the real problem is an impossible date sends them to the wrong fix.
[ "$unnamed" -gt 0 ] && echo "Skipped ${unnamed} file(s): filename is not <project>-YYYY-MM-DD-HHMM.md — never deletion candidates."
[ "$undateable" -gt 0 ] && echo "Skipped ${undateable} file(s): the date in the filename is not a real date — never deletion candidates."
exit 0
