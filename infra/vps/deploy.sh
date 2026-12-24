#!/usr/bin/env bash
# Deploys a version that release-vps.sh has sent, or goes back to an older one (0045). Runs on the VPS.
# Usage: /opt/vajra/releases/<version>/deploy.sh <version>
# Exit 0: the version runs and passed every check. Exit 1: it does not; the last lines say what runs now.
set -euo pipefail
umask 077

HOME_DIR="${VAJRA_HOME:-/opt/vajra}"
TARGET="${1:?usage: deploy.sh <version>}"
RELEASES="$HOME_DIR/releases"
CURRENT="$HOME_DIR/current" # symlink to the release that runs
# Compose runs from this copy. Containers keep pointing at the folder they were created from, and a release
# folder is deleted one day; after that they could not start again, not even after a reboot.
ACTIVE="$HOME_DIR/active"
OWN=(core-service risk-service gateway-bff signal-service ui)
LONG_RUNNING=(postgres kafka redis "${OWN[@]}")
KEEP_OLDER=2 # besides the version that runs
HEALTH_SECONDS=300
QUOTE_SECONDS=90
MAX_MEMORY_PERCENT=90

say() { echo "$(date -u +%H:%M:%S) $*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

compose() {
  docker compose -f "$ACTIVE/infra/compose/compose.yaml" --env-file "$HOME_DIR/.env" --env-file "$CURRENT/versions.env" "$@"
}
switch_to() {
  mkdir -p "$ACTIVE"
  cp -R "$RELEASES/$1/infra" "$ACTIVE/" # overwrites in place, so folders that are mounted stay mounted
  chmod -R a+rX "$ACTIVE/infra"         # read inside containers by users other than root; holds no secret
  ln -sfn "releases/$1" "$CURRENT"
}
record() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) from=${previous:-none} to=$TARGET result=$1 seconds=$SECONDS" >> "$HOME_DIR/history.log"; }
missing_migrations() { # migrations in release $1 that release $2 does not have
  LC_ALL=C comm -23 "$RELEASES/$1/migrations.txt" "$RELEASES/$2/migrations.txt"
}

restore_help() { # $1 = version to go back to
  local dump
  dump="$(ls -t "$HOME_DIR/backups/pre-$1-to-"*.dump 2>/dev/null | head -n 1 || true)"
  echo "To run $1 again, restore the database from before the migration first: docs/knowledge/0045, \"Restore\"."
  echo "Everything written after that dump is lost. Dump: ${dump:-none found}"
}

