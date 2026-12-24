#!/usr/bin/env bash
# Dumps the database into backups/, with row counts and a hash (0046). Runs on the VPS.
# Usage: backup.sh daily | pre-restore | pre-deploy <from> <to>
# A file named *.dump is always complete: it gets that name last. Old backups go only after a success.
set -euo pipefail
SELF="$(cd "$(dirname "$0")" && pwd -P)"
. "$SELF/lib.sh"

KEEP_DAILY=14
PRE_DEPLOY_DAYS=14

take_lock 900 || fail "a deploy or restore has been running for 15 minutes, no backup made"
version="$(current_version)"
[[ -n "$version" ]] || fail "nothing is deployed yet"
time="$(date -u +%Y%m%dT%H%M%SZ)"
case "${1:-}" in
  daily | pre-restore) name="$1-$time-v$version" ;;
  pre-deploy) name="pre-${2:?from}-to-${3:?to}-$time" ;;
  *) fail "usage: backup.sh daily | pre-restore | pre-deploy <from> <to>" ;;
esac

remove_backup() { rm -f "${BACKUPS:?}/${1:?}.dump" "${BACKUPS:?}/${1:?}.counts" "${BACKUPS:?}/${1:?}.sha256"; }

mkdir -p "$BACKUPS"
work="$(mktemp -d "$BACKUPS/.work-XXXXXX")"
trap 'rm -rf "${work:?}"' EXIT
start_postgres || fail "postgres does not run, no backup made"
if ! cat "$SELF/dump.sql" "$SELF/counts.sql" | compose exec -T postgres psql -qAtU postgres -d vajra > "$work/dump" 2> "$work/messages"; then
  grep -v '^count|' "$work/messages" >&2 || true
  fail "no backup made"
fi
grep '^count|' "$work/messages" > "$work/counts" || fail "no tables were counted, no backup made"
compose exec -T postgres pg_restore --list < "$work/dump" >/dev/null || fail "the dump is not readable, no backup made"

mv "$work/dump" "$work/$name.dump"
(cd "$work" && sha256sum "$name.dump") > "$work/sha256"
mv "$work/counts" "$BACKUPS/$name.counts"
mv "$work/sha256" "$BACKUPS/$name.sha256"
mv "$work/$name.dump" "$BACKUPS/$name.dump"

for file in $(cd "$BACKUPS" && ls | grep '^daily-.*[.]dump$' | head -n "-$KEEP_DAILY"); do remove_backup "${file%.dump}"; done
for file in $(find "$BACKUPS" -maxdepth 1 -name 'pre-*.dump' -mtime "+$PRE_DEPLOY_DAYS"); do
  file="$(basename "$file" .dump)"
  # still the way back to a release that is kept
  if [[ "$file" =~ ^pre-([0-9.]+)-to- && -d "$RELEASES/${BASH_REMATCH[1]}" ]]; then continue; fi
  remove_backup "$file"
done
echo "$BACKUPS/$name.dump"
