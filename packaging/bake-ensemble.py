"""Verify and package registered performance resources from the user's local Spine 3.8 files.

Run from an x64 Developer Command Prompt on Windows, or use cc on macOS/Linux.
    python packaging/bake-ensemble.py /path/to/ArknightsResource --list
    python packaging/bake-ensemble.py /path/to/ArknightsResource --out build/ensemble

The offline renderer is compiled in build/. Neither it nor the source models
are added to the desktop pet distribution. Use --library for an existing build.
"""
import argparse
import ctypes as ct
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PySide6.QtCore import QBuffer, QIODevice, QRect, QRectF
from PySide6.QtGui import QBitmap, QGuiApplication, QImage, QPainter, QRegion

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deskpet.animation.performances import IDLES, IDLE_SHEET, PERFORMANCES, SHEET
from deskpet.animation.role_assets import build_role_pack
from deskpet.ensemble.packs import COLS, ROWS, SIZE


def renderer(library):
    p, i, f, s = ct.c_void_p, ct.c_int, ct.c_float, ct.c_char_p
    symbols = {
        "hang_open": (p, [s, i, s, i]),
        "hang_clip": (s, [p, i]),
        "hang_select": (i, [p, s]),
        "hang_reset": (None, [p, f]),
        "hang_quiet": (f, [p, s, f]),
        "hang_draw": (None, [p, p, i, p, i, i, f, i, s, s, s, s, s, s]),
        "model_prepare_atlas": (None, [p, i]),
        "model_close": (None, [p]),
    }
    if library is None:
        build = ROOT / "build/ensemble-renderer"
        build.mkdir(exist_ok=True, parents=True)
        source = ROOT / "vendor/spine-c"
        sources = [str(ROOT / "packaging/hang/pose.c"), *map(str, (source / "src/spine").glob("*.c"))]
        if sys.platform == "win32":
            library = build / "pose.dll"
            command = ["cl.exe", "/nologo", "/std:c11", "/wd4996", "/O1", "/TC", "/LD",
                       "/I"+str(source/"include"), *sources, "/link", "/OUT:"+str(library),
                       *("/EXPORT:"+name for name in symbols)]
        else:
            library = build / "pose.so"
            command = ["cc", "-shared", "-fPIC", "-O2", "-I"+str(source/"include"),
                       *sources, "-lm", "-o", str(library)]
        subprocess.run(command, cwd=build, check=True)
    api = ct.CDLL(str(library.resolve()))
    for name, (result, args) in symbols.items():
        symbol = getattr(api, name)
        symbol.argtypes, symbol.restype = args, result
    return api


def model_path(source, key):
    look = PERFORMANCES[key].source
    spine = source / "spine" if (source / "spine").is_dir() else source
    for path in (spine / key / look / "Front" / look, spine / key / look / "Spine" / look,
                 spine / look, spine / ("build_"+look)):
        if path.with_suffix(".skel").is_file():
            return path
    raise FileNotFoundError(f"No local Spine model for {key} under {source}")


def load(api, base):
    binary = base.with_suffix(".skel").read_bytes()
    if b"3.8." not in binary[:96]:
        raise ValueError(f"Expected Spine 3.8: {base}")
    tex = QImage(str(base.with_suffix(".png"))).convertToFormat(QImage.Format_RGBA8888)
    if tex.isNull():
        raise ValueError(f"Invalid texture: {base}")
    pixels = bytes(tex.constBits())
    partial = [n for n in range(3, len(pixels), 4) if 0 < pixels[n] < 255]
    if sum(max(pixels[n-3:n]) > pixels[n]+2 for n in partial) > len(partial)*.15:
        tex = tex.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    api.model_prepare_atlas(ct.addressof(ct.c_ubyte.from_buffer(tex.bits())), tex.width()*tex.height())
    lines = base.with_suffix(".atlas").read_text(encoding="utf-8").strip().splitlines()
    if "size:" not in lines[1]:
        lines.insert(1, f"size: {tex.width()},{tex.height()}")
    atlas = ("\n"+"\n".join(lines)+"\n").encode()
    model = api.hang_open(atlas, len(atlas), binary, len(binary))
    if not model:
        raise ValueError(f"Cannot load {base}")
    return model, tex


