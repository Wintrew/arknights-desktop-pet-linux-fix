"""Build and smoke-test a portable x64 Windows desktop pet."""
from pathlib import Path
import ctypes
from ctypes import wintypes
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "packaging/VERSION").read_text(encoding="ascii").strip()


def verify_explorer_icon(exe):
    """让 Windows Shell 从解包后的 EXE 提取大小两种应用图标。"""
    extract = ctypes.WinDLL("shell32").ExtractIconExW
    extract.argtypes = (wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON),
                        ctypes.POINTER(wintypes.HICON), wintypes.UINT)
    extract.restype = wintypes.UINT
    destroy = ctypes.WinDLL("user32").DestroyIcon
    destroy.argtypes = (wintypes.HICON,)
    destroy.restype = wintypes.BOOL
    large = wintypes.HICON()
    small = wintypes.HICON()
    try:
        extract(str(exe), 0, ctypes.byref(large), ctypes.byref(small), 1)
        if not (large.value and small.value):
            raise RuntimeError(f"Windows Shell could not load the application icon: {exe}")
    finally:
        for icon in (large, small):
            if icon.value:
                destroy(icon)
    print("Windows Shell extracted the small and large application icons.", flush=True)


def main():
    """在 Windows x64 上编译骨骼库、运行测试并构建便携 ZIP，验证解包后可以启动。"""
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Build with x64 Python on Windows.")

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from deskpet.animation.rig import library_path

    library_path()
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], check=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
                    "packaging/desktop-pet.spec"], check=True)
    dist = ROOT / "dist"
    folder = "ArknightsDesktopPet"
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        archive = shutil.make_archive(str(Path(staging) / f"Arknights-Desktop-Pet-{VERSION}-Windows-x64"),
                                      "zip", dist, folder)
        from check_package_size import check_size
        check_size(archive)
        with tempfile.TemporaryDirectory(prefix="桌宠测试 ") as unpack:
            with zipfile.ZipFile(archive) as package:
                package.extractall(unpack)
            exe = Path(unpack) / folder / (folder + ".exe")
            verify_explorer_icon(exe)
            subprocess.run([exe, "--check-assets"], cwd=unpack, check=True, timeout=90)
            app = subprocess.Popen([exe], cwd=unpack)
            try:
                app.wait(timeout=4)
                raise RuntimeError(f"Desktop pet exited during startup ({app.returncode})")
            except subprocess.TimeoutExpired:
                pass
            finally:
                app.terminate()
                app.wait(timeout=15)
        target = dist / Path(archive).name
        os.replace(archive, target)
        print(target)


if __name__ == "__main__":
    main()
