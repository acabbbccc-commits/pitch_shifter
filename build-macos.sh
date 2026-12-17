#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $(uname -s) != Darwin ]]; then
    echo "Run this build on macOS." >&2
    exit 1
fi

arch=$(python3 -c 'import platform; print(platform.machine())')
dest="release/macos-$arch"
app="$dest/ToneCut-Eraser.app"
python3 -m PyInstaller --noconfirm --distpath "$dest" --workpath "build_macos/$arch" ToneCut.spec
codesign --verify --deep --strict "$app"
QT_QPA_PLATFORM=offscreen "$app/Contents/MacOS/ToneCut-Eraser" --smoke-test
ditto -c -k --keepParent "$app" "$dest/ToneCut-Eraser-macOS-$arch.zip"
