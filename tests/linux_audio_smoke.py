"""Check a built libamiya.so with a private PulseAudio server and virtual outputs.

Run as the desktop user: python tests/linux_audio_smoke.py /path/to/libamiya.so
Requires pulseaudio, pactl and paplay. No physical sound device is used.
For PipeWire use dbus-run-session -- python tests/linux_audio_smoke.py LIB --pipewire
with pipewire-pulse and wireplumber installed.
"""
import argparse
from array import array
import ctypes
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deskpet.animation.music import MusicInput


def wait_for(check, description, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.03)
    raise AssertionError(f"Timed out waiting for {description}")


def pactl(*args):
    return subprocess.check_output(["pactl", *args], text=True, timeout=3)


def listening_to(sink):
    sources = [row.split() for row in pactl("list", "short", "sources").splitlines()]
    monitor = next(row[0] for row in sources if row[1] == sink + ".monitor")
    streams = [row.split() for row in pactl("list", "short", "source-outputs").splitlines()]
    return len(streams) == 1 and streams[0][1] == monitor


def make_clicks(path):
    rate = 16000
    samples = array("h")
    for i in range(rate * 10):
        t = i / rate
        kick = .65 * math.exp(-(t % .5) * 22) * math.sin(2 * math.pi * 82 * t)
        chord = .06 * math.sin(2 * math.pi * 440 * t)
        samples.append(round(32767 * (kick + chord)))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", ""))
        wav.writeframes(samples.tobytes())


def capture(api):
    music = MusicInput(api)
    music.thread.start()
    return music


def check_clicks(music, sink, directory):
    clicks = directory / "120-bpm.wav"
    make_clicks(clicks)
    player = subprocess.Popen(["paplay", f"--device={sink}", str(clicks)])
    try:
        wait_for(lambda: music.state.locked and abs(60/music.state.period - 120) < 3,
                 "120 BPM from real playback", 10)
        print(f"Default output monitor captured {60/music.state.period:.1f} BPM", flush=True)
    finally:
        player.terminate()
        player.wait(timeout=3)


def verify_pipewire(path, directory):
    os.environ.update(XDG_RUNTIME_DIR=str(directory), PIPEWIRE_RUNTIME_DIR=str(directory),
                      XDG_CONFIG_HOME=str(directory), XDG_STATE_HOME=str(directory),
                      XDG_CACHE_HOME=str(directory), PULSE_SERVER=f"unix:{directory}/pulse/native")
    services = []
    try:
        services.append(subprocess.Popen(["pipewire"]))
        wait_for(lambda: (directory / "pipewire-0").exists(), "PipeWire core")
        services.append(subprocess.Popen(["wireplumber"]))
        services.append(subprocess.Popen(["pipewire-pulse"]))
        wait_for(lambda: (directory / "pulse/native").exists(), "PipeWire Pulse socket")
        server = pactl("info")
        assert "PipeWire" in server, server
        name = "arkpet_pipewire"
        pactl("load-module", "module-null-sink", f"sink_name={name}")
        pactl("set-default-sink", name)
        music = capture(ctypes.CDLL(str(path)))
        try:
            wait_for(lambda: listening_to(name), "PipeWire output monitor")
            check_clicks(music, name, directory)
        finally:
            music.stop_event.set()
            music.thread.join(1)
        assert not music.thread.is_alive() and not music.error, music.error
    finally:
        for service in reversed(services):
            service.terminate()
            service.wait(timeout=3)


def verify(path, directory):
    endpoint = directory / "pulse.sock"
    # Use a private socket and state directory even on a real desktop.
    os.environ.update(PULSE_SERVER=f"unix:{endpoint}", XDG_RUNTIME_DIR=str(directory),
                      XDG_CONFIG_HOME=str(directory), PULSE_CLIENTCONFIG=os.devnull,
                      PULSE_STATE_PATH=str(directory), PULSE_RUNTIME_PATH=str(directory),
                      PULSE_COOKIE=str(directory / "cookie"))
    api = ctypes.CDLL(str(path))
    missing = capture(api)
    missing.thread.join(5)
    assert not missing.thread.is_alive() and "PulseAudio" in missing.error, missing.error
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stalled:
        stalled.bind(str(endpoint))
        stalled.listen(1)
        pending = capture(api)
        stalled.settimeout(2)
        connection, _ = stalled.accept()
        with connection:
            pending.stop_event.set()
            pending.thread.join(1)
            assert not pending.thread.is_alive(), "Stop blocked during server negotiation"
    endpoint.unlink()

    main, other = "arkpet_speaker", "arkpet_headphones"
    command = ["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1", "--use-pid-file=no",
               "-L", f"module-native-protocol-unix socket={endpoint} auth-anonymous=1",
               "-L", f"module-null-sink sink_name={main}",
               "-L", f"module-null-sink sink_name={other}"]
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    music = None
    try:
        def ready():
            if server.poll() is not None:
                return True
            result = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True, timeout=3)
            return result.returncode == 0 and other in result.stdout

        wait_for(ready, "private sound server")
        if server.poll() is not None:
            raise RuntimeError(server.stderr.read())
        pactl("set-default-sink", main)
        # Choosing the default input would connect to the wrong monitor.
        pactl("set-default-source", other + ".monitor")
        music = capture(api)
        wait_for(lambda: listening_to(main), "only the default output monitor")
        check_clicks(music, main, directory)
        pactl("set-default-sink", other)
        wait_for(lambda: listening_to(other), "new default output monitor")
        modules = pactl("list", "short", "modules").splitlines()
        unplug = next(row.split()[0] for row in modules if f"sink_name={other}" in row)
        pactl("unload-module", unplug)
        wait_for(lambda: listening_to(main), "remaining output after unplugging the current one")
        # The output controls its monitor's suspend state.
        pactl("suspend-sink", main, "1")
        music.stop_event.set()
        music.thread.join(1)
        assert not music.thread.is_alive() and not music.error, music.error
        pactl("suspend-sink", main, "0")
        music = capture(api)
        wait_for(lambda: listening_to(main), "capture restart")
        server.terminate()
        server.wait(timeout=3)
        music.thread.join(2)
        assert not music.thread.is_alive() and music.error, "Audio server loss went undetected"
        print("Output switching, suspended stop, restart and missing/disconnected service passed")
    finally:
        if music is not None:
            music.stop_event.set()
            music.thread.join(1)
        server.terminate()
        server.wait(timeout=3)
        server.stderr.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    parser.add_argument("--pipewire", action="store_true", help="start a private PipeWire session instead")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="arkpet-audio-") as folder:
        check = verify_pipewire if args.pipewire else verify
        check(args.library.resolve(), Path(folder))
