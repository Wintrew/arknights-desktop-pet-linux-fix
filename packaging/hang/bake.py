"""Bake the nine rear Spine models into hand-anchored window animations.

Pass a directory containing the unpacked battle Back char_*.{skel,atlas,png}
triplets, and the compiled pose.c helper (--library). Run from the repo root.
The generator needs Pillow and PySide6.

    cc -shared -fPIC -O2 -Ivendor/spine-c/include packaging/hang/pose.c \
        vendor/spine-c/src/spine/*.c -o build/window-hang.so
    python packaging/hang/bake.py /path/to/back-triplets --library build/window-hang.so
"""
import argparse
import ctypes as ct
import json
import math
from pathlib import Path

from PIL import Image
from PySide6.QtGui import QImage


def sides(template):
    return [tuple(template.format(s=s).split()) for s in ("L", "R")]


ARMS = sides("B_{s}_Arm B_{s}_Forearm B_{s}_Hand")
LEGS = sides("B_{s}_Leg B_{s}_Calf B_{s}_Foot")
SUFFIX_LEGS = sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}")
MODELS = {
    "002_amiya": (ARMS, LEGS, (), -1),
    "202_demkni": (sides("B_{s}_Arm B_{s}_Shoulder B_{s}_Hand"), LEGS,
                   ("B_Shield", "B_Weapon", "B_Pinhead"), -1),
    "1031_slent2": ([("B_L_Arm", "B_L_Froearm_A", "B_L_C_Hand_B"),
                      ("B_R_Arm", "B_R_Froearm", "B_R_C_Hand_B")],
                     [("B_L_Leg", "B_L_Calf", "B_L_Foot_C"), ("B_R_Leg", "B_R_Calf", "B_R_Calfc")],
                     ("B_Weapon", "B_L_Weapon", "B_R_Weapon"), -1),
    "1041_angel2": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_2"), ("B_R_Arm", "B_R_Forearm", "B_R_Palm_2")],
                    [("B_L_Leg_A", "B_L_Calf_A", "B_L_Foot2"), ("B_R_Leg_A", "F_R_Calf2", "F_R_Foot_2")],
                    ("B_Vector", "C_"), 1),
    "249_mlyss": ([("B_Arm_L", "B_Forearm_L", "B_Hand_L_Close_01"), ("B_Arm_R", "B_Forearm_R", "B_Hand_R_Close")],
                  SUFFIX_LEGS, ("B_Weapon", "B_Um_"), -1),
    "4027_heyak": (ARMS, sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot"),
                   ("C_Weapon", "B_R_Fronttool", "B_L_Backweapon", "B_R_Backweapon",
                    "B_L_Box", "B_R_Box", "B_LD_Box", "B_RD_Box", "B_L_Frame", "B_R_Frame",
                    "B_Top", "B_Bagbox", "B_Greenline", "B_Green"), -1),
    "4119_wanqin": (sides("B_{s}_Arm B_{s}_Forearm B_{s}_Palm_1"), LEGS, ("B_Weapon",), 1),
    "4031_liesel": ([("B_L_Arm_C", "B_L_Arm_B", "F_L_C_Hand3"), ("B_R_Arm_B", "B_R_Arm_A", "F_L_C_Hand4")],
                    [("B_L_Leg_A", "B_L_Leg_B", "B_L_Foot"), ("B_R_Leg_C", "B_R_Leg_D", "B_R_Foot")],
                    ("F_Weapon",), -1),
    "4247_oxi": ([("B_Arm_R", "B_Forearm_R", "B_Hand_R_Close")], SUFFIX_LEGS,
                 ("F_Weapon", "B_Weapon", "F_Light", "B_Hand_R_Open"), 1),
}
DIM, SCALE, COUNT, COLS = 1000, 1.3, 25, 5


def library(path):
    api = ct.CDLL(str(path.resolve()))
    p, f, i, s = ct.c_void_p, ct.c_float, ct.c_int, ct.c_char_p
    for name, result, args in (
        ("hang_open", p, [s, i, s, i]), ("hang_reset", None, [p, f]),
        ("hang_hide", None, [p, s]), ("hang_leg", i, [p, s, s, s, f, f]),
        ("hang_arm", i, [p, s, s, s, f, f, ct.POINTER(f), i]),
        ("hang_draw", None, [p, p, i, p, i, i, f, i, s, s, s, s]),
        ("model_close", None, [p]), ("model_prepare_atlas", None, [p, i]),
    ):
        fun = getattr(api, name)
        fun.restype, fun.argtypes = result, args
    return api


