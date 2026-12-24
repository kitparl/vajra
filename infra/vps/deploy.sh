#!/usr/bin/env bash
# Deploys a version that release-vps.sh has sent, or goes back to an older one (0045). Runs on the VPS.
# Usage: /opt/vajra/releases/<version>/deploy.sh <version>
# Exit 0: the version runs and passed every check. Exit 1: it does not; the last lines say what runs now.
set -euo pipefail
SELF="$(cd "$(dirname "$0")" && pwd -P)"
. "$SELF/lib.sh"

TARGET="${1:?usage: deploy.sh <version>}"
LONG_RUNNING=(postgres kafka redis "${OWN[@]}")
KEEP_OLDER=2 # besides the version that runs
HEALTH_SECONDS=300
QUOTE_SECONDS=90
MAX_MEMORY_PERCENT=90

record() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) from=${previous:-none} to=$TARGET result=$1 seconds=$SECONDS" >> "$HOME_DIR/history.log"; }
restore_help() { # $1 = version to go back to
  local dump
  dump="$(ls -t "$BACKUPS/pre-$1-to-"*.dump 2>/dev/null | head -n 1 || true)"
  echo "To run $1 again, the database from before the migration must come back. Data written after it leaves the live database:"
  echo "  $CURRENT/restore.sh $1 ${dump:-<no dump found for $1>}"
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
take_lock 0 || fail "another deploy, backup or restore is running"

previous="$(current_version)"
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
  dump="$("$SELF/backup.sh" pre-deploy "$previous" "$TARGET")" || fail "could not dump the database, nothing was changed"
  say "dump: $dump"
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

mkdir -p "$BACKUPS"
compose logs --no-color --tail 200 > "$BACKUPS/failed-$TARGET.log" 2>&1 || true
say "logs: $BACKUPS/failed-$TARGET.log"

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