def render(api, model, texture, idle, clip, quiet):
    dim = 768
    buf = ct.addressof(ct.c_ubyte.from_buffer(texture.bits()))

    def snapshot():
        image = QImage(dim, dim, QImage.Format_RGBA8888_Premultiplied)
        api.hang_draw(model, ct.addressof(ct.c_ubyte.from_buffer(image.bits())), dim, buf,
                      texture.width(), texture.height(), 1., 0, *([None]*6))
        bounds = QRegion(QBitmap.fromImage(image.createAlphaMask())).boundingRect()
        if bounds.isEmpty() or not image.rect().adjusted(1, 1, -1, -1).contains(bounds):
            raise ValueError(f"Empty or cropped frame {index} in {clip}")
        return image.copy(bounds), bounds

    frames, area = [], QRect()
    for index in range(COLS*ROWS):
        if not api.hang_select(model, (clip if index else idle).encode()):
            raise ValueError(f"Unknown animation {clip}")
        api.hang_reset(model, max(0, index-1)/(COLS*ROWS-1))
        image, bounds = snapshot()
        area = area.united(bounds)
        frames.append((image, bounds))
    performance = encode(frames, area)
    if not quiet:
        return performance, None

    # Never rescale an idle by its own bounds. Both sheets must have the
    # same pixel grid, origin and baseline, including the legacy first cell.
    if not api.hang_select(model, idle.encode()):
        raise ValueError(f"Unknown animation {idle}")
    reference = frames[0]
    frames = []
    branch = quiet.branch.encode() if quiet.branch else None
    for index in range(COLS*quiet.rows):
        duration = api.hang_quiet(model, branch, index/(COLS*quiet.rows))
        if abs(duration-quiet.seconds) > .0001:
            raise ValueError(f"Missing branch or unexpected idle duration for {clip}")
        frames.append(snapshot())
    if reference != frames[0]:
        raise ValueError(f"Idle and performance origins differ for {clip}")
    return performance, encode(frames, area)


def encode(frames, area):
    sheet = QImage(COLS*SIZE, len(frames)//COLS*SIZE, QImage.Format_RGBA8888_Premultiplied)
    sheet.fill(0)
    scale = (SIZE-8)/max(area.width(), area.height())
    with QPainter(sheet) as painter:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        for i, (image, bounds) in enumerate(frames):
            x = SIZE*(i % COLS+.5) + (bounds.x()-area.center().x())*scale
            y = SIZE*(i // COLS+1)-4 + (bounds.y()-area.bottom()-1)*scale
            target = QRectF(x, y, image.width()*scale, image.height()*scale)
            if not QRectF(i%COLS*SIZE, i//COLS*SIZE, SIZE, SIZE).contains(target):
                raise ValueError(f"Frame {i} would overlap its neighbour")
            painter.drawImage(target, image)
    stream = QBuffer()
    stream.open(QIODevice.WriteOnly)
    if not sheet.save(stream, "WEBP", 93):
        raise ValueError("Qt WebP encoder unavailable")
    return bytes(stream.data())


def bake(api, key, args):
    action = PERFORMANCES[key]
    path = model_path(args.source, key)
    model, texture = load(api, path)
    try:
        clips = []
        while name := api.hang_clip(model, len(clips)):
            clips.append(name.decode())
        if args.list:
            print(action.slot, path.name, *clips)
            return
        idle = "Idle" if "Idle" in clips else "Relax"
        if path.name != action.source or action.clip not in clips:
            raise ValueError(f"Missing verified clip {action.source}/{action.clip}")
        data, waiting = render(api, model, texture, idle, action.clip, IDLES.get(key))
    finally:
        api.model_close(model)
    with tempfile.TemporaryDirectory() as directory:
        (Path(directory) / SHEET).write_bytes(data)
        if waiting:
            (Path(directory) / IDLE_SHEET).write_bytes(waiting)
        target = build_role_pack(key, args.out, assets=directory)
    print(target, action.clip, len(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "build/ensemble")
    parser.add_argument("--slot", choices=sorted({action.slot for action in PERFORMANCES.values()}))
    parser.add_argument("--library", type=Path)
    parser.add_argument("--list", action="store_true")
    options = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication([])
    library = renderer(options.library)
    count = 0
    for member, action in PERFORMANCES.items():
        if options.slot and options.slot != action.slot:
            continue
        try:
            bake(library, member, options)
            count += 1
        except FileNotFoundError as missing:
            if options.slot:
                raise
            print("Skipping", missing)
    if not count:
        parser.error("No matching Spine sources found")