dump_database() {
  local file
  file="$HOME_DIR/backups/pre-$previous-to-$TARGET-$(date -u +%Y%m%dT%H%M%SZ).dump"
  mkdir -p "$HOME_DIR/backups"
  compose up -d --no-build postgres >/dev/null 2>&1 || return 1
  wait_healthy 60 postgres || return 1
  if ! compose exec -T postgres pg_dump -U postgres -Fc vajra > "$file.part" ||
     ! compose exec -T postgres pg_restore --list < "$file.part" >/dev/null; then
    rm -f "$file.part"
    return 1
  fi
  mv "$file.part" "$file"
  say "dump: $file"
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

topics_created() {
  local deadline=$((SECONDS + 60)) id
  id="$(compose ps -aq kafka-init)"
  until [[ "$(docker inspect -f '{{.State.Status}}' "$id")" == exited ]]; do
    if (( SECONDS > deadline )); then say "check failed: kafka-init does not finish"; return 1; fi
    sleep 2
  done
  [[ "$(docker inspect -f '{{.State.ExitCode}}' "$id")" == 0 ]] || { say "check failed: kafka-init could not create the topics"; return 1; }
}

memory_ok() {
  local ids
  ids="$(compose ps -q "${LONG_RUNNING[@]}")" || return 1
  # shellcheck disable=SC2086
  docker stats --no-stream --format '{{.Name}} {{.MemPerc}}' $ids |
    awk -v max="$MAX_MEMORY_PERCENT" '$2 + 0 >= max { print "check failed: " $1 " uses " $2 " of its memory limit"; bad = 1 } END { exit bad }'
}

quotes_fresh() {
  local deadline=$((SECONDS + QUOTE_SECONDS))
  until compose exec -T core-service wget -qO- http://localhost:8081/api/v1/quotes 2>/dev/null |
    python3 -c 'import json, sys; q = json.load(sys.stdin); sys.exit(not q or any(x["stale"] for x in q))' 2>/dev/null; do
    if (( SECONDS > deadline )); then
      say "check failed: no fresh quotes from Delta. This can be the network and not the version."
      return 1
    fi
    sleep 3
  done
}

shadow_ok() { # when enabled, the model in the mounted manifest must be the one that is loaded
  compose exec -T signal-service python - <<'PY' || { say "check failed: shadow is not running the model in its manifest"; return 1; }
import json
import os
import sys
import urllib.request

summary = json.load(urllib.request.urlopen("http://localhost:8091/api/v1/shadow/summary", timeout=5))
if os.environ["SHADOW_MODEL"] == "disabled":
    sys.exit(0 if not summary["enabled"] else 1)
version = json.load(open("/models/shadow/manifest.json"))["version"]
model = summary["model"]
sys.exit(0 if summary["enabled"] and model["loaded"] and model["version"] == version else 1)
PY
}

start_and_check() {
  compose up -d --no-build --remove-orphans > "$HOME_DIR/last-up.log" 2>&1 ||
    { say "check failed: compose up, see $HOME_DIR/last-up.log"; return 1; }
  wait_healthy "$HEALTH_SECONDS" "${LONG_RUNNING[@]}" || return 1
  topics_created || return 1
  compose exec -T core-service wget -qO- http://localhost:8081/api/v1/status | grep -q '"tradingMode":"PAPER"' ||
    { say "check failed: core is not in PAPER mode"; return 1; }
  compose exec -T ui wget -qO /dev/null http://127.0.0.1:8080/login || { say "check failed: the login page does not answer"; return 1; }
  shadow_ok || return 1
  quotes_fresh || return 1
  memory_ok || return 1
}

remove_old_releases() { # only versions older than TARGET: a newer one may be sent but not deployed yet
  local old service
  for old in $(ls "$RELEASES" | sort -V | sed "/^$TARGET\$/,\$d" | head -n "-$KEEP_OLDER"); do
    if [[ "$old" == "$previous" ]]; then continue; fi
    rm -rf "${RELEASES:?}/$old"
    for service in "${OWN[@]}"; do docker image rm "vajra/$service:$old" >/dev/null 2>&1 || true; done
    say "removed old release $old"
  done
}

# --- before anything running is touched ---
[[ "$TARGET" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && -d "$RELEASES/$TARGET" ]] || fail "$TARGET is not in $RELEASES"
exec 9>"$HOME_DIR/.deploy.lock"
flock -n 9 || fail "another deploy is running"

previous=""
if [[ -L "$CURRENT" ]]; then previous="$(basename "$(readlink "$CURRENT")")"; fi
for version in $previous "$TARGET"; do
  [[ -s "$RELEASES/$version/migrations.txt" ]] || fail "$RELEASES/$version is incomplete, cannot compare migrations"
done
if [[ -n "$previous" && -n "$(missing_migrations "$previous" "$TARGET")" ]]; then
  echo "FAIL: $previous has a database migration that $TARGET does not know:" >&2
  missing_migrations "$previous" "$TARGET" >&2
  restore_help "$TARGET" >&2
  exit 1
fi

"$RELEASES/$TARGET/preflight.py" "$RELEASES/$TARGET" --home "$HOME_DIR" || fail "preflight failed, nothing was changed"
for service in "${OWN[@]}"; do
  docker image inspect "vajra/$service:$TARGET" >/dev/null 2>&1 || fail "image vajra/$service:$TARGET is missing, send the release again"
done
while IFS='=' read -r name image; do
  [[ "$name" == *_IMAGE ]] || continue
  docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image" >/dev/null || fail "cannot pull $image"
done < "$RELEASES/$TARGET/versions.env"

can_go_back=false
if [[ -n "$previous" ]]; then
  if [[ "$previous" != "$TARGET" && -z "$(missing_migrations "$TARGET" "$previous")" &&
        -n "$(compose ps -q --status running core-service)" ]]; then can_go_back=true; fi
  dump_database || fail "could not dump the database, nothing was changed"
fi

# --- switch ---
say "deploying $TARGET (was: ${previous:-nothing})"
switch_to "$TARGET"
if start_and_check; then
  record ok
  remove_old_releases
  say "OK: $TARGET runs"
  exit 0
fi

mkdir -p "$HOME_DIR/backups"
compose logs --no-color --tail 200 > "$HOME_DIR/backups/failed-$TARGET.log" 2>&1 || true
say "logs: $HOME_DIR/backups/failed-$TARGET.log"

if [[ "$previous" == "$TARGET" ]]; then
  record failed
  fail "$TARGET was already the current version and is left running, but a check fails"
elif $can_go_back; then
  switch_to "$previous"
  if start_and_check; then
    record rolled-back
    fail "$TARGET failed; rolled back, $previous runs"
  fi
  record rolled-back-unhealthy
  fail "$TARGET failed; rolled back to $previous, but a check fails there too. It is left running."
fi
compose stop "${OWN[@]}" >/dev/null 2>&1 || true
record stopped
if [[ -n "$previous" ]]; then restore_help "$previous" >&2; fi
fail "$TARGET failed; Vajra's own services are stopped, the database is kept"
