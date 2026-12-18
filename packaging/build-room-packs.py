"""Compile the offline GLB export into independently installable rooms.

Build dependencies: NumPy, Pillow, and for --previews the desktop runtime.
The input is the extracted library (data, 主题家具, 通用资源).  No absolute
source paths, raw bundles or dependency on Unity are shipped with the app.
"""
import argparse
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ASSETS = ROOT / "assets" / "rooms"


def read(path):
    return json.loads(path.read_bytes())


def transform(node):
    x, y, z, w = node["rotation"]
    mat = np.eye(4)
    mat[:3, :3] = np.array([
        [1-2*y*y-2*z*z, 2*x*y-2*w*z, 2*x*z+2*w*y],
        [2*x*y+2*w*z, 1-2*x*x-2*z*z, 2*y*z-2*w*x],
        [2*x*z-2*w*y, 2*y*z+2*w*x, 1-2*x*x-2*y*y],
    ]) * node["scale"]
    mat[:3, 3] = node["translation"]
    return mat


def meshes(path):
    """Flatten scene 0 of the library's static GLBs, retaining the authored pivot."""
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20+length])
    binary = memoryview(data)[28+length:]

    def buf(index):
        view = doc["bufferViews"][index]
        start = view.get("byteOffset", 0)
        return binary[start:start+view["byteLength"]]

    def array(index):
        a = doc["accessors"][index]
        dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[a["componentType"]]
        return np.frombuffer(buf(a["bufferView"]), dtype).reshape((a["count"], -1))

    def walk(index, parent):
        node = doc["nodes"][index]
        matrix = parent @ transform(node)
        if "mesh" in node:
            for primitive in doc["meshes"][node["mesh"]]["primitives"]:
                attr = primitive["attributes"]
                material = doc["materials"][primitive["material"]]
                pos = array(attr["POSITION"]) @ matrix[:3, :3].T + matrix[:3, 3]
                uv = array(attr["TEXCOORD_0"]) if "TEXCOORD_0" in attr else np.zeros((len(pos), 2))
                triangles = array(primitive["indices"]).reshape(-1, 3)
                tex = material["pbrMetallicRoughness"].get("baseColorTexture")
                image = None
                if tex:
                    img = doc["images"][doc["textures"][tex["index"]]["source"]]
                    image = buf(img["bufferView"])
                yield node["name"], pos, uv, triangles, material, image
        for child in node.get("children", []):
            yield from walk(child, matrix)

    for index in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        yield from walk(index, np.eye(4))


@lru_cache(maxsize=24)
def encode(data):
    out = io.BytesIO()
    img = Image.open(io.BytesIO(data)).convert("RGBA") if data else Image.new("RGBA", (1, 1), "white")
    img.save(out, "WEBP", quality=93, method=3)
    return out.getvalue()


class Pack:
    def __init__(self):
        self.buffer = bytearray()
        self.textures = {}

    def texture(self, raw):
        key = hashlib.sha256(raw or b"").hexdigest()[:24] + ".webp"
        if key not in self.textures:
            self.textures[key] = encode(bytes(raw) if raw else b"")
        return key

    def mesh(self, pos, uv, triangles, texture, mode, tint=(1, 1, 1, 1), cutoff=0):
        start = len(self.buffer)
        self.buffer.extend(np.hstack((pos, uv)).astype("<f4").tobytes())
        self.buffer.extend(triangles.astype("<u4").tobytes())
        return [start, len(pos), triangles.size, texture, mode, tint, cutoff]

    def furniture(self, path):
        pieces = []
        for _, pos, uv, triangles, m, img in meshes(path):
            name = m["name"].lower()
            tint = m["pbrMetallicRoughness"]["baseColorFactor"]
            mode = m.get("alphaMode", "OPAQUE").lower()
            # KengoLight and lightFood are collection names, not light shaders.
            if "_furni_" in name and "light" in name.split("_furni_")[0]:
                mode = "mask" if "cutout" in name else "opaque"
                tint = (1, 1, 1, 1)
            elif "shadow" in name:
                mode = "shadow"
            elif mode == "blend" and ("light" in name or "glow" in name):
                mode = "light"
            pieces.append(self.mesh(pos, uv, triangles, self.texture(img), mode,
                                    tint, m.get("alphaCutoff", .5 if mode == "mask" else 0)))
        return pieces

    def shell(self, path, width, depth, surfaces):
        geometry = list(meshes(path))
        origin = next(p.min(axis=0) for name, p, *_ in geometry if name == "floor")
        parts = []
        for name, pos, uv, triangles, _, img in geometry:
            pos = pos - origin
            if name == "light":
                continue
            mode = "floor" if name == "floor" else "wall"
            if name in ("frame", "room_02"):
                # Follow the rear wall instead of obstructing wall decorations.
                mode = "frame"
                triangles = triangles[~np.all(pos[triangles, 1] > 9.999, axis=1)]
                cap = np.array([[0,10,depth], [0,10,0], [width,10,0], [width,10,depth],
                                [-1,11,depth], [-1,11,0], [width+1,11,0], [width+1,11,depth]])
                faces = np.array([[0,4,5], [0,5,1], [1,5,6], [1,6,2], [2,6,7], [2,7,3]])
                triangles = np.vstack([triangles, faces + len(pos)])
                uv = np.vstack([uv, np.repeat(uv[:1], 8, axis=0)])
                pos = np.vstack([pos, cap])
            elif name.startswith("room"):
                triangles = triangles[~np.all(pos[triangles, 1] > 9.999, axis=1)]
            slot = "FLOOR" if mode == "floor" else "WALLPAPER"
            parts.append(self.mesh(pos, uv, triangles, surfaces.get(slot) or self.texture(img), mode))
        return parts

    def write(self, path, manifest):
        blobs = {"room.json": json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode(),
                 "geometry.bin": self.buffer, **self.textures}
        tmp = path.with_suffix(".tmp")
        with ZipFile(tmp, "w") as archive:
            for name, value in blobs.items():
                info = ZipInfo(name)
                if not name.endswith(".webp"):
                    info.compress_type = ZIP_DEFLATED
                archive.writestr(info, value)
        tmp.replace(path)


