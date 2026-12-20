#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -d build/Agastya.app ]]; then
  bash scripts/install.sh
fi

mkdir -p dist
DMG_PATH="dist/Agastya-macOS.dmg"
rm -f "$DMG_PATH"

hdiutil create \
  -volname "Agastya" \
  -srcfolder build/Agastya.app \
  -ov \
  -format UDZO \
  "$DMG_PATH"

(cd dist && shasum -a 256 Agastya-macOS.dmg > SHA256SUMS)
echo "Created $DMG_PATH and dist/SHA256SUMS"
