"""Build and smoke-test a portable x64 Windows desktop pet."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "packaging/VERSION").read_text(encoding="ascii").strip()


def main():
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
        with tempfile.TemporaryDirectory(prefix="桌宠测试 ") as unpack:
            with zipfile.ZipFile(archive) as package:
                package.extractall(unpack)
            exe = Path(unpack) / folder / (folder + ".exe")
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