def build(library, dest, folder, furniture):
    theme = read(folder / "主题与布局.json")["theme"]
    tid = theme["id"]
    meeting = theme["enableRoomType"] == 32
    width, depth = (46, 16) if meeting else (34, 10)
    pack = Pack()
    items, surfaces = {}, {}
    for row in read(folder / "资源对应.json"):
        fid = row["id"]
        src = furniture[fid]
        item = {k: src[k] for k in ("name", "width", "depth", "height", "location", "type")}
        item["rotate"] = src["enableRotate"]
        if row["model"]:
            item["parts"] = pack.furniture(folder / row["model"])
        else:
            item["texture"] = surfaces[item["type"]] = pack.texture((folder / row["textures"][0]).read_bytes())
        items[fid] = item
    room = library / "通用资源" / ("会客室" if meeting else "默认宿舍") / "模型"
    shell = pack.shell(next(room.glob("*.glb")), width, depth, surfaces)
    layout = [dict(pack=tid, id=e["furnitureId"], x=e["pos0"], y=e["pos1"], dir=e["dir"])
              for e in theme["quickSetup"]]
    path = dest / (tid + ".zip")
    pack.write(path, dict(id=tid, furniture=items, shell=shell, layout=layout))
    return dict(id=tid, name=theme["name"], width=width, depth=depth, count=len(items),
                size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def previews(dest):
    from unittest.mock import patch
    from deskpet.rooms import scene, store
    with patch.object(store, "pack_path", lambda tid: dest / (tid + ".zip")):
        for tid in store.catalog():
            frame = scene.render(scene.default_layout(tid), width=960)
            img = frame.image
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QImage, QPainter
            background = QImage(img.size(), QImage.Format_RGB32)
            background.fill(0x192433)
            painter = QPainter(background)
            painter.drawImage(0, 0, img)
            painter.end()
            thumb = background.scaledToWidth(480, Qt.SmoothTransformation)
            if not thumb.save(str(store.preview_path(tid)), "JPG", 86):
                raise OSError(tid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("library", type=Path)
    ap.add_argument("--destination", type=Path, default=ROOT / "room-packs/v1")
    ap.add_argument("--previews", action="store_true", help="Only regenerate thumbnails")
    args = ap.parse_args()
    if args.previews:
        previews(args.destination)
        return
    data = read(args.library / "data/building_data.json")["customData"]
    args.destination.mkdir(exist_ok=True, parents=True)
    ASSETS.mkdir(exist_ok=True, parents=True)
    themes = []
    for folder in sorted((args.library / "主题家具").iterdir()):
        if (folder / "资源对应.json").is_file():
            themes.append(build(args.library, args.destination, folder, data["furnitures"]))
            print(len(themes), themes[-1]["name"], themes[-1]["size"], flush=True)
    if {t["id"] for t in themes} != set(data["themes"]):
        raise ValueError("Incomplete library")
    (ASSETS / "catalog.json").write_text(json.dumps(dict(version=1, themes=themes),
                                                   ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
