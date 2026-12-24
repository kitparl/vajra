# Shared by deploy.sh, backup.sh and restore.sh (0045, 0046); sourced, never run.
# shellcheck shell=bash
umask 077

HOME_DIR="${VAJRA_HOME:-/opt/vajra}"
RELEASES="$HOME_DIR/releases"
BACKUPS="$HOME_DIR/backups"
CURRENT="$HOME_DIR/current" # symlink to the release that runs
# Compose runs from this copy. Containers keep pointing at the folder they were created from, and a release
# folder is deleted one day; after that they could not start again, not even after a reboot.
ACTIVE="$HOME_DIR/active"
OWN=(core-service risk-service gateway-bff signal-service ui)

say() { echo "$(date -u +%H:%M:%S) $*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

compose() {
  docker compose -f "$ACTIVE/infra/compose/compose.yaml" --env-file "$HOME_DIR/.env" --env-file "$CURRENT/versions.env" "$@"
}

current_version() { # empty before the first deploy
  if [[ -L "$CURRENT" ]]; then basename "$(readlink "$CURRENT")"; fi
}

switch_to() {
  mkdir -p "$ACTIVE"
  cp -R "$RELEASES/$1/infra" "$ACTIVE/" # overwrites in place, so folders that are mounted stay mounted
  chmod -R a+rX "$ACTIVE/infra"         # read inside containers by users other than root; holds no secret
  ln -sfn "releases/$1" "$CURRENT"
}

take_lock() { # $1 = seconds to wait. A script started by one that holds the lock gets VAJRA_LOCKED=1.
  [[ -z "${VAJRA_LOCKED:-}" ]] || return 0
  exec 9>"$HOME_DIR/.deploy.lock"
  flock -w "$1" 9 || return 1
  export VAJRA_LOCKED=1
}

missing_migrations() { # migrations in release $1 that release $2 does not have
  LC_ALL=C comm -23 "$RELEASES/$1/migrations.txt" "$RELEASES/$2/migrations.txt"
}

wait_healthy() { # $1 = seconds, then service names
  local deadline=$((SECONDS + $1)) service id state restarts
  shift
  for service in "$@"; do
    while true; do
      id="$(compose ps -aq "$service" 2>/dev/null)" || id=""
      state="missing"; restarts=0
      if [[ -n "$id" ]]; then
        read -r state restarts <<<"$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.RestartCount}}' "$id")"
      fi
      [[ "$state" == healthy ]] && break
      if (( restarts >= 5 )); then say "check failed: $service keeps restarting"; return 1; fi
      if (( SECONDS > deadline )); then say "check failed: $service is $state"; return 1; fi
      sleep 2
    done
  done
}

start_postgres() {
  compose up -d --no-build postgres >/dev/null 2>&1 && wait_healthy 60 postgres
}

restore_into_new_database() { # $1 = dump, $2 = counts.sql, then the command that runs a program in a postgres container
  local dump="$1" counts_sql="$2" found
  shift 2
  "$@" psql -qU postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS vajra_restore' -c 'CREATE DATABASE vajra_restore' </dev/null &&
    "$@" pg_restore -U postgres -d vajra_restore --exit-on-error < "$dump" &&
    found="$("$@" psql -qAtU postgres -d vajra_restore < "$counts_sql")" || return 1
  if ! diff "${dump%.dump}.counts" - <<<"$found"; then
    say "check failed: the restored tables differ from the backup (< backup, > restored)"
    return 1
  fi
}