def load_model(api, source, key, dim=DIM, scale=SCALE):
    arms, _, hide, _ = MODELS[key]
    base = source / ("char_" + key)
    atlas = Path("assets") / ("build_char_" + key) if key.endswith("angel2") else base
    texture = QImage(str(atlas.with_suffix(".png"))).convertToFormat(QImage.Format_RGBA8888)
    if texture.isNull():
        raise ValueError(atlas)
    pixels = bytes(texture.constBits())
    partial = [n for n in range(3, len(pixels), 4) if 0 < pixels[n] < 255]
    if sum(max(pixels[n-3:n]) > pixels[n]+2 for n in partial) > len(partial)*.15:
        texture = texture.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    api.model_prepare_atlas(ct.addressof(ct.c_ubyte.from_buffer(texture.bits())), texture.width()*texture.height())
    atlas_lines = atlas.with_suffix(".atlas").read_text().strip().splitlines()
    if "size:" not in atlas_lines[1]:
        atlas_lines.insert(1, f"size: {texture.width()},{texture.height()}")
    atlas_data = ("\n" + "\n".join(atlas_lines) + "\n").encode()
    skeleton = base.with_suffix(".skel").read_bytes()
    model = api.hang_open(atlas_data, len(atlas_data), skeleton, len(skeleton))
    if not model:
        raise ValueError(f"Cannot load {key}")
    pixels = bytes(texture.constBits())

    def draw(feet=False, grasp=False):
        img = QImage(dim, dim, QImage.Format_RGBA8888_Premultiplied)
        api.hang_draw(model, ct.addressof(ct.c_ubyte.from_buffer(img.bits())), dim, pixels,
                      texture.width(), texture.height(), scale, int(feet), arms[0][-1].encode() if grasp else None,
                      arms[1][-1].encode() if grasp and len(arms)>1 else None,
                      arms[0][1].encode() if grasp else None,
                      arms[1][1].encode() if grasp and len(arms)>1 else None)
        straight = img.convertToFormat(QImage.Format_RGBA8888)
        return Image.frombytes("RGBA", (dim, dim), bytes(straight.constBits()))

    def reset(phase=.08):
        api.hang_reset(model, phase)
        for slot in hide:
            api.hang_hide(model, slot.encode())

    return model, reset, draw


def bake(api, source, key, target):
    arms, legs, _, first_side = MODELS[key]
    model, reset, draw = load_model(api, source, key)
    try:
        reset()
        base_box = draw().getchannel("A").point(lambda a: 255 if a>=16 else 0).getbbox()
        base_feet = draw(True).getchannel("A").point(lambda a: 255 if a>=16 else 0).getbbox()
        standing = base_feet[3] - base_box[1]
        frames, points = [], []
        for idx in range(COUNT):
            reset()
            t = idx / (COUNT-1)
            # The hips lower first. After the toes clear the ledge, the knees unfold.
            extension = t*t*(3.-2.*t)
            drop = min(1., max(0., (t-.10)/.90))
            drop = drop*drop*(3.-2.*drop)
            hands = []
            for j, names in enumerate(arms):
                coords = (ct.c_float*2)()
                side = first_side * (1-2*j)
                args = [model, *(n.encode() for n in names), side, extension, coords]
                if not api.hang_arm(*args, 1):
                    raise ValueError(f"Missing hand binding {key} {names}")
                hands.append((args,coords))
            grip_y = min(coords[1] for _,coords in hands)
            for args,coords in hands:
                coords[1] = grip_y
                api.hang_arm(*args, 0)
            gx = DIM*.5 + SCALE*sum(p[0] for _,p in hands)/len(hands)
            gy = DIM*.72 - SCALE*sum(p[1] for _,p in hands)/len(hands)
            for j,names in enumerate(legs):
                # The single-handed operator's feet retain their actual screen orientation.
                side = (-1 if key=="4247_oxi" else first_side)*(1-2*j)
                if not api.hang_leg(model, *(n.encode() for n in names), side, drop):
                    raise ValueError(f"Missing leg binding {key} {names}")
            frame = draw(grasp=True)
            sole = draw(True).getchannel("A").point(lambda a: 255 if a>=24 else 0).getbbox()
            frames.append(frame)
            points.append((gx,gy,(sole[0]+sole[2])*.5,sole[3]))
    finally:
        api.model_close(model)
    boxes = [im.getchannel("A").point(lambda a: 255 if a>=6 else 0).getbbox() for im in frames]
    x, y = min(b[0] for b in boxes)-2, min(b[1] for b in boxes)-2
    r, b = max(b[2] for b in boxes)+2, max(b[3] for b in boxes)+2
    ratio = min(1., 400 / standing)
    w, h = round((r-x)*ratio), round((b-y)*ratio)
    sx, sy = w/(r-x), h/(b-y)
    sheet = Image.new("RGBA", (COLS*w, math.ceil(COUNT/COLS)*h))
    anchors = []
    for idx,(im,(gx,gy,fx,fy)) in enumerate(zip(frames,points)):
        cell = im.crop((x,y,r,b)).resize((w,h), Image.Resampling.LANCZOS)
        sheet.paste(cell, (idx%COLS*w,idx//COLS*h))
        anchors.append([round((gx-x)*sx,2),round((gy-y)*sy,2),round((fx-x)*sx,2),round((fy-y)*sy,2)])
    asset = "build_char_" + key
    sheet.save(target / (asset+".png"), compress_level=7)
    print(asset, (w,h), "grip to boots", anchors[0][3]-anchors[0][1], "->", anchors[-1][3]-anchors[-1][1], flush=True)
    return asset, {"cell":[w,h], "columns":COLS, "standing":round(standing*sy,2), "anchors":anchors}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--library", required=True, type=Path)
    args=parser.parse_args()
    target=Path("assets/hang")
    target.mkdir(parents=True,exist_ok=True)
    api=library(args.library)
    manifest=dict(bake(api,args.source,key,target) for key in MODELS)
    (target/"frames.json").write_text(json.dumps(manifest,separators=(",",":"))+"\n", encoding="utf-8")
