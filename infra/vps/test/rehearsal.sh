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

restore_steps() { # the commands in docs/knowledge/0045, so the documented steps are the tested ones
  sed -n '/<!-- restore -->/,/<!-- end -->/p' "$REPO"/docs/knowledge/0045-*.md | sed '/^```/d; /^<!--/d'
}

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
shift
if [[ -n "\${CUT_BEFORE_RENAME:-}" && "\$*" == mv\ * ]]; then exit 255; fi
exec docker exec -i $VPS sh -c "\$*"
STUB
  chmod +x "$WORK/bin/ssh"
  # Docker Desktop's VM has less swap than the VPS rule asks for; everything else in meminfo is real.
  docker run --rm alpine sed 's/^SwapTotal:.*/SwapTotal:       2097148 kB/' /proc/meminfo > "$WORK/meminfo"
  docker build -q -t vajra-rehearsal-vps - >/dev/null <<'IMG'
FROM docker:29-cli
RUN apk add --no-cache bash python3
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
  said "migration"; said "pre-90.0.2-to-90.0.5"
  [[ "$(all_ids)" == "$before" && "$(current)" == 90.0.5 ]] || die "a refused rollback changed something"; ok "going back is refused"

  restore_scenario
  stop_scenario
  cat "$VAJRA_HOME/history.log"
}

restore_scenario() { # expects 90.0.5 to run, deployed over 90.0.2
  echo "restore the dump from before the migration (steps from 0045), then go back"
  sql "UPDATE core.marker SET n = 43" >/dev/null
  vps "OLD=90.0.2; DUMP=\$(ls -t $VAJRA_HOME/backups/pre-\$OLD-to-90.0.5-*.dump | head -n 1); $(restore_steps)" > "$WORK/out.log" 2>&1 ||
    { tail -20 "$WORK/out.log"; die "restore"; }
  deploy 90.0.2 || { tail -30 "$WORK/out.log"; die "deploy after the restore"; }
  [[ "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "the dump was not restored"
  [[ -z "$(sql "SELECT to_regclass('core.rehearsal')")" ]] || die "the migration is still there"; ok "90.0.2 runs on the old database"

  echo "restart postgres, as after a reboot: its container is older than the releases that are left"
  docker restart "$(cid postgres)" >/dev/null
  for _ in $(seq 1 30); do sql "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
  [[ "$(sql 'SELECT n FROM core.marker')" == 42 ]] || die "postgres did not come back"; ok "postgres is back"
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
  stop) stop_scenario ;;
  cleanup) cleanup ;;
  *) echo "usage: $0 setup|release|deploy|restore|stop|cleanup" >&2; exit 2 ;;
esac
