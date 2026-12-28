from pathlib import Path
from importlib.metadata import distribution
import os
import ssl
import sys
import sysconfig

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from deskpet import APP_ICON
from deskpet.animation.role_assets import BUILTIN_ROLES, SHARED_FILES, role_files

assets = root / "assets"
bundled_assets = {*SHARED_FILES, "social/operator_cards.json"}
roles = BUILTIN_ROLES
if sys.platform == "win32":
    bundled_assets.update(("shaders/pet_mesh.vert.qsb", "shaders/pet_mesh.frag.qsb"))
    # Include both studio roles for offline demos on Windows.
    roles = (*roles, "尤里卡", "凯尔希")
for role in roles:
    bundled_assets.update(role_files(role))
asset_data = [(str(assets / name), str(Path("assets") / Path(name).parent))
              for name in sorted(bundled_assets)]
asset_data.append((str(assets / "rooms"), "assets/rooms"))

# Some Python distributions load this file beside ssl.py for every SSLContext.
# PyInstaller collects the module but cannot infer this runtime data dependency.
rejected_cas = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
if rejected_cas.is_file():
    asset_data.append((str(rejected_cas), "."))

# Opt-in offline previews use exactly the same verified packs as the role picker.
# Standard releases continue to install optional role resources on demand.
if os.environ.get("DESKPET_INCLUDE_PERFORMANCES") == "1":
    from deskpet.animation.performances import PERFORMANCES
    from deskpet.animation.role_assets import PACK_REPOSITORY_PATH, pack_filename, read_action_archive
    for action in PERFORMANCES:
        archive = root / PACK_REPOSITORY_PATH / pack_filename(action)
        read_action_archive(archive, action)
        asset_data.append((str(archive), str(PACK_REPOSITORY_PATH)))

windows = sys.platform == "win32"
macos = sys.platform == "darwin"
python_license = Path(sys.base_prefix) / "LICENSE.txt" if windows else Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
if windows:
    native_library, icon = root / "build/amiya.dll", str(root / "packaging/Amiya.ico")
elif macos:
    native_library, icon = root / "build/release/libamiya.dylib", str(root / "build/release/Amiya.icns")
else:
    native_library, icon = root / "build/libamiya.so", None
notices = [
    (str(root / "LICENSE"), "Licenses"),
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

if sys.platform.startswith("linux"):
    from PyInstaller.utils.hooks import collect_submodules
    # python-xlib loads protocol extensions and platform transports by name.
    xlib_imports = collect_submodules("Xlib")
    for pkg in ("python-xlib", "six"):
        for rel in distribution(pkg).files or ():
            if rel.name.startswith(("LICENSE", "COPYING")):
                notices.append((str(distribution(pkg).locate_file(rel)), f"Licenses/{pkg}"))
else:
    xlib_imports = []
if not macos:
    for pkg in ("cryptography", "cffi", "pycparser"):
        dist = distribution(pkg)
        for rel in dist.files or ():
            if rel.name.startswith(("LICENSE", "COPYING")):
                notices.append((str(dist.locate_file(rel)), f"Licenses/{pkg}"))
analysis = Analysis(
    [str(root / "pet.py")], pathex=[str(root)], hiddenimports=xlib_imports,
    excludes=["cryptography"] if macos else [],
    binaries=[(str(native_library), ".")],
    datas=[*asset_data, (str(APP_ICON), "packaging"),
           (str(root / "packaging/VERSION"), "packaging"), *notices],
)
if sys.platform.startswith("linux"):
    import subprocess

    # PulseAudio's client and private companion must come from the same distro.
    # Keep both on the host, including when PyInstaller follows libamiya's dependencies.
    analysis.binaries = [item for item in analysis.binaries if not
                         Path(item[0]).name.startswith(("libpulse.so", "libpulsecommon-"))]
    paths = set()
    for _, src, kind in analysis.binaries:
        if kind != "BINARY":
            continue
        source = Path(src).resolve()
        if source.is_relative_to("/usr/lib") or source.is_relative_to("/lib"):
            paths.add(str(source))
            # Debian package records can retain names from before the /usr merge.
            paths.add(str(source).removeprefix("/usr") if source.is_relative_to("/usr") else "/usr" + str(source))
    if paths and Path("/usr/bin/dpkg-query").exists():
        result = subprocess.run(["dpkg-query", "-S", *sorted(paths)], capture_output=True, text=True)
        packages = {line.split(":", 1)[0] for line in result.stdout.splitlines()}
        for package in sorted(packages):
            copyright = Path("/usr/share/doc", package, "copyright")
            if copyright.is_file():
                analysis.datas.append((f"Licenses/Ubuntu/{package}/copyright", str(copyright), "DATA"))
        for license in Path("/usr/share/common-licenses").iterdir():
            if license.is_file():
                analysis.datas.append((f"Licenses/Ubuntu/common-licenses/{license.name}", str(license), "DATA"))
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="ArknightsDesktopPet",
          console=False, target_arch="universal2" if macos else None, icon=icon)
files = COLLECT(exe, analysis.binaries, analysis.datas, name="ArknightsDesktopPet")
if macos:
    release_version = (root / "packaging/VERSION").read_text(encoding="ascii").strip()
    app = BUNDLE(files, name="Arknights Desktop Pet.app", icon=str(root / "build/release/Amiya.icns"),
                 bundle_identifier="io.github.tangjiewei0336.arknights-desktop-pet",
                 info_plist={"CFBundleDisplayName": "明日方舟桌宠", "CFBundleShortVersionString": release_version.split("-")[0],
                             "CFBundleVersion": "45", "LSMinimumSystemVersion": "14.4", "LSUIElement": True,
                             "NSAudioCaptureUsageDescription": "开启随音乐起舞时，在本机分析系统音频的节拍和强弱，驱动桌宠跳舞。",
                             "NSLocalNetworkUsageDescription": "发现开启穿屏的桌宠，让角色在局域网电脑间串门，并向你选定的设备投递文件。"})
