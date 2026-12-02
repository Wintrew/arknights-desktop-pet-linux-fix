from pathlib import Path
from importlib.metadata import distribution
import sys
import sysconfig

root = Path(SPECPATH).parent
windows = sys.platform == "win32"
python_license = Path(sys.base_prefix) / "LICENSE.txt" if windows else Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
native_library = root / "build/amiya.dll" if windows else root / "build/release/libamiya.dylib"
notices = [
    (str(root / "THIRD_PARTY.md"), "Licenses"),
    (str(root / "vendor/spine-c/LICENSE"), "Licenses/Spine"),
    (str(root / "packaging/licenses/GPL-3.0.txt"), "Licenses/Qt"),
    (str(root / "packaging/licenses/LGPL-3.0.txt"), "Licenses/Qt"),
    (str(python_license), "Licenses/Python"),
]
for pkg in ("pyinstaller", "PySide6-Essentials", "shiboken6"):
    dist = distribution(pkg)
    for rel in dist.files or ():
        if rel.name == "COPYING.txt" or rel.name.endswith(".spdx.json"):
            notices.append((str(dist.locate_file(rel)), f"Licenses/{pkg}"))

analysis = Analysis(
    [str(root / "pet.py")], pathex=[str(root)],
    binaries=[(str(native_library), ".")],
    datas=[(str(root / "assets"), "assets"), (str(root / "packaging/Amiya.ico"), "packaging"), *notices],
)
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="ArknightsDesktopPet",
          console=False, target_arch=None if windows else "universal2",
          icon=str(root / ("packaging/Amiya.ico" if windows else "build/release/Amiya.icns")))
files = COLLECT(exe, analysis.binaries, analysis.datas, name="ArknightsDesktopPet")
if not windows:
    app = BUNDLE(files, name="Arknights Desktop Pet.app", icon=str(root / "build/release/Amiya.icns"),
                 bundle_identifier="io.github.tangjiewei0336.arknights-desktop-pet",
                 info_plist={"CFBundleDisplayName": "明日方舟桌宠", "CFBundleShortVersionString": "1.10.0",
                             "CFBundleVersion": "18", "LSMinimumSystemVersion": "14.4", "LSUIElement": True,
                             "NSAudioCaptureUsageDescription": "开启随音乐起舞时，在本机分析系统音频的节拍和强弱，驱动阿米娅跳舞。",
                             "NSLocalNetworkUsageDescription": "发现开启穿屏的桌宠，让角色在局域网电脑之间串门。"})
