#!/usr/bin/env bash
# Fails unless every service we build is tagged vajra/<service>:<VAJRA_VERSION, default dev>
# and every service has rotating logs (Docker's default log never rotates and would fill the VPS disk).
set -euo pipefail
cd "$(dirname "$0")/.."

check() { # $1 = the tag every own image must have
  docker compose -f infra/compose/compose.yaml --env-file infra/compose/.env.example --profile '*' config --format json |
  EXPECTED_TAG="$1" python3 -c '
import json, os, sys

tag = os.environ["EXPECTED_TAG"]
expected_logging = {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
problems = []
for name, svc in json.load(sys.stdin)["services"].items():
    image, logging = svc.get("image"), svc.get("logging")
    if "build" in svc and image != f"vajra/{name}:{tag}":
        problems.append(f"{name}: image is {image}, expected vajra/{name}:{tag}")
    if logging != expected_logging:
        problems.append(f"{name}: logging is {logging}, expected {expected_logging}")
if problems:
    print("FAIL:", *problems, sep="\n  ")
    sys.exit(1)
'
}

(unset VAJRA_VERSION; check dev)
VAJRA_VERSION=9.9.9 check 9.9.9
echo "OK: own images are versioned and every service rotates its logs"
