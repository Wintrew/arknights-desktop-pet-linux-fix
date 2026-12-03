"""Bake desktop-size rear views of the whale maid from her layered costume."""
import json
import math
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1] / "assets"
PARTS = {p.stem: Image.open(p).convert("RGBA") for p in (ROOT/"dafeiyu").glob("*.png")}
S = 2


def figure(move, t):
    canvas = Image.new("RGBA", (240*S, 290*S))
    def place(name, x, y, w, h, angle=0, mirror=False):
        piece = PARTS[name]
        if mirror:
            piece = ImageOps.mirror(piece)
        piece = piece.resize((round(w*S), round(h*S)), Image.Resampling.LANCZOS)
        if angle:
            piece = piece.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        canvas.alpha_composite(piece, (round(x*S-piece.width/2), round(y*S-piece.height/2)))

    wave = math.sin(t*math.tau)
    hanging = move == "hang"
    hip = 168 + (48*t if hanging else 2*wave)
    lean = 7*wave if move == "glance" else 0
    place("tail", 72+5*wave, hip+16, 95, 43, 14+9*wave, True)
    for side in (-1, 1):
        lift = max(0, side*wave)*16 if move == "step" else 0
        leg_h = (45+19*t if hanging else 63)-lift
        x = 122+side*(14+2*wave)
        sole = hip+leg_h-(3 if side<0 else 0)
        shoe_w = 21 if side<0 else 23
        shoe_h = shoe_w*PARTS["heel"].height/PARTS["heel"].width
        place("thigh", x, hip+9, 22, 25)
        ankle = sole-shoe_h+5
        place("sock", x-side*2, (hip+12+ankle)/2, 15, ankle-hip-8)
        place("heel", x, sole-shoe_h/2, shoe_w, shoe_h, mirror=side<0)
    place("dress_back", 122+lean/3, hip-17, 103, 107, lean/2)

    def limb(name, start, end, width, mirror):
        dx, dy = end[0]-start[0], end[1]-start[1]
        place(name, (start[0]+end[0])/2, (start[1]+end[1])/2, width,
              math.hypot(dx, dy)+3, math.degrees(math.atan2(dx, dy)), mirror)

    def forearm(side, elbow, wrist, hand):
        limb("sleeve", elbow, wrist, 19, side<0)
        limb("hand", wrist, hand, 12, side<0)

    raised_arms = []
    for side in (-1, 1):
        shoulder = (122+lean/3+side*28, hip-55)
        if hanging:
            hand = (122+side*44, 128)
            # Elbows start folded outwards. Both palms stay on the sill
            # as the shoulders descend between them.
            elbow = (122+side*(55-12*t), (shoulder[1]+128)/2+19*(1-t))
        else:
            hand = (122+side*(39+2*wave), hip-10+side*3*wave)
            elbow = (122+side*38+lean/2, hip-33)
        wrist = tuple(.24*a+.76*b for a,b in zip(elbow, hand))
        limb("upper_arm", shoulder, elbow, 25, side<0)
        if hanging:
            raised_arms.append((side, elbow, wrist, hand))
        else:
            forearm(side, elbow, wrist, hand)

    width = 100
    height = width*PARTS["rear_hair"].height/PARTS["rear_hair"].width
    place("rear_hair", 119+lean*.7, hip-82, width, height, lean*.46+1.3*wave)
    for raised_arm in raised_arms:
        forearm(*raised_arm)
    return canvas


def visible_bounds(frame):
    # Near-transparent resampling fringes on the skirt and tail are not feet.
    return frame.getchannel("A").point(lambda a: 255 if a > 30 else 0).getbbox()


def bake(move, count, columns, path):
    frames = [figure(move, i/(count-1 if move=="hang" else count)) for i in range(count)]
    if move != "hang":
        # Foot-centred cells reaching the last row of pixels, as for the Spine sheets.
        cropped = []
        for frame in frames:
            sole = visible_bounds(frame)[3]
            cropped.append(frame.crop((0, sole-212*S, frame.width, sole)))
        frames = cropped
    width, height = frames[0].size
    sheet = Image.new("RGBA", (width*columns, height*math.ceil(count/columns)))
    for i, f in enumerate(frames):
        sheet.paste(f, (i%columns*width, i//columns*height))
    sheet.save(path, **({"lossless":True,"method":4} if path.suffix==".webp" else {}))
    return frames


if __name__ == "__main__":
    bake("idle", 8, 4, ROOT/"back/dafeiyu.png")
    for move in ("step", "glance"):
        bake(move, 24, 6, ROOT/f"back-dance/dafeiyu-{move}.webp")
    frames = bake("hang", 25, 5, ROOT/"hang/dafeiyu.png")
    meta = ROOT/"hang/frames.json"
    layouts = json.loads(meta.read_text())
    standing = visible_bounds(figure("idle", 0))
    layouts["dafeiyu"] = dict(standing=standing[3]-standing[1], cell=list(frames[0].size), columns=5,
        anchors=[[122*S, 128*S, 122*S, visible_bounds(f)[3]] for f in frames])
    meta.write_text(json.dumps(layouts, ensure_ascii=False, separators=(",", ":"))+"\n")
    portrait = Image.new("RGBA", (144, 144))
    face = PARTS["head"].copy()
    face.thumbnail(portrait.size, Image.Resampling.LANCZOS)
    portrait.paste(face, ((144-face.width)//2, 144-face.height))
    portrait.save(ROOT/"portraits/dafeiyu.png")
