"""Bake a right-facing fireball with a rolling flame core and a trailing wake."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SOURCE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 192, 72


def fireball(frame, particles, vertices, faces):
    phase = frame*math.tau/16
    hot = Image.new("RGBA", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(hot)
    # Offset ribbons taper and separate as the wake cools behind the core.
    for strand, color in enumerate(((223, 57, 19, 150), (255, 107, 22, 193),
                                    (255, 181, 48, 225), (255, 223, 101, 245))):
        above, below = [], []
        for i in range(65):
            t = i/64
            start = 8+strand*20
            x = start+(150-start)*t
            wave = math.sin(t*11+phase+strand)*.7 + math.sin(t*22+phase*2)*.3
            y = 37 + (1-t)*(wave*10+4*math.sin(strand*2))
            radius = (1+strand*.2)*t + 7*t*t + 3*t*(1+math.sin(t*16+phase))
            above.append((x, y-radius))
            below.append((x, y+radius))
        draw.polygon(above+below[::-1], fill=color)
    for particle in range(7):
        age = (frame/16+particle/7)%1
        idx = int(age*16)
        flame = particles.crop((idx%4*64, idx//4*64, (idx%4+1)*64, (idx//4+1)*64))
        span = round(17+36*(1-age))
        flame = flame.resize((span, span), Image.Resampling.BICUBIC)
        flame.putalpha(flame.getchannel("A").point(lambda a: min(255, round(a*2.1*(1-age)))))
        x = round(149-age*129-span/2)
        y = round(36+age*15*math.sin(particle*2.4+age*6)-span/2)
        hot.alpha_composite(flame, (x,y))
    # The source mesh is open on one side. A rolling outer flame keeps the
    # leading edge luminous even when the mesh turns edge-on.
    envelope = []
    for j in range(72):
        theta = math.tau*j/72
        ripple = 1+.10*math.sin(3*theta+phase)+.06*math.sin(7*theta-2*phase)
        envelope.append((146+27*ripple*math.cos(theta), 36+17*ripple*math.sin(theta)))
    draw.polygon(envelope, fill=(255, 134, 32, 238))
    projected = [(151+w*33, 36-(u*math.cos(phase)+v*math.sin(phase))*28,
                  -u*math.sin(phase)+v*math.cos(phase)) for u,v,w in vertices]
    for face in sorted(faces, key=lambda f: sum(projected[j][2] for j in f)):
        light = max(0., min(1., .55+sum(projected[j][2] for j in face)*.5))
        draw.polygon([projected[j][:2] for j in face],
                     fill=(255, int(155+99*light), int(51+173*light), 255))
    for spark in range(11):
        age = (frame/16+spark*.382)%1
        x = 134-123*age
        y = 36+(8+18*age)*math.sin(spark*2.4+age*3)
        r = 1.9*(1-age)+.45
        draw.ellipse((x-r*1.5,y-r,x+r*1.5,y+r), fill=(255, 146, 39, round(205*(1-age))))
    glow = Image.new("RGBA", hot.size, (255, 85, 14))
    glow.putalpha(hot.getchannel("A").filter(ImageFilter.GaussianBlur(5)))
    glow.alpha_composite(hot)
    return glow


def bake():
    vertices, faces = [], []
    for line in (SOURCE/"mesh_sphere_054.obj").read_text().splitlines():
        fields = line.split()
        if fields and fields[0] == "v":
            vertices.append(tuple(map(float, fields[1:])))
        elif fields and fields[0] == "f":
            faces.append([int(s.split("/")[0])-1 for s in fields[1:]])
    particles = Image.open(SOURCE/"fire_34_6.png").convert("RGBA")
    sheet = Image.new("RGBA", (WIDTH*4, HEIGHT*4))
    for frame in range(16):
        sheet.paste(fireball(frame, particles, vertices, faces), (frame%4*WIDTH, frame//4*HEIGHT))
    sheet.save(SOURCE.parents[1]/"assets/effects/oxi_fire.png")


if __name__ == "__main__":
    bake()
