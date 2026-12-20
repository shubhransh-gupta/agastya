#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Installing Agastya Python brain..."
if command -v uv >/dev/null 2>&1; then
  uv sync --extra dev
else
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -e ".[dev]"
fi

if [[ "${1:-}" == "--brain" ]]; then
  echo "Brain ready at $ROOT_DIR/.venv"
  exit 0
fi

echo "==> Building Agastya.app (Swift release)..."
(cd macos && swift build -c release)
mkdir -p build/Agastya.app/Contents/MacOS build/Agastya.app/Contents/Resources
cp macos/.build/release/AgastyaApp build/Agastya.app/Contents/MacOS/AgastyaApp

cat > build/Agastya.app/Contents/Info.plist <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>AgastyaApp</string>
  <key>CFBundleIdentifier</key><string>dev.agastya.app</string>
  <key>CFBundleName</key><string>Agastya</string>
  <key>CFBundleVersion</key><string>0.2.0</string>
  <key>LSUIElement</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Agastya uses your microphone for voice commands.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>Agastya transcribes your voice commands locally.</string>
</dict>
</plist>
EOF

SIGN_ID="${AGASTYA_SIGNING_IDENTITY:--}"
codesign --force --deep --sign "$SIGN_ID" build/Agastya.app >/dev/null 2>&1 || true

echo ""
echo "Agastya.app built at $ROOT_DIR/build/Agastya.app"
echo "Run: open build/Agastya.app"
echo "Demo (no key): make demo"
