#!/usr/bin/env bash
# Rehearses release, deploy and rollback on the laptop. Never touches the VPS or the running `vajra` project.
# A Linux container plays the VPS, a stub `ssh` runs commands in it, and a temporary clone holds throwaway versions.
# Run by hand (needs Docker, several GB of disk and a network where Delta testnet answers):
#   infra/vps/test/rehearsal.sh setup && infra/vps/test/rehearsal.sh release && infra/vps/test/rehearsal.sh deploy
#   infra/vps/test/rehearsal.sh cleanup      # always, also after a failure
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
WORK="${REHEARSAL_DIR:-/private/tmp/vajra-rehearsal}"
VPS=vajra-rehearsal-vps
export COMPOSE_PROJECT_NAME=vajra-rehearsal VAJRA_HOME="$WORK/vps"
VERSIONS="90.0.1 90.0.2 90.0.3 90.0.4 90.0.5 90.0.6"
OWN="core-service risk-service gateway-bff signal-service ui"

ok() { echo "  ok: $1"; }
die() { echo "  FAILED: $1" >&2; exit 1; }
vps() { docker exec "$VPS" bash -c "$1"; }
deploy() { vps "$VAJRA_HOME/releases/$1/deploy.sh $1" > "$WORK/out.log" 2>&1; }
current() { basename "$(readlink "$VAJRA_HOME/current")"; }
cid() { docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" --filter "label=com.docker.compose.service=$1"; }
all_ids() { docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | sort; }
sql() { docker exec "$(cid postgres)" psql -U postgres -d vajra -Atc "$1"; }
main_ids() { docker ps -q --filter label=com.docker.compose.project=vajra | sort; }
said() { grep -q -- "$1" "$WORK/out.log" || { tail -20 "$WORK/out.log"; die "output does not mention: $1"; }; }
release() { (cd "$WORK/src" && PATH="$WORK/bin:$PATH" scripts/release-vps.sh fake-vps) > "$WORK/out.log" 2>&1; }

commit() { # $1 = version, the working tree of the clone is what this version contains
  echo "current: $1" > "$WORK/src/docs/releases/VERSION"
  git -C "$WORK/src" add -A
  git -C "$WORK/src" -c user.name=rehearsal -c user.email=rehearsal@localhost commit -qm "$1"
  git -C "$WORK/src" tag "$1"
}

setup() {
  [[ ! -e "$WORK" ]] || die "$WORK exists, run cleanup first"
  mkdir -p "$WORK/bin" "$VAJRA_HOME"
  main_ids > "$WORK/main-before"
  git clone -q "$REPO" "$WORK/src"
  (cd "$REPO" && git ls-files -mo --exclude-standard | tar -cf - -T -) | tar -xf - -C "$WORK/src"
  local compose="$WORK/src/infra/compose/compose.yaml"
  sed -i.bak 's/127.0.0.1:8088:8080/127.0.0.1:18088:8080/' "$compose"; rm "$compose.bak"
  commit 90.0.1
  commit 90.0.2
  cp "$compose" "$WORK/compose.good"
  sed -i.bak 's|image: vajra/core-service:.*|&\n    entrypoint: ["false"]|' "$compose"; rm "$compose.bak"
  commit 90.0.3   # core cannot start
  sed 's|image: vajra/core-service:.*|&\
    extra_hosts: ["cdn-ind.testnet.deltaex.org:127.0.0.1"]|' "$WORK/compose.good" > "$compose"
  commit 90.0.4   # Delta unreachable
  cp "$WORK/compose.good" "$compose"
  echo 'CREATE TABLE rehearsal (id int);' > "$WORK/src/services/brahma/src/main/resources/db/migration/V99__rehearsal.sql"
  commit 90.0.5   # one more migration
  sed -i.bak 's|image: vajra/core-service:.*|&\n    entrypoint: ["false"]|' "$compose"; rm "$compose.bak"
  commit 90.0.6   # the migration, and core cannot start

  cat > "$WORK/bin/ssh" <<STUB
#!/usr/bin/env bash
while [[ "\$1" == -o ]]; do shift 2; done
shift
if [[ -n "\${CUT_BEFORE_RENAME:-}" && "\$*" == mv\ * ]]; then exit 255; fi
exec docker exec -i $VPS sh -c "\$*"
STUB
  printf '#!/bin/sh\necho "$*" >> %s/notified\n' "$WORK" > "$WORK/bin/osascript"
  chmod +x "$WORK/bin/ssh" "$WORK/bin/osascript"
  # Docker Desktop's VM has less swap than the VPS rule asks for; everything else in meminfo is real.
  docker run --rm alpine sed 's/^SwapTotal:.*/SwapTotal:       2097148 kB/' /proc/meminfo > "$WORK/meminfo"
  docker build -q -t vajra-rehearsal-vps - >/dev/null <<'IMG'
FROM docker:29-cli
RUN apk add --no-cache bash python3 util-linux coreutils
IMG
  docker run -d --name "$VPS" -v "$WORK:$WORK" -v /var/run/docker.sock:/var/run/docker.sock \
    -v "$WORK/meminfo:/proc/meminfo:ro" -e VAJRA_HOME -e COMPOSE_PROJECT_NAME \
    --entrypoint sleep vajra-rehearsal-vps infinity >/dev/null
  mkdir -p "$VAJRA_HOME/models/shadow"
  cp -R "${SHADOW_BUNDLE:-$REPO/research-artifacts/export/sma_regime_filter-v3}" "$VAJRA_HOME/models/shadow/v3"
  sed -e "s/change-me/rehearsal/" -e '/_IMAGE=/d' -e 's/^GATEWAY_ADMIN_USERNAME=.*/GATEWAY_ADMIN_USERNAME=rehearsal/' \
    -e "s/^GATEWAY_ADMIN_PASSWORD_HASH=.*/GATEWAY_ADMIN_PASSWORD_HASH='\$2a\$12\$R9h\/cIPz0gi.URNNX3kh2OPST9\/PgBkqquzi.Ss7KIUgO2t0jWMUW'/" \
    -e 's|^GATEWAY_UI_ORIGIN=.*|GATEWAY_UI_ORIGIN=https://rehearsal.example.ts.net|' -e 's/^SHADOW_MODEL=.*/SHADOW_MODEL=enabled/' \
    -e "s|^SHADOW_MODEL_HOST_DIR=.*|SHADOW_MODEL_HOST_DIR=$VAJRA_HOME/models/shadow/v3|" \
    "$REPO/infra/compose/.env.example" > "$VAJRA_HOME/.env"
  chmod 600 "$VAJRA_HOME/.env"
  echo "setup done in $WORK"
}

release_scenarios() {
  git -C "$WORK/src" checkout -q 90.0.1
  echo "dirty tree"
  touch "$WORK/src/dirty"
  if release; then die "released a dirty tree"; fi
  said "not clean"; rm "$WORK/src/dirty"; ok "refused"
  echo "upload cut before the last step"
  if CUT_BEFORE_RENAME=1 release; then die "a cut upload reported success"; fi
  [[ ! -e "$VAJRA_HOME/releases/90.0.1" ]] || die "a half-sent release is deployable"
  ok "no release folder"
  echo "send every version"
  for v in $VERSIONS; do
    git -C "$WORK/src" checkout -q "$v"
    release || { tail -20 "$WORK/out.log"; die "release $v"; }
    [[ -x "$VAJRA_HOME/releases/$v/deploy.sh" ]] || die "$v has no deploy.sh"
    ok "$v"
  done
  echo "send again"
  release || die "same commit again"; said "already"; ok "same commit: already there"
  git -C "$WORK/src" -c user.name=r -c user.email=r@localhost commit -q --allow-empty -m other
  if release; then die "overwrote a version from another commit"; fi
  said "another commit"; ok "another commit: refused"
}

deploy_scenarios() {
  local before
  echo "first deploy"
  deploy 90.0.1 || { tail -30 "$WORK/out.log"; die "deploy 90.0.1"; }
  [[ "$(current)" == 90.0.1 ]] || die "current is $(current)"
  sql "CREATE TABLE core.marker AS SELECT 42 AS n" >/dev/null; ok "90.0.1 runs"
  for v in $VERSIONS; do [[ -d "$VAJRA_HOME/releases/$v" ]] || die "$v was removed before it was ever deployed"; done
  ok "versions not deployed yet are kept"
  # Docker Desktop hides wrong file modes from containers, Linux does not
  [[ -z "$(vps "find $VAJRA_HOME/active/infra ! -perm -004")" ]] || die "containers cannot read the mounted files"
  [[ -z "$(vps "find $VAJRA_HOME/.env $VAJRA_HOME/backups -type f -perm /077 2>/dev/null")" ]] || die "others can read secrets or dumps"
  ok "file modes"

  echo "wrong settings"
  before="$(all_ids)"; cp -p "$VAJRA_HOME/.env" "$WORK/env.good"
  echo 'TRADING_MODE=DELTA_TESTNET' >> "$VAJRA_HOME/.env"
  if deploy 90.0.2; then die "deployed with a wrong mode"; fi
  said TRADING_MODE; cp -p "$WORK/env.good" "$VAJRA_HOME/.env"
  if vps "TRADING_MODE=DELTA_TESTNET $VAJRA_HOME/releases/90.0.2/deploy.sh 90.0.2" > "$WORK/out.log" 2>&1; then die "shell variable accepted"; fi
  said TRADING_MODE
  [[ "$(all_ids)" == "$before" && "$(current)" == 90.0.1 ]] || die "a refused deploy changed something"; ok "refused, nothing touched"

  echo "next version, and a second deploy at the same time"
  before="$(cid postgres)"
  vps "$VAJRA_HOME/releases/90.0.2/deploy.sh 90.0.2" > "$WORK/first.log" 2>&1 & local first=$!
  sleep 2
  if deploy 90.0.2; then die "two deploys ran at once"; fi
  said "another deploy"; ok "second one refused"
  wait "$first" || { tail -30 "$WORK/first.log"; die "deploy 90.0.2"; }
  [[ "$(current)" == 90.0.2 && "$(cid postgres)" == "$before" ]] || die "postgres was recreated"; ok "90.0.2 runs, postgres untouched"
  ls "$VAJRA_HOME"/backups/pre-90.0.1-to-90.0.2-*.dump >/dev/null
  [[ -z "$(vps "find $VAJRA_HOME/backups -type f -perm /077")" ]] || die "others can read the dump"; ok "dump exists, private"

  echo "roll back by hand, then forward"
  deploy 90.0.1 || { tail -30 "$WORK/out.log"; die "rollback"; }
  [[ "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "data lost"; ok "back on 90.0.1, data kept"
  deploy 90.0.2 || die "forward again"

  echo "core cannot start"
  if deploy 90.0.3; then die "broken version accepted"; fi
  said "rolled back"; [[ "$(current)" == 90.0.2 ]] || die "current is $(current)"; ok "returned to 90.0.2"

  echo "Delta unreachable"
  if deploy 90.0.4; then die "accepted without quotes"; fi
  said quotes; [[ "$(current)" == 90.0.2 ]] || die "current is $(current)"; ok "returned to 90.0.2"

  echo "a version with a migration"
  deploy 90.0.5 || { tail -30 "$WORK/out.log"; die "deploy 90.0.5"; }
  [[ ! -e "$VAJRA_HOME/releases/90.0.1" && -d "$VAJRA_HOME/releases/90.0.2" ]] || die "wrong releases removed: $(ls "$VAJRA_HOME/releases")"
  ok "only the oldest release was removed"
  before="$(all_ids)"
  if deploy 90.0.2; then die "went back over a migration"; fi
  said "migration"; said "restore.sh 90.0.2 .*pre-90.0.2-to-90.0.5"
  [[ "$(all_ids)" == "$before" && "$(current)" == 90.0.5 ]] || die "a refused rollback changed something"; ok "going back is refused"

  restore_scenario
  backup_scenario
  pull_scenario
  stop_scenario
  cat "$VAJRA_HOME/history.log"
}

backups() { ls "$VAJRA_HOME/backups"; }
restore() { # $1 = typed answer, $2 = version, $3 = dump
  docker exec -i "$VPS" bash -c "$VAJRA_HOME/current/restore.sh $2 $3" <<<"$1" > "$WORK/out.log" 2>&1
}

restore_scenario() { # expects 90.0.5 to run, deployed over 90.0.2
  local dump ids before
  dump="$(ls -t "$VAJRA_HOME"/backups/pre-90.0.2-to-90.0.5-*.dump | head -n 1)"
  sql "INSERT INTO core.marker VALUES (43)" >/dev/null
  echo "restores that must change nothing"
  before="$(docker ps -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | sort)"
  if restore yes 90.0.2 "$dump"; then die "restored without the word"; fi
  if restore RESTORE 80.0.0 "$dump"; then die "restored for an unknown version"; fi
  mkdir -p "$WORK/vps/bad"; cp "${dump%.dump}".* "$WORK/vps/bad/"
  ids="$WORK/vps/bad/$(basename "$dump")"
  printf x >> "$ids"
  if restore RESTORE 90.0.2 "$ids"; then die "restored a damaged dump"; fi
  said "hash"
  [[ "$(docker ps -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | sort)" == "$before" ]] || die "something was stopped"
  ok "wrong word, unknown version, damaged dump: refused"
  cp "$dump" "$ids"; sed -i.bak 's/^count|core.marker|1$/count|core.marker|9/' "${ids%.dump}.counts"
  if restore RESTORE 90.0.2 "$ids"; then die "accepted wrong counts"; fi
  said "core.marker"
  [[ "$(sql 'SELECT count(*) FROM core.marker')" == 2 && "$(current)" == 90.0.5 ]] || die "the old database was touched"
  [[ "$(docker inspect -f '{{.State.Running}}' "$(cid core-service)")" == true ]] || die "services were not started again"
  ok "wrong counts: old database kept, services started again"

  echo "restore over a migration"
  restore RESTORE 90.0.2 "$dump" || { tail -30 "$WORK/out.log"; die "restore"; }
  [[ "$(current)" == 90.0.2 && "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "the dump was not restored"
  [[ -z "$(sql "SELECT to_regclass('core.rehearsal')")" ]] || die "the migration is still there"
  [[ "$(sql "SELECT string_agg(datname, ' ') FROM pg_database WHERE datname LIKE 'vajra%'")" == vajra ]] || die "extra databases are left"
  grep -q '^count|core.marker|2$' "$VAJRA_HOME"/backups/pre-restore-*.counts || die "rows written after the dump are lost"
  ok "90.0.2 runs on the old database, newer rows are in the pre-restore dump"

  echo "restart postgres, as after a reboot: its container is older than the releases that are left"
  docker restart "$(cid postgres)" >/dev/null
  for _ in $(seq 1 30); do sql "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
  [[ "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "postgres did not come back"; ok "postgres is back"
}

backup_scenario() { # expects a healthy version to run
  local b="$VAJRA_HOME/backups" before start count
  local job="$VAJRA_HOME/current/backup.sh daily"
  echo "daily backup"
  vps "$job" > "$WORK/out.log" 2>&1 || { cat "$WORK/out.log"; die "daily backup"; }
  vps "cd $b && sha256sum -c \$(ls daily-*.sha256 | tail -n 1)" >/dev/null || die "hash"
  grep -q '^count|core.marker|1$' "$b"/daily-*.counts || die "counts"
  [[ -z "$(vps "find $b -type f -perm /077")" ]] || die "others can read a backup"; ok "dump, counts and hash, private"
  before="$(backups)"
  cp "$VAJRA_HOME/current/dump.sql" "$WORK/dump.sql"
  sed -i.bak 's/--snapshot="$SNAP"/--snapshot=bogus/' "$VAJRA_HOME/current/dump.sql"
  if vps "$job" > "$WORK/out.log" 2>&1; then die "a failed pg_dump reported success"; fi
  cp "$WORK/dump.sql" "$VAJRA_HOME/current/dump.sql"
  [[ "$(backups)" == "$before" ]] || die "a failed backup left or removed files"; ok "failed pg_dump: exit 1, nothing changed"

  echo "retention"
  for d in 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15; do for e in dump counts sha256; do echo x > "$b/daily-202601${d}T023000Z-v1.0.0.$e"; done; done
  for n in pre-80.0.0-to-80.0.1 pre-90.0.2-to-90.0.3 pre-80.0.0-to-80.0.2; do for e in dump counts sha256; do echo x > "$b/$n-20260101T000000Z.$e"; done; done
  touch -t 202601010000 "$b"/pre-80.0.0-to-80.0.1-* "$b"/pre-90.0.2-to-90.0.3-20260101*
  vps "$job" > "$WORK/out.log" 2>&1 || die "daily backup"
  count="$(ls "$b" | grep -c '^daily-.*dump$')"
  [[ "$count" == 14 && ! -e "$b/daily-20260103T023000Z-v1.0.0.counts" && -e "$b/daily-20260104T023000Z-v1.0.0.dump" ]] || die "daily files: $count"
  [[ ! -e "$b/pre-80.0.0-to-80.0.1-20260101T000000Z.dump" ]] || die "old pre-deploy dump kept"
  [[ -e "$b/pre-80.0.0-to-80.0.2-20260101T000000Z.dump" && -e "$b/pre-90.0.2-to-90.0.3-20260101T000000Z.dump" ]] || die "removed a dump that is still needed"
  rm -f "$b"/daily-2026010* "$b"/daily-2026011* "$b"/pre-*-20260101T*; ok "newest 14 daily, pre-deploy by age and release"
  start=$SECONDS
  vps "flock $VAJRA_HOME/.deploy.lock sleep 6" & sleep 1
  vps "$job" > "$WORK/out.log" 2>&1 || die "backup after waiting"
  (( SECONDS - start >= 5 )) || die "did not wait for the running deploy"; wait; ok "waits for a deploy"
}

pull() { PATH="$WORK/bin:$PATH" VAJRA_BACKUP_DIR="$WORK/laptop" "$REPO/scripts/pull-backups.sh" fake-vps > "$WORK/out.log" 2>&1; }

pull_scenario() { # expects backup_scenario to have run
  local b="$VAJRA_HOME/backups" newest victim
  echo "copy to the laptop"
  pull || { cat "$WORK/out.log"; die "first pull"; }
  [[ "$(ls "$WORK/laptop" | grep -c '\.dump$')" == "$(ls "$b" | grep -c '\.dump$')" ]] || die "not every dump was copied"
  [[ -z "$(find "$WORK/laptop" -type f -perm +077)" ]] || die "others can read the copies"
  pull || die "second pull"; said "0 new"; ok "first pull copies all, second copies nothing"
  newest="$(ls "$WORK/laptop"/daily-*.dump | tail -n 1)"; victim="$(basename "$newest")"
  rm "$newest"; cp "$b/$victim" "$WORK/keep"; echo broken >> "$b/$victim"
  if pull; then die "accepted a damaged file"; fi
  [[ ! -e "$newest" ]] || die "a damaged copy was kept"
  cp "$WORK/keep" "$b/$victim"; pull || die "pull after repair"; [[ -e "$newest" ]] || die "not copied again"; ok "damaged file refused, copied again later"
  mkdir "$WORK/aside"; mv "$b"/pre-90.0.1-* "$WORK/aside/"; pull || die "pull"
  ls "$WORK"/laptop/pre-90.0.1-*.dump >/dev/null || die "deleted here because the VPS deleted it"; mv "$WORK"/aside/* "$b/"; ok "a file deleted on the VPS stays here"
  mkdir "$WORK/hidden"; mv "$b"/daily-* "$WORK/hidden/"; mkdir "$WORK/laptop-hidden"; mv "$WORK"/laptop/daily-* "$WORK/laptop-hidden/"
  for e in dump counts sha256; do cp "$(ls "$WORK"/hidden/daily-*."$e" | tail -n 1)" "$WORK/laptop/daily-20260101T023000Z-v1.0.0.$e"; done
  rm -f "$WORK/notified"
  if pull; then die "old backups were not reported"; fi
  said "36 hours"; [[ -s "$WORK/notified" ]] || die "no notification"
  mv "$WORK"/hidden/* "$b/"; rm "$WORK"/laptop/daily-*; mv "$WORK"/laptop-hidden/* "$WORK/laptop/"; ok "too old: exit 1 and a notification"

  echo "prove a backup"
  newest="$(ls "$WORK/laptop"/daily-*.dump | tail -n 1)"
  "$REPO/scripts/check-backup.sh" "$newest" > "$WORK/out.log" 2>&1 || { cat "$WORK/out.log"; die "check-backup"; }
  said "^OK: "; ok "$(tail -n 1 "$WORK/out.log")"
  mkdir "$WORK/tampered"; cp "${newest%.dump}".* "$WORK/tampered/"
  sed -i.bak 's/^count|core.marker|1$/count|core.marker|2/' "$WORK"/tampered/*.counts
  if "$REPO/scripts/check-backup.sh" "$WORK/tampered/$(basename "$newest")" > "$WORK/out.log" 2>&1; then die "missed a missing row"; fi
  said "core.marker"; [[ -z "$(docker ps -aq --filter name=vajra-check-backup)" ]] || die "container left behind"; ok "one missing row is found"
}

stop_scenario() { # expects 90.0.2 to run
  echo "a version with a migration fails"
  if deploy 90.0.6; then die "broken version accepted"; fi
  said "pre-90.0.2-to-90.0.6"; said "services are stopped"
  for s in $OWN; do [[ "$(docker inspect -f '{{.State.Running}}' "$(cid "$s")")" == false ]] || die "$s still runs"; done
  [[ "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "the database is not available"; ok "own services stopped, database kept"
}

cleanup() {
  local images
  docker rm -f "$VPS" >/dev/null 2>&1 || true
  docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | xargs docker rm -f >/dev/null 2>&1 || true
  docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | xargs docker volume rm >/dev/null 2>&1 || true
  docker network rm "${COMPOSE_PROJECT_NAME}_default" >/dev/null 2>&1 || true
  images="$(for v in $VERSIONS; do for s in $OWN; do echo "vajra/$s:$v"; done; done) vajra-rehearsal-vps"
  # shellcheck disable=SC2086
  docker image rm $images >/dev/null 2>&1 || true
  if [[ -f "$WORK/main-before" ]]; then
    main_ids | diff "$WORK/main-before" - >/dev/null && ok "the vajra project is unchanged" || echo "  WARNING: the vajra project changed"
  fi
  rm -rf "${WORK:?}"
  [[ -z "$(all_ids)" ]] && ok "no leftovers"
}

case "${1:-}" in
  setup) setup ;;
  release) release_scenarios ;;
  deploy) deploy_scenarios ;;
  restore) restore_scenario ;;
  backup) backup_scenario ;;
  pull) pull_scenario ;;
  stop) stop_scenario ;;
  cleanup) cleanup ;;
  *) echo "usage: $0 setup|release|deploy|restore|backup|pull|stop|cleanup" >&2; exit 2 ;;
esac
