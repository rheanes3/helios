#!/usr/bin/env bash
set -euo pipefail

APP=aster
ROOT=$(cd "$(dirname "$0")/.." && pwd)
INSTALL_DIR="$HOME/.local/share/$APP"
SERVICE_DIR="$HOME/.config/systemd/user"

mkdir -p "$INSTALL_DIR" "$SERVICE_DIR"

echo "Installing Aster (user scope)..."

rsync -av \
  --exclude ".git" \
  --exclude ".venv" \
  --exclude "__pycache__" \
  --exclude ".pytest_cache" \
  --exclude ".ruff_cache" \
  "$ROOT/" "$INSTALL_DIR/"

python3 -m venv "$INSTALL_DIR/.venv"
"$INSTALL_DIR/.venv/bin/python" -m pip install --upgrade pip wheel
"$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"

sed "s|__ASTER_ROOT__|$INSTALL_DIR|g" "$ROOT/services/aster-agent.service" > "$SERVICE_DIR/aster-agent.service"
sed "s|__ASTER_ROOT__|$INSTALL_DIR|g" "$ROOT/services/aster-indexer.service" > "$SERVICE_DIR/aster-indexer.service"

systemctl --user daemon-reload

echo "Install complete"
echo "Enable services with:"
echo "  systemctl --user enable --now aster-agent.service"
echo "  systemctl --user enable --now aster-indexer.service"
