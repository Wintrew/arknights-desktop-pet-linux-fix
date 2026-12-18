"""Bake unarmed turn and hand-anchored window animations from rear Spine models.

Pass a directory containing the unpacked battle Back char_*.{skel,atlas,png}
triplets or the spine/ root containing char_*/char_*/Back/ directories.
Use --outfits for all extra outfits, or --model "002_amiya_winter#1" to
update a single model. The default is base outfits only. Run from the repo root.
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
from outfits import OUTFITS, OUTFIT_DRAPES


def sides(template):
    """将骨骼名称模板分别展开为左侧和右侧的名称元组。"""
    return [tuple(template.format(s=s).split()) for s in ("L", "R")]


ARMS = sides("B_{s}_Arm B_{s}_Forearm B_{s}_Hand")
LEGS = sides("B_{s}_Leg B_{s}_Calf B_{s}_Foot")
SUFFIX_LEGS = sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}")
MODELS = {
    "1045_svash2": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_2"), ("B_R_Arm", "B_R_Forearm", "B_R_Palm_2")],
                    [("B_L_Leg_A", "B_L_Calf_A", "B_L_Foot2"), ("B_R_Leg_A", "F_R_Calf2", "F_R_Foot_2")],
                    ("C_Weapon", "C_BirdPerch"), 1),
    "1046_sbell2": ([("B_L_Arm_I", "B_L_Forearm_I", "B_L_Hand_I"),
                     ("B_R_Arm_I", "B_R_Forearm_I", "F_L_Hand_I4")],
                    sides("B_{s}_Leg_I B_{s}_Calf_I B_{s}_Foot_I"), (), -1),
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
    "4232_hbound": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_1"),
                     ("B_R_Arm", "B_R_Forearm", "B_R_Hand")],
                    LEGS, ("F_Weapon", "F_Spine", "F_Ball"), -1),
    "4182_oblvns": (ARMS, sides("B_{s}_Leg B_{s}_Calf B_{s}_Shoe"),
                    ("B_W_HCQ", "F_W_DG"), -1),
    "2013_cerber": ([("B_L_Arm", "B_L_Forerm", "B_L_Hand"), ARMS[1]], LEGS,
                    ("B_Staff", "B_Axe", "B_Sword", "B_Scabbard", "B_Knife",
                     "B_WeaponBox", "B_BoxBelt_Yellow", "B_Lance"), -1),
    "188_helage": ([ARMS[0], ("B_R_Arm", "B_R_Forearm", "B_R_Palm")],
                   sides("B_{s}_Thigh B_{s}_Calf B_{s}_Foot"), ("B_Katana", "B_Scabbard"), -1),
    "1015_aglna2": ([("B_Body_Db", "B_L_Arm_B", "B_L_O_Hand_F4"),
                     ("B_R_Arm_E", "B_R_Arm_F", "F_L_C_Hand_B2")],
                    [("B_L_Leg_Bc", "B_L_Leg_D", "B_L_Leg_C"),
                     ("B_R_Leg_Ac", "B_R_Leg_C", "B_R_Leg_B")],
                    ("F_Wepaon", "F_W_Light"), 1),
    "4152_morphs": ([("B_Arm_L", "B_Forearm_L", "B_R_Hand2"),
                     ("B_Arm_R", "B_Forearm_R", "B_R_Hand")],
                    sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}"), ("C_Weapon",), -1),
    "4177_brigid": ([("B_L_Arm_2", "B_L_Arm_4", "B_L_HandHold"),
                     ("B_R_Arm_3", "B_R_Arm_4", "B_R_HandHold")],
                    sides("B_{s}_Leg_2 B_{s}_Leg_4 B_{s}_Foot2"), ("B_Knife", "B_Weapon"), -1),
    "2026_yu": ([("B_Arm_L", "B_Forearm_L", "B_Hand_L_Close_1"),
                 ("B_Am_R", "B_Forearm_R", "B_Hand_R_Open_1")],
                SUFFIX_LEGS, ("F_Weapon", "B_Dun_", "F_Dun_"), -1),
    "2012_typhon": ([("B_L_Arm_01", "B_L_Forearm_01", "B_D_Hand_01"),
                     ("B_R_Arm_01", "B_R_Forearm_01", "B_R_C_Hand_01")],
                    sides("B_{s}_Leg_01 B_{s}_Calf_01 B_{s}_Foot_01"), ("B_Weapon",), -1),
    "213_mostma": (ARMS, LEGS, ("B_Wand", "B_Weapon"), -1),
    # The rear hand slots have the opposite side names from their bones.
    "274_astesi": ([("B_L_Arm", "B_L_Forearm", "B_R_Hand"),
                    ("B_R_Arm", "B_R_Forearm", "B_L_Hand")],
                   LEGS, ("B_Sword", "B_Ball", "C_Ball", "B_Stand"), 1),
    "1032_excu2": ([("F_L_Arm2", "F_L_Forearm2", "B_L_Hand"),
                    ("F_R_Arm3", "F_R_Forearm2", "B_R_Gun_Hand")],
                   LEGS, ("C_Gun", "B_T_"), -1),
    "4193_lemuen": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_1"), ARMS[1]],
                    [("B_X_1", "B_X_2", "B_X_3"), ("B_Y_1", "B_Y_2", "B_Y_3")],
                    ("F_Weapon", "C_Weapon"), -1),
    "4064_mlynar": ([("B_L_Arm", "B_L_Forearm_C", "B_L_Hand"),
                     ("B_R_Arm", "B_R_Sleeve", "B_R_FingersB_A")],
                    [LEGS[0], ("B_R_leg", "B_R_Calf", "B_R_Foot")],
                    ("B_Weapon", "B_Scabbard", "B_Paper", "B_Bag", "B_L_Forearm_C", "B_L_Forearm_A"), -1),
    "293_thorns": (ARMS, LEGS, ("B_Weapon", "B_Knapsack", "B_Bottle", "Hose"), 1),
    "1040_blaze2": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_A"), ARMS[1]],
                    sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot"),
                    ("C_Weapon",), -1),
    "4146_nymph": ([("B_L_Arm_1", "B_L_Arm_3", "B_L_HandHold_B"),
                    ("B_R_Arm_1", "B_R_Arm_3", "B_R_HandHold")],
                   sides("B_{s}_Leg_1 B_{s}_Leg_3 B_{s}_Foot"), ("B_Weapon", "B_Box"), -1),
    "134_ifrit": ([("B_L_arm_A", "B_L_arm_B", "B_L_fingers"),
                   ("B_R_arm_A", "B_R_arm_B", "B_R_hand_close")],
                  sides("B_{s}_thigh B_{s}_shin B_{s}_shoes"), ("B_weapon", "B_pipe", "B_OilTank"), -1),
    "1038_whitw2": (ARMS, LEGS, ("B_SWeapon", "B_Weapon", "C_Weapon", "C_SWeapon"), 1),
    "003_kalts": ([("B_Arm_L", "B_Forearmn_L", "B_Hand_L"),
                   ("B_Arm_R", "B_Forearm_R", "B_Hand_R_III")],
                  sides("B_Thigh_{s} B_Calf_{s} B_Foot_{s}"), ("B_Weapon",), -1),
    "1042_phatm2": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_B"), ARMS[1]],
                    sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot"), ("C_Weapon",), -1),
    "4116_blkkgt": ([("B_L_Arm", "B_L_Forearm", "B_L_Hand_A"),
                     ("B_R_Arm", "B_R_Forearm", "B_R_Handclose")],
                    sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot"), ("C_Weapon",), -1),
    "204_platnm": ([("B_L_dabi", "B_xiabi", "B_shouzhi7"),
                    ("B_R_shangbi", "B_R_xiabi", "B_R_shouzhi8")],
                   sides("B_{s}_datui B_{s}_xiaotui B_{s}_xie"),
                   ("B_gong", "B_xian", "B_jiantong", "B_R_daizi"), -1),
    "2027_wang": ([("B_L_Arm_AII", "B_L_Arm_BII", "B_L_HandHold"),
                   ("B_R_Arm_AII", "B_R_Arm_BII", "B_R_Hand")],
                  sides("B_{s}_Leg_AII B_{s}_Leg_BII B_{s}_FootII"), ("B_Weapon", "C_Chess"), -1),
    "4228_closur": (sides("B_{s}_Arm_II2 B_{s}_Forearm_I2 B_{s}_Hand_I"),
                    sides("B_{s}_Leg_I2 B_{s}_Calf_I2 B_{s}_Foot_I3"), ("B_Token",), -1),
}
DIM, SCALE, COUNT, COLS = 1000, 1.3, 25, 5
SEATED = {"4193_lemuen"}
# These base atlases contain all regions referenced by the battle Back skeleton
# at twice the battle atlas's texel density, including the trimmed offsets.
HD_REAR_ATLASES = {"1041_angel2", "4247_oxi", "1028_texas2"}
# The palms come forward over the ledge. Preserve Logos's sleeve seams
# and Sakiko's hair over the forearms by drawing only their hands last.
GRASP_ROOTS = {"4133_logos": ("B_L_Hand", "B_R_Hand"),
               "4182_oblvns": ("B_L_Hand", "B_R_Hand")}
# Bring each whole sleeve forward where the hair or coat would cut it at the elbow.
for _key in ("1032_excu2", "4064_mlynar", "1040_blaze2", "003_kalts", "1042_phatm2", "4228_closur",
             "1045_svash2", "1046_sbell2"):
    GRASP_ROOTS[_key] = tuple(arm for arm, _, _ in MODELS[_key][0])

ELBOW_HINGES = {"4064_mlynar": ("B_L_Forearm_C", "B_L_Forearm_A")}

# Keep the idle folds of shared panels. Loose wrist straps follow the
# position of their fastener but stay aligned with the torso.
DRAPES = {
    "1040_blaze2": ("B_Hip", {"B_L_Footring": "B_L_Foot", "B_R_Footring": "B_R_Foot"}),
    "4146_nymph": ("B_Chest", {
        "B_Cloak_2": "", "B_L_Cloak_2": "", "B_R_Cloak_2": "", "B_R_Cloak": "",
        "B_L_Tape": "", "B_R_Tape": "", "B_L_Arm_Tape": "B_L_Arm_Tape_C", "B_R_Hand_Tape": "B_R_Hand_Tape",
    }),
    "134_ifrit": ("B_chest", {"B_coat": ""}),
    "1042_phatm2": ("B_Floor_to_Belt", {"B_L_BWL": "", "B_R_WL_A": "", "B_R_Big_WL1": "", "B_Cloth": ""}),
    "4228_closur": ("B_Chest_I7", {
        "B_Hat_I": "", "B_L_Belt_III": "B_L_Belt_III4", "B_L_Belt_II": "B_L_Belt_II4",
        "B_R_Belt_I": "B_R_Belt_I4", "B_R_Belt_II": "B_R_Belt_II4",
    }),
}
# Spread the grip to keep it visible beside wide hair and overlapping shoulders.
GRASP_SPREAD = {"1045_svash2": .82, "1046_sbell2": .77,
                "188_helage": .82, "2012_typhon": .78, "213_mostma": .78, "274_astesi": .78,
                "1032_excu2": .78, "4146_nymph": .8, "1038_whitw2": .81, "1042_phatm2": .8,
                "204_platnm": .88, "4228_closur": .78, "4116_blkkgt": .86, "4193_lemuen": .79,
                "1040_blaze2": .79, "4064_mlynar": .77, "134_ifrit": .79, "2027_wang": .84}
# These foot attachments are not named Foot or Shoes. Sakiko's shoe bows
# have the Shoes prefix but sit well above the soles.
FOOT_SLOTS = {"1015_aglna2": ("B_L_Leg_C", "B_R_Leg_B"),
              "4182_oblvns": ("B_L_Shoe", "B_R_Shoe"),
              "134_ifrit": ("B_L_shoes", "B_R_shoes"),
              "204_platnm": ("B_L_xie", "B_R_xie"),
              "2027_wang": ("B_L_Foot", "B_R_Foot"),
              # Lemuen remains seated. Use the wheels for ground contact.
              "4193_lemuen": ("B_Run_12", "B_Run_19")}

for key, outfit in OUTFITS.items():
    MODELS[key] = outfit.arms, outfit.legs, outfit.hide, outfit.side
    GRASP_SPREAD[key] = outfit.spread
    if outfit.feet:
        FOOT_SLOTS[key] = outfit.feet
    if outfit.foreground:
        GRASP_ROOTS[key] = tuple(arm for arm, _, _ in outfit.arms)
    if key in OUTFIT_DRAPES:
        DRAPES[key] = outfit.torso, OUTFIT_DRAPES[key]
    if key.rsplit("_", 1)[0] in SEATED:
        SEATED.add(key)


def model_arguments(parser):
    """Select individual rigs or bake all costumes without changing base assets."""
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--model", action="append", choices=MODELS, help="bake only this model, repeatable")
    group.add_argument("--outfits", action="store_true", help="bake all non-default outfits")


def selected_models(args):
    return args.model or [key for key in MODELS if (key in OUTFITS) == args.outfits]


def library(path):
    """加载用于离线烘焙的原生库，并绑定骨骼编辑与渲染接口。"""
    api = ct.CDLL(str(path.resolve()))
    p, f, i, s = ct.c_void_p, ct.c_float, ct.c_int, ct.c_char_p
    for name, result, args in (
        ("hang_open", p, [s, i, s, i]), ("hang_reset", None, [p, f]),
        ("hang_hide", None, [p, s]), ("hang_leg", i, [p, s, s, s, f, f]),
        ("hang_arm", i, [p, s, s, s, f, f, f, ct.POINTER(f), i]),
        ("hang_draw", None, [p, p, i, p, i, i, f, i, s, s, s, s, s, s]),
        ("hang_panel", i, [p, s, s, s]), ("hang_hinge", i, [p, s, s]),
        ("model_close", None, [p]), ("model_prepare_atlas", None, [p, i]),
    ):
        fun = getattr(api, name)
        fun.restype, fun.argtypes = result, args
    return api


def prepare_bake_atlas(texture, lines):
    """在网格变形前分别还原图集中打包的原始贴图。"""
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
    """加载角色背身骨骼及贴图，返回句柄和对应的重置、绘制回调。"""
    arms, _, hide, _ = MODELS[key]
    base = source / ("char_" + key)
    if not base.with_suffix(".skel").is_file():
        operator = key.rsplit("_", 1)[0] if key in OUTFITS else key
        # Game data uses camel case and underscores even on case-sensitive hosts.
        name = base.name.replace("#", "_").replace("_ambiencesynesthesia_", "_ambienceSynesthesia_")
        base = source / ("char_" + operator) / name / "Back" / name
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
    if key in ELBOW_HINGES and not api.hang_hinge(model, *(name.encode() for name in ELBOW_HINGES[key])):
        api.model_close(model)
        raise ValueError(f"Missing elbow pivot for {key}")
    if key in DRAPES:
        torso, panels = DRAPES[key]
        for panel, anchor in panels.items():
            if not api.hang_panel(model, torso.encode(), panel.encode(), anchor.encode()):
                api.model_close(model)
                raise ValueError(f"Missing drape binding {key} {torso} {panel}")

    roots = GRASP_ROOTS.get(key, tuple(elbow for _, elbow, _ in arms))
    feet_slots = tuple(name.encode() for name in FOOT_SLOTS[key]) if key in FOOT_SLOTS else (None, None)

    def draw(feet=False, grasp=False):
        """将当前背面骨骼绘制为 Pillow 图像，可按需突出抓握手势。"""
        img = QImage(dim, dim, QImage.Format_RGBA8888_Premultiplied)
        api.hang_draw(model, ct.addressof(ct.c_ubyte.from_buffer(img.bits())), dim, buf,
                      tw, th, scale, int(feet), arms[0][-1].encode() if grasp else None,
                      arms[1][-1].encode() if grasp and len(arms)>1 else None,
                      roots[0].encode() if grasp else None,
                      roots[1].encode() if grasp and len(roots)>1 else None, *feet_slots)
        straight = img.convertToFormat(QImage.Format_RGBA8888)
        return Image.frombytes("RGBA", (dim, dim), bytes(straight.constBits()))

    def reset(phase=.08):
        """将骨骼恢复到对应相位，并重新隐藏离线素材不使用的槽位。"""
        api.hang_reset(model, phase)
        for slot in hide:
            api.hang_hide(model, slot.encode())

    return model, reset, draw


def bake_turn(reset, draw, key, target):
    """采样并排列角色的背面转身帧，将图集写入目标目录。"""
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
    """烘焙角色的扒窗和转身素材，返回图集位置、尺寸及锚点数据。"""
    arms, legs, _, first_side = MODELS[key]
    if key in SEATED:
        legs = ()  # Keep seated legs on the footrest as the chair lowers.
    spread = GRASP_SPREAD.get(key, .63)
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
            # Start seated hands lower on the rims to clear the ledge.
            reach = 1.32*extension-.32 if key in SEATED else extension
            hands = []
            for j, names in enumerate(arms):
                coords = (ct.c_float*2)()
                side = first_side * (1-2*j)
                args = [model, *(n.encode() for n in names), side, spread, reach, coords]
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
                side = (-1 if len(arms)==1 else first_side)*(1-2*j)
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
    model_arguments(parser)
    parser.add_argument("--output", type=Path, default=Path("assets/hang"))
    parser.add_argument("--turn-output", type=Path, default=Path("assets/back"))
    args=parser.parse_args()
    target=args.output
    target.mkdir(parents=True,exist_ok=True)
    args.turn_output.mkdir(parents=True,exist_ok=True)
    api=library(args.library)
    manifest_path = target / "frames.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest.update(bake(api,args.source,key,target,args.turn_output) for key in selected_models(args))
    manifest_path.write_text(json.dumps(manifest,separators=(",",":"))+"\n", encoding="utf-8")
