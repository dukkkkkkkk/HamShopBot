#!/bin/bash
# HamShopBot startup script.
#
# Paste this whole file into your VPS provider's "Startup script", "User data"
# or "Cloud-init" box when creating an Ubuntu 22.04+/Debian 12+ server.
# Fill in the settings below first. The bot installs itself on first boot
# (takes 2-5 minutes); check progress with:
#   sudo tail -f /var/log/hamshopbot-install.log
#
# Note: providers store this text, and programs on the server can read it back,
# so you may want to reset the bot token afterwards (`hamshop token`).

# ---------------------------------------------------------------- settings
DISCORD_TOKEN="paste-your-bot-token-here"
DEV_GUILD_ID=""            # optional: your Discord server ID
REPO_URL="https://github.com/dukkkkkkkk/HamShopBot.git"
BRANCH="ccr-a5ebae22-wtl8vr"   # change to "main" once the code is merged there
GITHUB_TOKEN=""            # only if the repo is private: a read-only GitHub token
# --------------------------------------------------------------------------

set -euo pipefail
exec > >(tee -a /var/log/hamshopbot-install.log) 2>&1
echo "=== HamShopBot startup script: $(date) ==="

export DEBIAN_FRONTEND=noninteractive HOME="${HOME:-/root}"

# Small servers (under 1 GB RAM): add 1 GB of swap as a safety net.
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [[ $mem_mb -lt 1000 && ! -f /swapfile ]] && ! swapon --show | grep -q .; then
  echo "Adding 1 GB swap (${mem_mb} MB RAM detected)"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

apt-get -o DPkg::Lock::Timeout=600 update -qq
apt-get -o DPkg::Lock::Timeout=600 install -y -qq git >/dev/null

SRC=/root/HamShopBot
clone_url="$REPO_URL"
if [[ -n "$GITHUB_TOKEN" ]]; then
  clone_url="${REPO_URL/https:\/\//https://x-access-token:${GITHUB_TOKEN}@}"
fi
if [[ -d "$SRC/.git" ]]; then
  git -C "$SRC" pull --ff-only
else
  git clone --branch "$BRANCH" "$clone_url" "$SRC"
  git -C "$SRC" remote set-url origin "$REPO_URL"   # don't keep the token on disk
fi

DISCORD_TOKEN="$DISCORD_TOKEN" DEV_GUILD_ID="$DEV_GUILD_ID" "$SRC/deploy/install.sh" < /dev/null
echo "=== Done: $(date) ==="
