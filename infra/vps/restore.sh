#!/usr/bin/env bash
# Puts the database back to a backup and runs the given version on it (0046). Runs on the VPS.
# Usage: /opt/vajra/current/restore.sh <version> <dump>
# Everything written after the dump leaves the live database; a pre-restore dump of it is made first.
set -euo pipefail
SELF="$(cd "$(dirname "$0")" && pwd -P)"
. "$SELF/lib.sh"

VERSION="${1:?usage: restore.sh <version> <dump>}"
DUMP="${2:?usage: restore.sh <version> <dump>}"
postgres() { compose exec -T postgres "$@"; }
sql() { postgres psql -qAtU postgres -v ON_ERROR_STOP=1 "$@" </dev/null; }

take_lock 0 || fail "a deploy or backup is running"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && -s "$RELEASES/$VERSION/migrations.txt" ]] || fail "$VERSION is not in $RELEASES"
[[ "$DUMP" == *.dump && -s "$DUMP" && -s "${DUMP%.dump}.counts" ]] || fail "$DUMP or its .counts file is missing"
DUMP="$(cd "$(dirname "$DUMP")" && pwd)/$(basename "$DUMP")"
(cd "$(dirname "$DUMP")" && sha256sum --status -c "$(basename "$DUMP" .dump).sha256") || fail "the hash of $DUMP is wrong, use another copy"

# The version that wrote the dump is in its name; the target must know all of its migrations.
name="$(basename "$DUMP")"
made_by=""
if [[ "$name" =~ ^pre-([0-9]+\.[0-9]+\.[0-9]+)-to- || "$name" =~ -v([0-9]+\.[0-9]+\.[0-9]+)\.dump$ ]]; then made_by="${BASH_REMATCH[1]}"; fi
if [[ -n "$made_by" && -d "$RELEASES/$made_by" ]]; then
  [[ -z "$(missing_migrations "$made_by" "$VERSION")" ]] || fail "the dump is from $made_by, which has migrations that $VERSION does not know"
else
  echo "WARNING: cannot compare migrations, release ${made_by:-unknown} of this dump is gone"
fi
start_postgres || fail "postgres does not run"
postgres pg_restore --list < "$DUMP" >/dev/null || fail "$DUMP is not readable"

echo "Restore $name (written by ${made_by:-unknown}) and run $VERSION. Now running: $(current_version)."
echo "Data written after the dump leaves the live database."
read -r -p "Type RESTORE to go on: " answer || true
[[ "$answer" == RESTORE ]] || fail "not confirmed, nothing was changed"

give_up() {
  compose start "${OWN[@]}" >/dev/null 2>&1 || true
  fail "$1; the live database was not changed and the services were started again"
}
compose stop "${OWN[@]}" >/dev/null 2>&1 || give_up "could not stop the services"
saved="$("$SELF/backup.sh" pre-restore)" || give_up "could not save the present data"
say "present data saved: $saved"
restore_into_new_database "$DUMP" "$SELF/counts.sql" compose exec -T postgres || give_up "the restore failed"

sql -c 'DROP DATABASE IF EXISTS vajra_old' || give_up "could not remove an old copy"
sql -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('vajra', 'vajra_restore')" >/dev/null || true
sql --single-transaction -c 'ALTER DATABASE vajra RENAME TO vajra_old' -c 'ALTER DATABASE vajra_restore RENAME TO vajra' ||
  give_up "could not switch the databases"
say "database switched, the previous one is vajra_old"

switch_to "$VERSION"
# rights on the database itself are not part of a dump
postgres bash -c "$(cat "$ACTIVE/infra/postgres/init/01-roles-and-schemas.sh")" </dev/null >/dev/null 2>&1 ||
  fail "could not set the database rights; the previous database is vajra_old"
"$RELEASES/$VERSION/deploy.sh" "$VERSION" ||
  fail "the data is restored, but $VERSION does not pass its checks; the previous database is vajra_old"
sql -c 'DROP DATABASE vajra_old'
say "OK: $VERSION runs on $name"
