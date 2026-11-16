#!/usr/bin/env bash
# Install ClipBot on an Ubuntu/Debian VPS next to your other apps.
# Usage (from the unzipped clipbot folder):  sudo bash deploy/setup_server.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo"; exit 1; fi
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/opt/clipbot

echo "==> Packages (python venv, ffmpeg, Noto fonts incl. Devanagari)"
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip ffmpeg fonts-noto-core >/dev/null

echo "==> User 'clipbot' (no login, can't touch your store's files)"
id clipbot >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin clipbot

echo "==> Copying to $DEST (keeps existing config/.env/data)"
mkdir -p "$DEST"
rsync -a --exclude data --exclude .venv --exclude .env --exclude config.yaml --exclude secrets "$SRC"/ "$DEST"/ 2>/dev/null \
  || cp -r "$SRC"/. "$DEST"/
mkdir -p "$DEST/secrets" "$DEST/data"
[ -f "$DEST/config.yaml" ] || cp "$DEST/config.example.yaml" "$DEST/config.yaml"
[ -f "$DEST/.env" ] || cp "$DEST/.env.example" "$DEST/.env"

echo "==> Python packages"
python3 -m venv "$DEST/.venv"
"$DEST/.venv/bin/pip" install -q --upgrade pip
"$DEST/.venv/bin/pip" install -q -r "$DEST/requirements.txt"

chown -R clipbot:clipbot "$DEST"
chmod 600 "$DEST/.env"
chmod 700 "$DEST/secrets"

echo "==> systemd service"
cp "$DEST/deploy/clipbot.service" /etc/systemd/system/clipbot.service
systemctl daemon-reload
systemctl enable clipbot >/dev/null

RAM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
SWAP_MB=$(awk '/SwapTotal/ {print int($2/1024)}' /proc/meminfo)
echo
echo "Done. Server RAM: ${RAM_MB} MB, swap: ${SWAP_MB} MB"
if [ "$RAM_MB" -lt 2500 ]; then
  echo "!! Small server: set  local_render: enabled: false  in $DEST/config.yaml (use OpusClip only)."
fi
if [ "$SWAP_MB" -lt 512 ]; then
  echo "!! No swap. Recommended (protects your store too):"
  echo "   sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile"
  echo "   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab"
fi
cat <<EOF

Next:
  1. sudo nano $DEST/.env           (keys; same as on Windows)
  2. sudo nano $DEST/config.yaml    (accounts, sources)
  3. Copy YouTube tokens made on your laptop into $DEST/secrets/   (see README)
  4. sudo systemctl start clipbot
  5. Logs: sudo journalctl -u clipbot -f
EOF
