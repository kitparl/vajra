#!/usr/bin/env bash
# Writes /opt/vajra/.env for a new VPS (0047). Passwords and tokens are made here and never shown.
# Never overwrites: Postgres keeps the passwords of its first start, so a new .env would lock the services out.
# Usage: /opt/vajra/releases/<version>/new-env.sh
set -euo pipefail
. "$(cd "$(dirname "$0")" && pwd -P)/lib.sh"

file="$HOME_DIR/.env"
[[ ! -e "$file" ]] || fail "$file exists already"

read -r -p "Terminal username: " username
[[ "$username" =~ ^[A-Za-z0-9._-]+$ ]] || fail "the username may hold letters, digits, dot, dash and underscore"
read -r -p "Password hash (scripts/gateway-password-hash.sh on the laptop): " hash
[[ "$hash" =~ ^\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}$ ]] || fail "that is not a bcrypt hash"
read -r -p "Tailscale name of this VPS (<vps>.<tailnet>.ts.net): " name
[[ "$name" =~ ^[a-z0-9-]+\.[a-z0-9-]+\.ts\.net$ ]] || fail "expected <vps>.<tailnet>.ts.net, without https://"

secrets=""
for variable in POSTGRES_PASSWORD CORE_DB_PASSWORD RISK_DB_PASSWORD GATEWAY_DB_PASSWORD RESEARCH_DB_PASSWORD \
  SIGNAL_DB_PASSWORD RISK_API_TOKEN CORE_INTERNAL_TOKEN; do
  secret="$(openssl rand -hex 24)"
  secrets+="$variable=$secret"$'\n'
done

cat > "$file" <<ENV
# Made by new-env.sh. Image tags come from versions.env of the release, not from here.
${secrets}GATEWAY_ADMIN_USERNAME=$username
GATEWAY_ADMIN_PASSWORD_HASH='$hash'
GATEWAY_UI_ORIGIN=https://$name:8443
TRADING_MODE=PAPER
STRATEGY=sma_cross
SHADOW_MODEL=disabled
SHADOW_MODEL_HOST_DIR=$HOME_DIR/models/shadow/sma_regime_filter-v3
CHALLENGER_MODEL=disabled
CHALLENGER_MODEL_HOST_DIR=$HOME_DIR/models/challenger
MOMENTUM=disabled
DERIBIT_TESTNET=disabled
PAPER_MODEL=disabled
PAPER_MODEL_HOST_DIR=$HOME_DIR/models/paper
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
ENV
echo "Wrote $file. Shadow and Telegram are off; turn them on in the file."
