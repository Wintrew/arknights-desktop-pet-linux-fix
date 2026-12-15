"""Prepare and test optional tracking models, then package a separate Windows ZIP.

    uv venv build/mocap-venv --python 3.12
    uv pip install --python build/mocap-venv/Scripts/python.exe -r packaging/requirements-mocap.txt
    build/mocap-venv/Scripts/python.exe packaging/build-mocap.py --prepare

Omit --prepare to also build build/ArknightsMotion-Windows-x64.zip. Extract beside
ArknightsDesktopPet.exe. Both checks use synthetic pixels and never open a device.
"""
import argparse
import hashlib
from importlib.metadata import distributions
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
WORKER = ROOT / "deskpet/mocap/worker.py"
MODELS = BUILD / "mocap-models"
HASHES = {
    "pose_landmarker_lite": "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
    "face_landmarker": "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    "hand_landmarker": "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
}


def prepare():
    MODELS.mkdir(parents=True, exist_ok=True)
    for model, expected in HASHES.items():
        path = MODELS / (model + ".task")
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
            continue
        group = model.removesuffix("_lite")
        url = f"https://storage.googleapis.com/mediapipe-models/{group}/{model}/float16/1/{path.name}"
        with urlopen(url, timeout=60) as response:
            data = response.read(10 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Checksum mismatch for {model}")
        path.write_bytes(data)


def check(program, folder):
    # QProcess keeps stdin open while models load. Closing it via communicate()
    # before the first result would mask a Windows startup deadlock.
    with subprocess.Popen([*program, "--check", "--models", folder],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            code = process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            raise
        if code:
            raise subprocess.CalledProcessError(code, process.args)
        result = json.loads(process.stdout.read())
    if result["tracked"] is not False:
        raise RuntimeError("Unexpected tracking result for a blank image")


def notices(folder):
    folder.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", folder)
    shutil.copy2(ROOT / "THIRD_PARTY.md", folder)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    for dist in distributions():
        for relative in dist.files or ():
            if not relative.name.lower().startswith(("license", "notice", "copying")):
                continue
            target = folder / dist.name / relative
            if ".." not in relative.parts and relative.locate().is_file():
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(relative.locate(), target)
    (folder / "models.txt").write_text(
        "Google MediaPipe Tasks, float16 v1\n"
        + "".join(f"https://storage.googleapis.com/mediapipe-models/{model.removesuffix('_lite')}/"
                  f"{model}/float16/1/{model}.task  SHA256 {digest}\n" for model, digest in HASHES.items()),
        encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Only download and test the models")
    args = parser.parse_args()
    prepare()
    check([sys.executable, WORKER], MODELS)
    if args.prepare:
        return
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Build with x64 Python on Windows.")
    work = BUILD / "mocap-package"
    # Keep stdin/stdout connected to QProcess for pose data and shutdown.
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onedir",
        "--specpath", work, "--distpath", work / "dist", "--workpath", work / "work",
        "--name", "ArknightsMotion", "--hidden-import", "mediapipe.tasks.c",
        "--collect-binaries", "mediapipe", "--exclude-module", "sounddevice",
        "--exclude-module", "tkinter", WORKER,
    ], check=True, cwd=ROOT)
    bundle = work / "dist/ArknightsMotion"
    (bundle / "models").mkdir()
    for model in HASHES:
        shutil.copy2(MODELS / (model + ".task"), bundle / "models")
    notices(bundle / "Licenses")
    check([bundle / "ArknightsMotion.exe"], bundle / "models")
    archive = shutil.make_archive(str(BUILD / "ArknightsMotion-Windows-x64"), "zip", bundle.parent, bundle.name)
    print(archive)


if __name__ == "__main__":
    main()
