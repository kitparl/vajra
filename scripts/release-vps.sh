#!/usr/bin/env bash
# Builds the committed version for the VPS and sends it there. Changes nothing that is running (0045).
# Usage: scripts/release-vps.sh <ssh-host>      then run the deploy command it prints, on the VPS
set -euo pipefail
cd "$(dirname "$0")/.."

HOST="${1:?usage: scripts/release-vps.sh <ssh-host>}"
REMOTE_HOME="${VAJRA_HOME:-/opt/vajra}"
SERVICES=(core-service risk-service gateway-bff signal-service ui)
ENV_EXAMPLE=infra/compose/.env.example

fail() { echo "FAIL: $1" >&2; exit 1; }

[[ -z "$(git status --porcelain)" ]] || fail "the git tree is not clean; commit first, so a version always means one commit"
commit="$(git rev-parse HEAD)"
version="$(sed -n 's/^current: *//p' docs/releases/VERSION)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "no usable version in docs/releases/VERSION"
release="$REMOTE_HOME/releases/$version"

remote="$(ssh "$HOST" "uname -m; cat $release/versions.env 2>/dev/null || true")" || fail "cannot reach $HOST"
case "$(head -n 1 <<<"$remote")" in
  x86_64) platform=linux/amd64 ;;
  aarch64) platform=linux/arm64 ;;
  *) fail "unknown architecture on $HOST" ;;
esac
sent="$(sed -n 's/^GIT_COMMIT=//p' <<<"$remote")"
if [[ "$sent" == "$commit" ]]; then echo "$version is already on $HOST"; exit 0; fi
[[ -z "$sent" ]] || fail "$version on $HOST was built from another commit ($sent); use a new version"

echo "Building $version for $platform"
images=()
for service in "${SERVICES[@]}"; do images+=("vajra/$service:$version"); done
DOCKER_DEFAULT_PLATFORM="$platform" VAJRA_VERSION="$version" \
  docker compose -f infra/compose/compose.yaml --env-file "$ENV_EXAMPLE" build "${SERVICES[@]}"
for image in "${images[@]}"; do
  built="$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")"
  [[ "$built" == "$platform" ]] || fail "$image is $built, expected $platform"
done

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
# From the commit, not from the working folder. This is all the VPS needs besides the images.
git archive HEAD infra/compose/compose.yaml infra/postgres/init infra/kafka/create-topics.sh infra/vps/preflight.py infra/vps/deploy.sh |
  tar -xf - -C "$stage"
mv "$stage/infra/vps/preflight.py" "$stage/infra/vps/deploy.sh" "$stage/"
rmdir "$stage/infra/vps"
{
  echo "VAJRA_VERSION=$version"
  echo "PLATFORM=$platform"
  echo "GIT_COMMIT=$commit"
  grep -E '^(POSTGRES|KAFKA|REDIS)_IMAGE=' "$ENV_EXAMPLE"
} > "$stage/versions.env"
# Content id and path of each migration that runs on the VPS (research-service stays on the laptop).
git ls-files -s -- 'services/*/db/migration/*.sql' 'services/*/alembic/versions/*.py' ':!services/manthan' |
  awk '{print $2 "  " $4}' | LC_ALL=C sort > "$stage/migrations.txt"
[[ -s "$stage/migrations.txt" ]] || fail "found no migrations; the rollback rule would not work"

echo "Sending images"
docker save "${images[@]}" | gzip -1 | ssh "$HOST" "gunzip | docker load"
echo "Sending release folder"
incoming="$REMOTE_HOME/releases/.incoming-$version"
COPYFILE_DISABLE=1 tar -czf - -C "$stage" . | ssh "$HOST" "rm -rf $incoming && mkdir -p $incoming && tar -xzf - -C $incoming"
# Last step: a release folder always means a complete release.
ssh "$HOST" "mv $incoming $release" || fail "upload not finished; run this again"

echo "Sent. Deploy it on $HOST with:"
echo "  $release/deploy.sh $version"
