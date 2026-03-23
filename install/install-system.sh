#!/usr/bin/env bash
set -euo pipefail

APP=aster
ROOT=$(cd "$(dirname "$0")/.." && pwd)
INSTALL_DIR="/opt/$APP"

sudo mkdir -p "$INSTALL_DIR"

echo "Installing Aster (system scope)..."

sudo rsync -av \
  --exclude ".git" \
  --exclude ".venv" \
  --exclude "__pycache__" \
  --exclude ".pytest_cache" \
  --exclude ".ruff_cache" \
  "$ROOT/" "$INSTALL_DIR/"

sudo python3 -m venv "$INSTALL_DIR/.venv"
sudo "$INSTALL_DIR/.venv/bin/python" -m pip install --upgrade pip wheel
sudo "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"

sed "s|__ASTER_ROOT__|$INSTALL_DIR|g" "$ROOT/services/aster-agent.service" | sudo tee /etc/systemd/system/aster-agent.service >/dev/null
sed "s|__ASTER_ROOT__|$INSTALL_DIR|g" "$ROOT/services/aster-indexer.service" | sudo tee /etc/systemd/system/aster-indexer.service >/dev/null

sudo systemctl daemon-reload

echo "Install complete"
echo "Enable services with:"
echo "  sudo systemctl enable --now aster-agent.service"
echo "  sudo systemctl enable --now aster-indexer.service"
