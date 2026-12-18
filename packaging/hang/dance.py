"""Bake two unarmed dance loops from the battle Back skeletons.

Run at the repository root, using the same source triplets as bake.py and
a library built from dance.c instead of pose.c. For example on macOS:

    cc -O2 -std=c99 -shared -fPIC -Ivendor/spine-c/include packaging/hang/dance.c \
        vendor/spine-c/src/spine/*.c -lm -o build/dance.dylib
    PYTHONPATH=. python packaging/hang/dance.py BACK_TRIPLETS --library build/dance.dylib

Use --outfits for all extra outfits, or --model "002_amiya_winter#1" for one.
Requires Pillow and PySide6. Only the resulting WebP sheets ship with the app.
"""
import argparse
import ctypes as ct
import math
from pathlib import Path

from PIL import Image

from bake import (HD_REAR_ATLASES, MODELS, OUTFITS, SCALE, SEATED, library,
                  load_model, model_arguments, selected_models)
from deskpet.animation.roster import ROSTER

TORSO = {
    "1046_sbell2": "B_Chest_I",
    "4031_liesel": "B_Body_E", "249_mlyss": "B_Breast", "4247_oxi": "B_Breast",
    "4037_demetr": "B_Chest3", "4133_logos": "B_Chest3", "4179_monstr": "B_Chest5",
    "472_pasngr": "B_Chest_b", "1035_wisdel": "B_Chest_3",
    "4195_radian": "B_Chest_I4", "1015_aglna2": "B_Body_D", "4152_morphs": "B_Breast",
    "4177_brigid": "B_Chest2", "2026_yu": "B_Breast", "2012_typhon": "B_Chest_04",
    "134_ifrit": "B_chest", "204_platnm": "B_R_doupenghou",
    "2027_wang": "B_ChestII", "4228_closur": "B_Chest_I6",
}
HEAD = {
    "1046_sbell2": "B_Head_II",
    "4031_liesel": "B_Head_B", "4037_demetr": "B_Head4", "1028_texas2": "B_Hand",
    "4179_monstr": "B_Head13", "1035_wisdel": "B_Head_3",
    "4121_zuole": "F_Face2", "4195_radian": "B_Head_I2", "1016_agoat2": "B_Face",
    "4182_oblvns": "B_Neck", "1015_aglna2": "B_Head_A", "4177_brigid": "B_Face2",
    "2012_typhon": "B_Head_04",
    "1032_excu2": "B_Face", "4064_mlynar": "B_Face", "1040_blaze2": "B_Face",
    "134_ifrit": "B_head", "1038_whitw2": "B_Face", "1042_phatm2": "B_Face",
    "4116_blkkgt": "B_Face", "204_platnm": "B_tout", "2027_wang": "B_FaceII",
    "4228_closur": "B_Head_I3",
}


