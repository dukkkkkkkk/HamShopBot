#!/usr/bin/env bash
# HamShopBot installer for Ubuntu / Debian VPSes.
#
#   git clone <this repo> && cd HamShopBot && sudo ./deploy/install.sh
#
# Run it again any time to update: it copies the new code, keeps your
# token and data, and restarts the bot.
#
# Optional environment variables (for non-interactive installs):
#   DISCORD_TOKEN, DEV_GUILD_ID, INSTALL_DIR (default /opt/hamshopbot),
#   SERVICE_USER (default hamshop)
set -euo pipefail

APP_NAME="hamshopbot"
INSTALL_DIR="${INSTALL_DIR:-/opt/hamshopbot}"
SERVICE_USER="${SERVICE_USER:-hamshop}"
SERVICE_FILE="/etc/systemd/system/${APP_NAME}.service"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
step() { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
ok()   { printf '\033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\033[31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Run this with sudo:  sudo ./deploy/install.sh"
[[ -f "$SRC_DIR/shopbot/bot.py" ]] || die "Run this from inside the HamShopBot folder."
command -v apt-get >/dev/null || die "This installer supports Ubuntu/Debian (apt). See README for Docker instead."

# ------------------------------------------------------------------ packages
step "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=600 update -qq
apt-get -o DPkg::Lock::Timeout=600 install -y -qq python3 python3-venv python3-pip rsync curl ca-certificates >/dev/null
ok "python3, venv, rsync, curl"

python3 - <<'PY' || die "Python 3.10 or newer is required (you have $(python3 --version 2>&1)). Use Ubuntu 22.04+ / Debian 12+, or Docker."
import sys
sys.exit(0 if sys.version_info >= (3, 10) else 1)
PY
ok "$(python3 --version)"

# ---------------------------------------------------------------------- user
step "Setting up service user '$SERVICE_USER'"
if id "$SERVICE_USER" >/dev/null 2>&1; then
  ok "user already exists"
else
  useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
  ok "created user"
fi

# ---------------------------------------------------------------------- code
step "Copying bot to $INSTALL_DIR"
mkdir -p "$INSTALL_DIR/data"
if [[ "$SRC_DIR" != "$INSTALL_DIR" ]]; then
  # .env and data/ are never overwritten, so your token and shop survive updates.
  rsync -a --delete \
    --exclude '.git' --exclude '.env' --exclude 'data/' \
    --exclude '.venv/' --exclude '__pycache__/' \
    "$SRC_DIR/" "$INSTALL_DIR/"
fi
ok "code copied"

step "Installing Python dependencies"
[[ -x "$INSTALL_DIR/.venv/bin/python" ]] || python3 -m venv "$INSTALL_DIR/.venv"
"$INSTALL_DIR/.venv/bin/pip" install -q --upgrade pip
"$INSTALL_DIR/.venv/bin/pip" install -q -r "$INSTALL_DIR/requirements.txt"
ok "dependencies installed"

# ---------------------------------------------------------------------- .env
ENV_FILE="$INSTALL_DIR/.env"

check_token() {
  # Prints the bot's name if Discord accepts the token.
  curl -fsS --max-time 15 -H "Authorization: Bot $1" https://discord.com/api/v10/users/@me 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["username"])' 2>/dev/null
}

if [[ -f "$ENV_FILE" ]] && grep -qE '^DISCORD_TOKEN=.+' "$ENV_FILE" && ! grep -q 'your-bot-token-here' "$ENV_FILE"; then
  step "Configuration"
  ok "keeping existing $ENV_FILE"
else
  step "Configuration"
  token="${DISCORD_TOKEN:-}"
  while true; do
    if [[ -z "$token" ]]; then
      [[ -t 0 ]] || die "No terminal to ask for the token. Set DISCORD_TOKEN=... when running the installer."
      echo "Paste your bot token (Discord Developer Portal → your app → Bot → Reset Token)."
      read -rsp "Token (hidden): " token; echo
    fi
    token="$(echo "$token" | tr -d '[:space:]')"
    [[ -n "$token" ]] || { warn "Token can't be empty."; continue; }
    if name="$(check_token "$token")" && [[ -n "$name" ]]; then
      ok "token works — bot account: $name"
      break
    fi
    if curl -fsS --max-time 10 -o /dev/null https://discord.com/api/v10/gateway 2>/dev/null; then
      warn "Discord rejected that token. Copy it again (Reset Token gives a new one)."
      token=""
      [[ -t 0 ]] || die "Invalid DISCORD_TOKEN."
    else
      warn "Couldn't reach Discord to check the token; saving it anyway."
      break
    fi
  done

  guild="${DEV_GUILD_ID-}"
  if [[ -z "${DEV_GUILD_ID+x}" && -t 0 ]]; then
    echo
    echo "Optional: your server ID makes slash commands appear instantly"
    echo "(Discord → right-click server icon → Copy Server ID; needs Developer Mode)."
    read -rp "Server ID (press Enter to skip): " guild
  fi
  guild="$(echo "$guild" | tr -cd '0-9')"

  umask 077
  cat > "$ENV_FILE" <<EOF
DISCORD_TOKEN=$token
DEV_GUILD_ID=$guild
DATA_DIR=data
EOF
  umask 022
  ok "saved $ENV_FILE"
fi

chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"
chmod 600 "$ENV_FILE"

sed -e "s|__INSTALL_DIR__|$INSTALL_DIR|" -e "s|__SRC_DIR__|$SRC_DIR|" -e "s|__SERVICE_USER__|$SERVICE_USER|" \
  "$SRC_DIR/deploy/hamshop" > /usr/local/bin/hamshop
chmod 755 /usr/local/bin/hamshop
ok "installed the 'hamshop' helper command"

# ------------------------------------------------------------------- systemd
step "Setting up the background service"
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=HamShopBot Discord shop bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
ExecStart=$INSTALL_DIR/.venv/bin/python -m shopbot
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1
# Hardening: the bot can only write to its data folder.
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$INSTALL_DIR/data

[Install]
WantedBy=multi-user.target
EOF
ok "wrote $SERVICE_FILE"

if [[ ! -d /run/systemd/system ]]; then
  warn "systemd isn't running on this machine, so the bot can't run as a service."
  echo "  Start it by hand instead:"
  echo "    cd $INSTALL_DIR && sudo -u $SERVICE_USER .venv/bin/python -m shopbot"
  exit 0
fi

systemctl daemon-reload
systemctl enable "$APP_NAME" >/dev/null 2>&1
systemctl restart "$APP_NAME"

printf "Starting"
for _ in $(seq 1 15); do
  sleep 1; printf "."
  journalctl -u "$APP_NAME" --since "-20s" --no-pager 2>/dev/null | grep -q "Logged in as" && break
done
echo

if systemctl is-active --quiet "$APP_NAME"; then
  if journalctl -u "$APP_NAME" --since "-30s" --no-pager 2>/dev/null | grep -q "Logged in as"; then
    ok "bot is online!"
  else
    warn "service is running but hasn't logged in yet — check the logs below."
  fi
else
  warn "the bot failed to start. Last log lines:"
  journalctl -u "$APP_NAME" -n 20 --no-pager || true
  exit 1
fi

echo
bold "All done. Useful commands:"
echo "  hamshop logs      → watch the bot's log (Ctrl+C to exit)"
echo "  hamshop status    → is it running?"
echo "  hamshop restart   → restart the bot"
echo "  hamshop update    → pull the latest code and restart"
echo "  hamshop backup    → save a copy of your shop data"
echo "  hamshop token     → change the bot token"
