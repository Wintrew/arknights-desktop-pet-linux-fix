"""Launch the released desktop pet inside a private Wayland compositor."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def check(archive):
    with tempfile.TemporaryDirectory(prefix="桌宠 Wayland ") as tmp:
        root = Path(tmp)
        runtime = root / "runtime"
        runtime.mkdir(mode=0o700)
        subprocess.run(["tar", "-xzf", archive, "-C", root], check=True)
        program = root / "ArknightsDesktopPet" / "ArknightsDesktopPet"
        env = dict(os.environ, XDG_RUNTIME_DIR=str(runtime), XDG_SESSION_TYPE="wayland",
                   XDG_CONFIG_HOME=str(root / "settings"))
        for key in ("DISPLAY", "WAYLAND_SOCKET", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"):
            env.pop(key, None)
        socket_dir = Path("/tmp/.X11-unix")
        before = set(socket_dir.glob("X[0-9]*"))
        socket = "wayland-test"
        log = root / "weston.log"
        compositor = subprocess.Popen(["weston", "--backend=headless", "--renderer=pixman",
                                       "--no-config", "--idle-time=0", "--xwayland",
                                       "--socket=" + socket, "--log=" + str(log)], env=env)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and compositor.poll() is None:
                displays = set(socket_dir.glob("X[0-9]*")) - before
                if len(displays) == 1 and (runtime / socket).is_socket():
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("Weston did not open its Wayland and X11 sockets")

            env.update(DISPLAY=":" + displays.pop().name[1:], WAYLAND_DISPLAY=socket)
            subprocess.run(["xdotool", "mousemove", "0", "0"], env=env, check=True, timeout=10)
            app = subprocess.Popen([program], env=env, cwd=root)
            try:
                # Finding the mapped window on Weston's own X server verifies
                # the normal launcher chose XWayland without a Qt override.
                result = subprocess.check_output(["xdotool", "search", "--onlyvisible", "--sync",
                                                  "--name", "^阿米娅$"], env=env, timeout=35, text=True)
                window = result.splitlines()[0]
                # A managed X window can be mapped while the Wayland compositor
                # ignores all subsequent moves. Check the desktop-space position.
                positions = []
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and app.poll() is None:
                    geometry = subprocess.check_output(["xdotool", "getwindowgeometry", "--shell", window],
                                                       env=env, timeout=5, text=True)
                    positions.append(int(dict(line.split("=", 1) for line in geometry.splitlines())["X"]))
                    if max(positions) - min(positions) >= 4:
                        break
                    time.sleep(.12)
                else:
                    raise RuntimeError(f"The pet did not walk on the XWayland desktop: {positions}")
                print(f"Weston/XWayland pet walked from x={positions[0]} to x={positions[-1]}", flush=True)
            finally:
                stop(app)
        except Exception:
            if log.exists():
                print(log.read_text(), file=sys.stderr)
            raise
        finally:
            stop(compositor)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
