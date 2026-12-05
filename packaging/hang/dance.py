"""Bake two unarmed dance loops from the default battle Back skeletons.

Run at the repository root, using the same source triplets as bake.py and
a library built from dance.c instead of pose.c. For example on macOS:

    cc -O2 -std=c99 -shared -fPIC -Ivendor/spine-c/include packaging/hang/dance.c \
        vendor/spine-c/src/spine/*.c -lm -o build/dance.dylib
    PYTHONPATH=. python packaging/hang/dance.py BACK_TRIPLETS --library build/dance.dylib

Requires Pillow and PySide6. Only the resulting WebP sheets ship with the app.
"""
import argparse
import ctypes as ct
import math
from pathlib import Path

from PIL import Image

from bake import HD_REAR_ATLASES, MODELS, SCALE, library, load_model
from deskpet.animation.roster import ROSTER

TORSO = {
    "4031_liesel": "B_Body_E", "249_mlyss": "B_Breast", "4247_oxi": "B_Breast",
    "4037_demetr": "B_Chest3", "4133_logos": "B_Chest3", "4179_monstr": "B_Chest5",
    "472_pasngr": "B_Chest_b", "1035_wisdel": "B_Chest_3",
    "4195_radian": "B_Chest_I4",
}
HEAD = {
    "4031_liesel": "B_Head_B", "4037_demetr": "B_Head4", "1028_texas2": "B_Hand",
    "4179_monstr": "B_Head13", "1035_wisdel": "B_Head_3",
    "4121_zuole": "F_Face2", "4195_radian": "B_Head_I2", "1016_agoat2": "B_Face",
}


def render_figure(api, model, reset, draw, key, sway, move):
    arm_bones = [pair[:2] for pair in MODELS[key][0]]
    # Saria's forearm motion follows her shoulder attachment. Talulah's only
    # arm occupies the second side in the battle skeleton.
    if key == "202_demkni":
        arm_bones = [(upper, None) for upper, fore in arm_bones]
    if key == "4247_oxi":
        arm_bones.insert(0, (None, None))
    torso = TORSO.get(key, "B_Chest")
    head = HEAD.get(key, "B_Head")

    def rotate(bone, degrees):
        if bone and not api.dance_turn_bone(model, bone.encode(), degrees):
            raise ValueError(f"Missing dance bone {key} {bone}")

    def idle(wave):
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--library", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("assets/back-dance"))
    args = parser.parse_args()
    api = library(args.library)
    api.dance_bind_legs.argtypes = [ct.c_void_p, ct.POINTER(ct.c_char_p)]
    api.dance_turn_bone.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_float]
    api.dance_hips.argtypes = [ct.c_void_p] + [ct.c_float]*6
    api.dance_hips.restype = None
    args.output.mkdir(parents=True, exist_ok=True)
    for profile in ROSTER.values():
        key = profile.asset.removeprefix("build_char_")
        if key not in MODELS:
            continue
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
