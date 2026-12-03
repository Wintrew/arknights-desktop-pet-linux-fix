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
    for side in (-1, 1):
        lift = max(0, side*wave)*16 if move == "step" else 0
        leg_h = (45+19*t if hanging else 63)-lift
        x = 122+side*(16+2*wave)
        place("thigh", x, hip+.17*leg_h, 28, .39*leg_h)
        place("shoe", x, hip+.80*leg_h, 29, .43*leg_h, mirror=side<0)
        heel = x + (5 if side<0 else -5)
        place("sock", heel, hip+.49*leg_h, 23, .39*leg_h)
    place("dress_back", 122+lean/3, hip-17, 103, 107, lean/2)
    for side in (-1, 1):
        shoulder = hip-49
        hand = 128 if hanging else hip+2
        height = hand-shoulder
        x = 122+side*(39 if hanging else 44)
        angle = 180 if hanging else -side*8*wave
        place("upper_arm", x, shoulder+height*.22, 28, max(15,abs(height)*.48), angle)
        place("sleeve", x, shoulder+height*.65, 22, max(11,abs(height)*.43), angle)
        place("hand", x, hand, 14, 13, angle)
    place("tail", 70+5*wave, hip+19, 99, 47, 14+9*wave, True)
    place("hair", 120+lean*.6, hip-44, 142, 157, lean*.4+2*wave)
    place("back", 122+lean, hip-88, 123, 111, lean/2)
    return canvas


def bake(move, count, columns, path):
    frames = [figure(move, i/(count-1 if move=="hang" else count)) for i in range(count)]
    if move != "hang":
        # Foot-centred cells reaching the last row of pixels, as for the Spine sheets.
        frames = [f.crop((0, f.getbbox()[3]-240*S, f.width, f.getbbox()[3])) for f in frames]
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
    layouts["dafeiyu"] = dict(standing=200*S, cell=list(frames[0].size), columns=5,
        anchors=[[122*S, 128*S, 122*S, f.getbbox()[3]] for f in frames])
    meta.write_text(json.dumps(layouts, ensure_ascii=False, separators=(",", ":"))+"\n")
    portrait = Image.new("RGBA", (144, 144))
    face = PARTS["head"].copy()
    face.thumbnail(portrait.size, Image.Resampling.LANCZOS)
    portrait.paste(face, ((144-face.width)//2, 144-face.height))
    portrait.save(ROOT/"portraits/dafeiyu.png")