def render_figure(api, model, reset, draw, key, sway, move):
    """为一个角色逐帧构造并渲染指定的背身舞步图集。"""
    arms, legs, _, first_side = MODELS[key]
    arm_bones = [(arm, forearm if forearm != arm else None) for arm, forearm, _ in arms]
    rigid = legs[0][0] == legs[0][1]
    # Saria's forearm motion follows her shoulder attachment. Talulah's only
    # arm occupies the second side in the battle skeleton.
    if key == "202_demkni":
        arm_bones = [(upper, None) for upper, fore in arm_bones]
    if len(arms) == 1 and first_side == 1:
        arm_bones.insert(0, (None, None))
    elif key in OUTFITS and first_side == 1:
        arm_bones.reverse()
    torso = OUTFITS[key].torso if key in OUTFITS else TORSO.get(key, "B_Chest")
    head = OUTFITS[key].head if key in OUTFITS else HEAD.get(key, "B_Head")

    def rotate(bone, degrees):
        """旋转存在的骨骼，在角色配置引用无效骨骼时报告错误。"""
        if bone and not api.dance_turn_bone(model, bone.encode(), degrees):
            raise ValueError(f"Missing dance bone {key} {bone}")

    def idle(wave):
        """根据摆动进度选择空闲动画的采样相位。"""
        # Keep Ho'olheyak on the rear-facing part of her authored idle.
        reset(.08 + .045*wave if key == "4027_heyak" else .065 + .04*wave)

    idle(0.)
    bounds = draw().getchannel("A").point(lambda a: 255*(a >= 20)).getbbox()
    body_height = bounds[3]-bounds[1]
    unit = body_height/(380.*SCALE)
    sole = draw(feet=True).getbbox()
    cx, base = round((sole[0]+sole[2])/2), sole[3]
    frames = []
    for i in range(24):
        theta = i*math.tau/24
        wave, cosine = math.sin(theta), math.cos(theta)
        idle(wave)
        if move == "step":
            left, right = max(0., wave), max(0., -wave)
            if rigid:
                rotate(legs[0][0], first_side*35*left)
                rotate(legs[1][0], -first_side*35*right)
            elif key not in SEATED:
                api.dance_hips(model, 8*unit*wave, -(4+5*wave**2)*unit,
                               6*unit*left, 20*unit*left**2, -6*unit*right, 20*unit*right**2)
            rotate(torso, 8.5*wave*sway)
            rotate(head, -5*wave*sway)
            for side, (arm, forearm) in zip((-1, 1), arm_bones):
                rotate(arm, side*9 + 27*wave*sway)
                rotate(forearm, -12*side + 13*cosine)
        else:
            reveal = min(1., .5*(1-cosine)/.73)
            reveal *= reveal*(3.-2.*reveal)
            if not rigid and key not in SEATED:
                api.dance_hips(model, -7*unit*reveal, -(4+4*reveal)*unit, 0., 0., 0., 0.)
            rotate(torso, -12*reveal)
            rotate(head, 29*reveal*sway)
            for side, (arm, forearm) in zip((-1, 1), arm_bones):
                rotate(arm, side*(7+(37 if side>0 else 15)*reveal))
                rotate(forearm, side*(-13+(36 if side>0 else -14)*reveal))
        frames.append(draw())

    bounds = [im.getchannel("A").point(lambda a: 255*(a>=12)).getbbox() for im in frames]
    radius = max(max(cx-b[0], b[2]-cx) for b in bounds)+2
    height = max(body_height+3, base-min(b[1] for b in bounds)+2)
    h = 440 if key in HD_REAR_ATLASES else 340
    w = round(2*radius*h/height)
    sheet = Image.new("RGBA", (6*w, 4*h))
    for i, frame in enumerate(frames):
        cell = frame.crop((cx-radius, base-height, cx+radius, base)).resize((w, h), Image.Resampling.LANCZOS)
        sheet.paste(cell, (i%6*w, i//6*h))
    return sheet


def main():
    """解析素材路径，为支持背面骨骼的角色批量烘焙背身舞步。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--library", required=True, type=Path)
    model_arguments(parser)
    parser.add_argument("--output", type=Path, default=Path("assets/back-dance"))
    args = parser.parse_args()
    api = library(args.library)
    api.dance_bind_legs.argtypes = [ct.c_void_p, ct.POINTER(ct.c_char_p)]
    api.dance_turn_bone.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_float]
    api.dance_hips.argtypes = [ct.c_void_p] + [ct.c_float]*6
    api.dance_hips.restype = None
    args.output.mkdir(parents=True, exist_ok=True)
    profiles = {profile.asset.removeprefix("build_char_"): profile for profile in ROSTER.values()}
    for key in selected_models(args):
        profile = profiles[key.rsplit("_", 1)[0] if key in OUTFITS else key]
        model, reset, draw = load_model(api, args.source, key)
        try:
            names = (ct.c_char_p*6)(*(part.encode() for chain in MODELS[key][1] for part in chain))
            if not api.dance_bind_legs(model, names):
                raise ValueError(f"Missing dance leg binding {key}")
            for move in ("step", "glance"):
                sheet = render_figure(api, model, reset, draw, key, profile.dance.sway, move)
                path = args.output / f"char_{key}-{move}.webp"
                # Preserve color edges on hair ornaments and translucent fabric.
                sheet.save(path, "WEBP", lossless=True, quality=65, method=4)
                print(path, flush=True)
        finally:
            api.model_close(model)


if __name__ == "__main__":
    main()
