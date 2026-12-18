"""Bake the workshop stool with the room renderer from a local v1 room pack.

Run python packaging/render_stool.py path/to/furni_set_elite.zip at the repo root.
"""
import argparse
import json
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deskpet import ROOT
from deskpet.animation.stool import SIZE
from deskpet.rooms import raster


VERTEX = struct.Struct("<5f")
SUPERSAMPLE = 4


def project(raw):
    # Orthographic view from just above the wheels. The depth axis is
    # perpendicular to the projected vertical so the seat hides its post.
    data = bytearray(len(raw))
    for i, (x, y, z, u, v) in enumerate(VERTEX.iter_unpack(raw)):
        sx = SIZE[0] / 2 + 256. * (x - 1.)
        sy = 448. - 256. * y + 64. * (z - 1.)
        depth = .5 - (z - 1. + .25 * y) / 2.5
        VERTEX.pack_into(data, i * VERTEX.size, sx * SUPERSAMPLE, sy * SUPERSAMPLE, depth, u, v)
    return bytes(data)


def render(pack):
    batches = []
    with ZipFile(pack) as archive:
        room = json.loads(archive.read("room.json"))
        model = room["furniture"]["furni_elite_stool_01"]
        blob = archive.read("geometry.bin")
        for start, count, size, texture, mode, tint, cutoff in model["parts"]:
            if mode == "shadow":
                # The projected room shadow only modulates an opaque floor.
                continue
            end = start + count * VERTEX.size
            image = QImage.fromData(archive.read(texture), "WEBP")
            batches.append((project(blob[start:end]), blob[end:end+size*4],
                            image, 1, mode, cutoff, tint))
    width, height = SIZE
    result, _, _ = raster.draw(width*SUPERSAMPLE, height*SUPERSAMPLE, batches, far_scale=1.)
    return result.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "assets/logos_stool.png")
    args = parser.parse_args()
    if not render(args.pack).save(str(args.output)):
        raise SystemExit(f"Could not write {args.output}")
