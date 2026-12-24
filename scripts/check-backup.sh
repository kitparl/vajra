#!/usr/bin/env bash
# Proves a backup: restores it into a throwaway Postgres and compares the rows of every table (0046).
# Usage: scripts/check-backup.sh ~/vajra-backups/<name>.dump
set -euo pipefail
DUMP="${1:?usage: scripts/check-backup.sh <dump>}"
DUMP="$(cd "$(dirname "$DUMP")" && pwd)/$(basename "$DUMP")"
cd "$(dirname "$0")/.."
. infra/vps/lib.sh

[[ -s "$DUMP" && -s "${DUMP%.dump}.counts" ]] || fail "$DUMP or its .counts file is missing"
(cd "$(dirname "$DUMP")" && shasum -a 256 -c "$(basename "$DUMP" .dump).sha256" >/dev/null 2>&1) || fail "the hash is wrong"

image="$(sed -n 's/^POSTGRES_IMAGE=//p' infra/compose/.env.example)"
name="vajra-check-backup-$$"
trap 'docker rm -fv "$name" >/dev/null 2>&1 || true' EXIT
# The init script creates the roles that own the tables. No port is published.
docker run -d --name "$name" --memory 512m -v "$PWD/infra/postgres/init:/docker-entrypoint-initdb.d:ro" \
  -e POSTGRES_DB=vajra -e POSTGRES_PASSWORD=throwaway -e CORE_DB_PASSWORD=throwaway -e RISK_DB_PASSWORD=throwaway \
  -e GATEWAY_DB_PASSWORD=throwaway -e RESEARCH_DB_PASSWORD=throwaway -e SIGNAL_DB_PASSWORD=throwaway "$image" >/dev/null
for _ in $(seq 1 60); do docker exec "$name" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done

restore_into_new_database "$DUMP" infra/vps/counts.sql docker exec -i "$name" || fail "$(basename "$DUMP") cannot be trusted"
awk -F'|' '{ rows += $3 } END { print "OK: " NR " tables, " rows " rows" }' "${DUMP%.dump}.counts"
