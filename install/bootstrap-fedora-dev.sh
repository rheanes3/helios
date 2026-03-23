#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PKGS=(
  git
  python3
  python3-devel
  gcc
  gcc-c++
  make
  gtk4
  libadwaita
  gobject-introspection
  python3-gobject
  rsync
  curl
  jq
  shellcheck
)

echo "Installing/updating Fedora development packages..."
sudo dnf install -y "${PKGS[@]}"

echo "Creating or refreshing local virtual environment..."
if [[ -d .venv ]]; then
  rm -rf .venv
fi
python3 -m venv .venv

source .venv/bin/activate
python -m pip install --upgrade pip wheel setuptools
pip install -r requirements.txt -r requirements-dev.txt

echo
echo "Done. Environment is ready."
echo "Next steps:"
echo "  source .venv/bin/activate"
echo "  make lint"
echo "  make test"
echo "  make run-agent"
