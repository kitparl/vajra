#!/usr/bin/env bash
# Copies new database backups from the VPS to this laptop and warns when there is no recent one (0046).
# Usage: scripts/pull-backups.sh <ssh-host> [--install | --print-agent]
#   --install      also run it every day at 10:00 (launchd); needs an SSH key that works without a prompt
#   --print-agent  only print the launchd file
# Self-contained: launchd runs a copy outside ~/Documents, because macOS does not let it read files there.
set -euo pipefail
umask 077

HOST="${1:?usage: scripts/pull-backups.sh <ssh-host> [--install | --print-agent]}"
[[ "$HOST" =~ ^[A-Za-z0-9@._-]+$ && "$HOST" != -* ]] || { echo "FAIL: unusual ssh host" >&2; exit 1; }
REMOTE="${VAJRA_HOME:-/opt/vajra}/backups"
LOCAL="${VAJRA_BACKUP_DIR:-$HOME/vajra-backups}"
LABEL=com.vajra.pull-backups
KEEP_DAILY=30
MAX_AGE_HOURS=36

remote() { ssh -o BatchMode=yes -o ConnectTimeout=20 "$HOST" "$1" </dev/null; }
fail() {
  echo "$(date '+%F %T') FAIL: $1" >&2
  osascript -e "display notification \"$1\" with title \"Vajra backup\"" >/dev/null 2>&1 || true
  exit 1
}
daily_here() { ls "$LOCAL" | grep '^daily-.*[.]dump$' || true; }
agent() {
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$LOCAL/pull-backups.sh</string><string>$HOST</string></array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$LOCAL/pull.log</string>
  <key>StandardErrorPath</key><string>$LOCAL/pull.log</string>
</dict>
</plist>
PLIST
}

if [[ "${2:-}" == --print-agent ]]; then agent; exit 0; fi
mkdir -p "$LOCAL"
if [[ "${2:-}" == --install ]]; then # before the first pull, so a pull that fails today is tried again tomorrow
  file="$HOME/Library/LaunchAgents/$LABEL.plist"
  cp "$0" "$LOCAL/pull-backups.sh"
  mkdir -p "$(dirname "$file")"
  agent > "$file"
  launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$UID" "$file"
  echo "Runs every day at 10:00. Log: $LOCAL/pull.log. To stop: launchctl bootout gui/$UID/$LABEL, then delete $file"
fi

names="$(remote "cd $REMOTE && ls | grep '[.]dump\$' || true")" || fail "cannot reach the VPS"
new=0
damaged=0
for name in $names; do
  [[ "$name" =~ ^(daily|pre)-[A-Za-z0-9.-]+\.dump$ ]] || continue
  base="${name%.dump}"
  [[ ! -e "$LOCAL/$name" ]] || continue
  part="$(mktemp -d "$LOCAL/.part-XXXXXX")"
  if remote "cat $REMOTE/$name" > "$part/$name" && remote "cat $REMOTE/$base.counts" > "$part/$base.counts" &&
     remote "cat $REMOTE/$base.sha256" > "$part/$base.sha256" && (cd "$part" && shasum -a 256 -c "$base.sha256" >/dev/null 2>&1); then
    mv "$part/$base.counts" "$part/$base.sha256" "$LOCAL/"
    mv "$part/$name" "$LOCAL/" # last, so a *.dump here is always complete
    new=$((new + 1))
  else
    echo "not copied, damaged or gone: $name" >&2
    damaged=$((damaged + 1))
  fi
  rm -rf "${part:?}"
done
echo "$(date '+%F %T') $new new backups in $LOCAL"

newest="$(daily_here | tail -n 1)"
oldest_allowed="daily-$(date -u -v-${MAX_AGE_HOURS}H +%Y%m%dT%H%M%SZ)"
[[ ! "$newest" < "$oldest_allowed" ]] || fail "no daily backup from the last $MAX_AGE_HOURS hours"
(( damaged == 0 )) || fail "$damaged backups could not be copied"

surplus=$(( $(daily_here | wc -l) - KEEP_DAILY ))
if (( surplus > 0 )); then
  for name in $(daily_here | head -n "$surplus"); do
    base="${name%.dump}"
    rm -f "${LOCAL:?}/${base:?}.dump" "${LOCAL:?}/${base:?}.counts" "${LOCAL:?}/${base:?}.sha256"
  done
fi
