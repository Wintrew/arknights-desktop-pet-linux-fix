"""Build the portable Linux archive or verify the installed archive on an X11 desktop."""
import configparser
import ctypes
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "ArknightsDesktopPet"
VERSION = (ROOT / "packaging/VERSION").read_text(encoding="ascii").strip()
MACHINES = {"x86_64": "2.35", "aarch64": "2.39"}


def build(machine):
    """为指定 Linux 架构编译原生库并构建可分发的桌宠压缩包。"""
    sys.path.insert(0, str(ROOT))
    from deskpet.animation.rig import library_path

    library_path()
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                   cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), check=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
                    "packaging/desktop-pet.spec"], cwd=ROOT, check=True)
    dist = ROOT / "dist"
    for file in ("LICENSE", "README.md", "REFERENCES.md", "THIRD_PARTY.md"):
        shutil.copy2(ROOT / file, dist / FOLDER / file)
    name = f"Arknights-Desktop-Pet-{VERSION}-Linux-{machine}"
    with tempfile.TemporaryDirectory(dir=dist) as scratch:
        result = Path(shutil.make_archive(str(Path(scratch) / name), "gztar", dist, FOLDER))
        from check_package_size import check_size
        check_size(result)
        result.replace(dist / result.name)
    print(dist / f"{name}.tar.gz", flush=True)


def wait_for_tray(tray):
    """等待 X11 注册托盘管理器，超时则报告启动故障。"""
    x11 = ctypes.CDLL("libX11.so.6")
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XGetSelectionOwner.restype = ctypes.c_ulong
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    display = x11.XOpenDisplay(None)
    if not display:
        raise RuntimeError("Run verification inside an X11 session")
    try:
        atom = x11.XInternAtom(display, b"_NET_SYSTEM_TRAY_S0", 0)
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if x11.XGetSelectionOwner(display, atom):
                return
            if tray.poll() is not None:
                break
            time.sleep(.05)
        raise RuntimeError("The X11 tray host did not acquire its tray selection")
    finally:
        x11.XCloseDisplay(display)


def verify(archive, machine):
    """将压缩包解包到临时目录，验证 Linux 桌宠的安装内容和启动流程。"""
    with tempfile.TemporaryDirectory(prefix="明日方舟 测试 ") as scratch:
        where = Path(scratch)
        # GNU tar restores both executable permissions and PyInstaller's symlinks.
        subprocess.run(["tar", "-xzf", archive, "-C", where], check=True)
        folder = where / FOLDER
        program = folder / FOLDER
        bundle = folder / "_internal"
        lib = bundle / "libamiya.so"
        # Reproduce the EXE bootloader's search path for standalone ldd/ctypes checks.
        linker = dict(os.environ, LD_LIBRARY_PATH=str(bundle))
        targets = [program, lib, bundle / "PySide6/Qt/plugins/platforms/libqxcb.so"]
        for target in targets:
            output = subprocess.check_output(["ldd", str(target)], env=linker, text=True)
            if "not found" in output:
                raise RuntimeError(f"Missing dependencies of {target.name}:\n{output}")
            if target == lib:
                print(output, flush=True)
                if not any("libpulse.so.0 => /" in line and str(bundle) not in line
                           for line in output.splitlines()):
                    raise RuntimeError("The audio backend must load the host PulseAudio client library")
        print(f"Testing {machine}, built for glibc {MACHINES[machine]}+, host {os.confstr('CS_GNU_LIBC_VERSION')}", flush=True)

        env = dict(os.environ, QT_QPA_PLATFORM="xcb", XDG_CONFIG_HOME=str(where / "设置目录"),
                   XDG_DATA_HOME=str(where / "资源目录"))
        run_from = where / "工作 目录"
        run_from.mkdir()
        subprocess.run([program, "--check-assets"], cwd=run_from, env=env, check=True, timeout=180)
        launcher = Path(subprocess.check_output([program, "--install-launcher"], cwd=run_from, env=env,
                                                text=True, timeout=30).strip())
        settings = configparser.ConfigParser(interpolation=None)
        settings.read(launcher, encoding="utf-8")
        if (launcher.parent != Path(env["XDG_DATA_HOME"]) / "applications"
                or Path(settings["Desktop Entry"]["Icon"]) != bundle / "packaging/Amiya.png"
                or not Path(settings["Desktop Entry"]["Icon"]).is_file()):
            raise RuntimeError("The Linux menu launcher could not reference the bundled app icon")
        print("Linux menu launcher references the bundled application icon.", flush=True)
        tray = subprocess.Popen(["trayer", "--edge", "top", "--align", "right"], cwd=run_from, env=env)
        try:
            wait_for_tray(tray)
            subprocess.run([program, "--check-linux-desktop"], cwd=run_from, env=env,
                           check=True, timeout=60)
            # Exercise regular startup too, including selecting xcb automatically.
            normal = env.copy()
            normal.pop("QT_QPA_PLATFORM")
            app = subprocess.Popen([program], cwd=run_from, env=normal)
            try:
                subprocess.run(["xdotool", "search", "--sync", "--onlyvisible", "--name", "^阿米娅$"],
                               cwd=run_from, env=normal, check=True, timeout=30)
                if app.poll() is not None:
                    raise RuntimeError(f"The desktop pet exited during startup ({app.returncode})")
            finally:
                app.terminate()
                app.wait(timeout=15)
        finally:
            tray.terminate()
            tray.wait(timeout=10)
        subprocess.run([sys.executable, str(ROOT / "tests/linux_audio_smoke.py"), str(lib)],
                       cwd=run_from, check=True, timeout=90)


if __name__ == "__main__":
    machine = platform.machine()
    if sys.platform != "linux" or machine not in MACHINES:
        raise SystemExit("Use a native x86_64 or aarch64 Linux environment.")
    if len(sys.argv) == 1:
        build(machine)
    elif len(sys.argv) == 3 and sys.argv[1] == "--verify":
        verify(Path(sys.argv[2]).resolve(), machine)
    else:
        raise SystemExit("Usage: build-linux.py [--verify archive.tar.gz]")
