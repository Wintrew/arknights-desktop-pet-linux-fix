"""Sample an authored Spine timeline without operator-specific walk bindings."""
import ctypes as ct
from weakref import finalize

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage
from shiboken6 import VoidPtr

from deskpet.animation.rig import load_library


class Summon:
    def __init__(self, stem):
        texture = QImage(str(stem.with_suffix(".png"))).convertToFormat(QImage.Format_RGBA8888)
        if texture.isNull():
            raise OSError(f"无法读取召唤物贴图 {stem}")
        w, h = self.width, self.height = texture.width(), texture.height()
        # These single-page atlases omit the optional page dimensions. The
        # native rasterizer receives pixels separately, so supply them here
        # before Spine calculates UVs. Keep the original files untouched.
        atlas = stem.with_suffix(".atlas").read_bytes().strip().splitlines()
        if len(atlas) < 2:
            raise ValueError(f"召唤物图集为空 {stem}")
        if not atlas[1].startswith(b"size:"):
            atlas.insert(1, f"size: {w},{h}".encode())
        atlas = b"\n".join(atlas)+b"\n"
        skel = stem.with_suffix(".skel").read_bytes()
        self.api = load_library()
        self.api.model_prepare_atlas(int(VoidPtr(texture.bits())), w*h)
        self.texture = bytes(texture.constBits())
        self.handle = self.api.model_open_token(atlas, len(atlas), skel, len(skel))
        if not self.handle:
            raise ValueError(f"无法加载召唤物骨骼 {stem}")
        self.close = finalize(self, self.api.model_close, self.handle)
        self.bounds = (ct.c_float * 4)()

    def sample(self, name, seconds):
        if not self.close.alive:
            raise RuntimeError("召唤物骨骼已释放")
        duration = self.api.model_sample_token(self.handle, name.encode(), seconds, False)
        if duration < 0.:
            raise ValueError(f"缺少召唤物动作 {name}")
        return duration

    def render(self, name, seconds, scale):
        self.sample(name, seconds)
        self.api.model_pose_bounds(self.handle, self.bounds)
        left, top, right, bottom = self.bounds
        rect = QRectF(left*scale, -top*scale, (right-left)*scale, (top-bottom)*scale).toAlignedRect()
        if rect.isEmpty():
            return QImage(), rect
        image = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
        if not image.isNull():
            image.fill(Qt.transparent)
            self.api.model_draw_tile(self.handle, int(VoidPtr(image.bits())), rect.width(), rect.height(),
                                     image.bytesPerLine()//4, self.texture, self.width, self.height,
                                     scale, -rect.x(), -rect.y())
        return image, rect
