import ctypes as ct
import re
import unittest

from deskpet.animation.rig import ROOT, Rig
from deskpet.animation.roster import ROSTER


class NativeRasterTest(unittest.TestCase):
    def test_translucent_hair_over_opaque_head(self):
        rig = Rig()
        self.addCleanup(rig.close)
        rig.api.model_step(rig.handle, .1, 0, 0, 0, 0, 0, 0, 0, None, 0, 0, 0, 0)
        atlas = (ROOT / "assets" / (ROSTER[rig.name].asset + ".atlas")).read_text()
        head = ("F_Head", bytes((197, 173, 17, 255)))
        hair = ("F_Front_Hair_A", bytes((91, 32, 87, 103)))

        def render(*layers):
            texture = bytearray(4 * rig.width * rig.height)
            for name, rgba in layers:
                region = re.search(r"^" + name + r"\n  rotate: (\w+)\s+xy: (\d+), (\d+)\s+size: (\d+), (\d+)",
                                   atlas, re.MULTILINE)
                self.assertIsNotNone(region)
                x, y, w, h = map(int, region.groups()[1:])
                if region[1] == "true":
                    w, h = h, w
                for row in range(y, y+h):
                    start = 4 * (row*rig.width+x)
                    texture[start:start+4*w] = rgba*w
            frame = (ct.c_ubyte * (4 * rig.size**2))()
            rig.api.model_draw(rig.handle, frame, rig.size, bytes(texture), rig.width, rig.height,
                               rig.scale, rig.base.x(), rig.base.y())
            return bytes(frame)

        base, front, combined = render(head), render(hair), render(head, hair)
        overlap = [i for i in range(0, len(combined), 4)
                   if base[i:i+4] == head[1] and front[i:i+4] == hair[1]]
        self.assertGreater(len(overlap), 1000)
        expected = bytes(f + round(b*(255-hair[1][3])/255) for b, f in zip(head[1], hair[1]))
        self.assertEqual({combined[i:i+4] for i in overlap}, {expected})
