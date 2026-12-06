#!/bin/bash
set -e

INSTALL_DIR="/opt/ffmpeg-webhook"

if [ "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" != "$INSTALL_DIR" ]; then
    echo "ERROR: Repo must be at $INSTALL_DIR"
    exit 1
fi

# Restarting the webhook service kills running downloads
if [ "$1" != "--force" ] && pgrep -f scripts/ffmpeg-progress.py > /dev/null; then
    echo "ERROR: Downloads are still running, and the update would interrupt them."
    echo "Wait for them to finish, or run: ./install.sh --force"
    exit 1
fi

echo "=== Packages ==="
apt update
apt install -y ffmpeg webhook python3 curl wget unzip procps

echo "=== websocketd ==="
CURRENT=$(websocketd --version 2>&1 | grep -oP '\d+\.\d+\.\d+' | head -1 || true)
LATEST=$(curl -s https://api.github.com/repos/joewalnes/websocketd/releases/latest | grep -oP '"tag_name": "v\K[^"]+' || true)

if [ -z "$LATEST" ] && [ -z "$CURRENT" ]; then
    echo "ERROR: Couldn't reach GitHub to download websocketd. Try again later."
    exit 1
elif [ -z "$LATEST" ]; then
    echo "Couldn't check for updates, keeping websocketd $CURRENT"
elif [ "$CURRENT" != "$LATEST" ]; then
    echo "Installing websocketd: ${CURRENT:-none} -> $LATEST"
    wget -q "https://github.com/joewalnes/websocketd/releases/download/v${LATEST}/websocketd-${LATEST}-linux_amd64.zip" -O /tmp/ws.zip
    unzip -o /tmp/ws.zip -d /tmp/ws
    mv /tmp/ws/websocketd /usr/local/bin/websocketd
    chmod +x /usr/local/bin/websocketd
    rm -rf /tmp/ws /tmp/ws.zip
else
    echo "websocketd up to date ($CURRENT)"
fi

echo "=== .env ==="
if [ ! -f "$INSTALL_DIR/.env" ]; then
    cp "$INSTALL_DIR/.env.example" "$INSTALL_DIR/.env"
fi
source "$INSTALL_DIR/.env"

echo "=== Directories & permissions ==="
mkdir -p "$DOWNLOAD_DIR" /var/lib/ffmpeg-webhook
chmod +x "$INSTALL_DIR/scripts/"*.sh "$INSTALL_DIR/scripts/"*.py

echo "=== systemd ==="
cp "$INSTALL_DIR/config/webhook.service"    /etc/systemd/system/
cp "$INSTALL_DIR/config/websocketd.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable webhook.service websocketd.service
systemctl restart webhook.service websocketd.service

echo ""
echo "=== Done ==="
IP=$(hostname -I | awk '{print $1}')
echo "Webhook:   http://${IP}:${WEBHOOK_PORT}/hooks/download-stream"
echo "Dashboard: http://${IP}:${WEBSOCKET_PORT}/"
echo ""
echo "webhook:    $(webhook -version 2>&1)"
echo "ffmpeg:     $(ffmpeg -version 2>&1 | head -1)"
echo "websocketd: $(websocketd --version 2>&1)"
echo ""
echo ">>> Downloads go to $DOWNLOAD_DIR"
echo ">>> Change DOWNLOAD_DIR in $INSTALL_DIR/.env (no restart needed)"
