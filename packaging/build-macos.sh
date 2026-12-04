#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python="${PET_BUILD_PYTHON:-.venv/bin/python}"
version=$(cat packaging/VERSION)
stage="build/release"
mkdir -p "$stage/Amiya.iconset" dist
cc -O2 -std=c99 -dynamiclib -arch arm64 -arch x86_64 -mmacosx-version-min=14.4 \
    -Ivendor/spine-c/include native/amiya.c native/media.m native/audio_mac.m -framework CoreAudio -framework QuartzCore -framework AppKit -framework ApplicationServices vendor/spine-c/src/spine/*.c -o "$stage/libamiya.dylib"
"$python" - <<'PY'
from pathlib import Path
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QImage, QPainter
from deskpet.animation.rig import Rig
rig = Rig()
rig.step(.2, 0, 0, 0)
icon = QImage(512, 512, QImage.Format_ARGB32_Premultiplied)
icon.fill(Qt.transparent)
painter = QPainter(icon)
painter.drawImage(QRectF(0, 0, 512, 512), rig.frame, QRectF(108, 5, 300, 300))
painter.end()
rig.close()
for size in (16, 32, 128, 256, 512):
    for density in (1, 2):
        suffix = "@2x" if density == 2 else ""
        path = Path("build/release/Amiya.iconset") / f"icon_{size}x{size}{suffix}.png"
        assert icon.scaled(size*density, size*density, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(path))
PY
iconutil -c icns "$stage/Amiya.iconset" -o "$stage/Amiya.icns"
"$python" -m PyInstaller --clean --noconfirm packaging/desktop-pet.spec
bundle="dist/Arknights Desktop Pet.app"
codesign --verify --deep --strict "$bundle"
"$bundle/Contents/MacOS/ArknightsDesktopPet" --check-assets
image=$(mktemp -d "$stage/image.XXXXXX")
trap 'rm -rf "$image"' EXIT
ditto "$bundle" "$image/Arknights Desktop Pet.app"
ln -sfn /Applications "$image/Applications"
hdiutil create -ov -format UDZO -fs HFS+ -volname "Arknights Desktop Pet" \
    -srcfolder "$image" "dist/Arknights-Desktop-Pet-$version-macOS-universal.dmg"
