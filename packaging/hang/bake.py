"""Bake unarmed turn and hand-anchored window animations from rear Spine models.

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

from PIL import Image, ImageOps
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
    "4037_demetr": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_1"),
                     ("B_R_Arm", "B_R_Forearm", "B_R_Palm_1")],
                    [("B_L_Leg", "B_L_Calf", "B_L_Foot"), ("B_R_Leg", "B_R_Calf", "B_R_Foot_")],
                    ("B_C_Weapon",), 1),
    "4133_logos": ([("B_L_Arm", "B_L_Forearm", "B_La_Hand"),
                    ("B_R_Arm", "B_R_Forearm", "B_R_Fist")],
                   LEGS, ("F_Weapon", "B_Ball_b"), -1),
    "1028_texas2": (sides("B_Arm_{s} B_Forearm_{s} B_Hand_{s}_II_F"),
                    sides("B_Thigh_{s} B_Calf_{s} B_Foot_{s}"),
                    ("B_Weapon",), -1),
    # Both of Mon3tr's palms are inside the long sleeves in the rear idle.
    "4179_monstr": ([("B_L_Upperarm2", "B_SleeveL_B2", "B_SleeveL_C2"),
                     ("B_R_Upperarm4", "B_R_Forearm3", "B_New_SleeveR_C2")],
                    sides("B_{s}_Thigh2 B_{s}_Shank2 B_{s}_Foot2"), ("C_Weapon",), -1),
    "472_pasngr": ([("B_Arm_A", "B_Forearm_B", "F_Hand_C2"),
                    ("B_R_Arm", "B_R_Forearm", "B_R_Hand_A_a")],
                   sides("B_{s}_Leg B_{s}_Calf B_{s}_Foot_a"), ("F_Weapon", "F_Annex"), -1),
    "1035_wisdel": ([("B_L_Arm_1", "B_L_Forearm_1", "B_L_Hand2"),
                     ("B_R_Arm_1", "B_R_Forearm_1", "B_R_Hand_3")],
                    [("B_L_Leg_1", "B_L_CalB_01_1", "B_L_Foot_10"),
                     ("B_R_Leg_1", "B_R_CalB_1", "B_R_Foot_10")],
                    ("C_Weapon", "B_Knife"), -1),
    "4121_zuole": ([("B_L_Shoulder2", "B_L_Forearm", "B_L_Hand_quantou"),
                    ("B_R_Shoulder2", "b_R_Forearm", "B_R_A_Hand")],
                   LEGS, ("B_Weapon", "B_Scabbard"), -1),
    "4195_radian": (sides("B_{s}_Arm_I2 B_{s}_Forearm_I2 B_{s}_Hand_I2"),
                    sides("B_{s}_Leg_I2 B_{s}_Calf_I2 B_{s}_Foot_I3"), ("B_Card",), -1),
    "1016_agoat2": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_B"),
                     ("B_R_Arm", "B_R_Forearm", "B_R_Handclose")],
                    sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot"), ("C_Weapon", "C_Ling", "C_Leaf"), -1),
}
DIM, SCALE, COUNT, COLS = 1000, 1.3, 25, 5
# These base atlases contain all regions referenced by the battle Back skeleton
# at twice the battle atlas's texel density, including the trimmed offsets.
HD_REAR_ATLASES = {"1041_angel2", "4247_oxi", "1028_texas2"}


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


def prepare_bake_atlas(texture, lines):
    """Reconstruct each packed sprite separately before warping it through the mesh."""
    width, height = texture.width(), texture.height()
    source = Image.frombytes("RGBa", (width, height), bytes(texture.constBits()))
    factor = 3
    atlas = list(lines)
    sprites = []
    out_x = out_y = row_height = 0
    for i, line in enumerate(lines):
        field, sep, value = line.strip().partition(":")
        if not sep:
            continue
        if field == "rotate":
            # Spine 3.8 accepts true/false and explicit quarter turns.
            rotated = value.strip() in {"true", "90", "270"}
        elif field == "xy":
            x, y = map(int, value.split(","))
            coord_line = i
        elif field in {"size", "orig", "offset"} and i > 1:
            a, b = map(int, value.split(","))
            atlas[i] = f"  {field}: {a*factor},{b*factor}"
            if field != "size":
                continue
            w, h = (b, a) if rotated else (a, b)
            # Mesh attachments in polygon-packed atlases can have overlapping
            # rectangles. Repack the bake copy so each tile gets its own border.
            if out_x + w > width:
                out_y += row_height
                out_x = row_height = 0
            atlas[coord_line] = f"  xy: {out_x*factor},{out_y*factor}"
            sprites.append((x, y, w, h, out_x, out_y))
            out_x += w
            row_height = max(row_height, h)
    output = Image.new("RGBa", (width*factor, (out_y+row_height)*factor))
    atlas[1] = f"size: {output.width},{output.height}"
    for x, y, w, h, out_x, out_y in sprites:
        # Interpolate premultiplied color against transparent padding.
        sprite = ImageOps.expand(source.crop((x, y, x+w, y+h)), 2)
        box = (2, 2, 2+w, 2+h)
        sprite = sprite.resize((w*factor, h*factor), Image.Resampling.BICUBIC, box)
        output.paste(sprite, (out_x*factor, out_y*factor))
    return output, ("\n" + "\n".join(atlas) + "\n").encode()


def load_model(api, source, key, dim=DIM, scale=SCALE):
    arms, _, hide, _ = MODELS[key]
    base = source / ("char_" + key)
    atlas = Path("assets") / ("build_char_" + key) if key in HD_REAR_ATLASES else base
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
    reconstructed, atlas_data = prepare_bake_atlas(texture, atlas_lines)
    tw, th = reconstructed.size
    pixels = bytearray(reconstructed.tobytes())
    buf = (ct.c_ubyte * len(pixels)).from_buffer(pixels)
    api.model_prepare_atlas(buf, tw*th)
    skeleton = base.with_suffix(".skel").read_bytes()
    model = api.hang_open(atlas_data, len(atlas_data), skeleton, len(skeleton))
    if not model:
        raise ValueError(f"Cannot load {key}")

    def draw(feet=False, grasp=False):
        img = QImage(dim, dim, QImage.Format_RGBA8888_Premultiplied)
        api.hang_draw(model, ct.addressof(ct.c_ubyte.from_buffer(img.bits())), dim, buf,
                      tw, th, scale, int(feet), arms[0][-1].encode() if grasp else None,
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


def bake_turn(reset, draw, key, target):
    frames = []
    for i in range(8):
        phase = i / 8
        if key == "4027_heyak":
            phase = (.085 + .135*math.sin(math.tau*(i+.2)/8)) % 1.
        elif key == "4119_wanqin":
            phase = i / 16  # One complete motion of the twice-repeated idle.
        reset(phase)
        frame = draw()
        bounds = frame.getchannel("A").point(lambda a: 255*(a >= 12)).getbbox()
        feet = draw(feet=True).getchannel("A").point(lambda a: 255*(a >= 16)).getbbox()
        cx = round((feet[0]+feet[2])/2)
        if key in {"4119_wanqin", "4031_liesel", "4247_oxi"}:
            cx = (feet[0]+feet[2])//2
        frames.append((frame, bounds, cx, feet[3]))
    height = max(sole-bounds[1] for _, bounds, _, sole in frames) + 2
    radius = max(max(cx-bounds[0], bounds[2]-cx) for _, bounds, cx, _ in frames) + 2
    w, h = round(2*radius*440/height), 440
    sheet = Image.new("RGBA", (4*w, 2*h))
    for i, (frame, _, cx, sole) in enumerate(frames):
        cell = frame.crop((cx-radius, sole-height, cx+radius, sole))
        sheet.paste(cell.resize((w, h), Image.Resampling.LANCZOS), (i%4*w, i//4*h))
    sheet.save(target / ("build_char_" + key + ".png"), compress_level=7)


def bake(api, source, key, target, turn_target):
    arms, legs, _, first_side = MODELS[key]
    model, reset, draw = load_model(api, source, key)
    try:
        bake_turn(reset, draw, key, turn_target)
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
    target_height = 440 if key in HD_REAR_ATLASES else 400
    ratio = min(1., target_height / standing)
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
    parser.add_argument("--output", type=Path, default=Path("assets/hang"))
    parser.add_argument("--turn-output", type=Path, default=Path("assets/back"))
    args=parser.parse_args()
    target=args.output
    target.mkdir(parents=True,exist_ok=True)
    args.turn_output.mkdir(parents=True,exist_ok=True)
    api=library(args.library)
    manifest_path = target / "frames.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest.update(bake(api,args.source,key,target,args.turn_output) for key in MODELS)
    manifest_path.write_text(json.dumps(manifest,separators=(",",":"))+"\n", encoding="utf-8")
