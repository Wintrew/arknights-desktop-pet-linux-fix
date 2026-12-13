"""Project the dancing front and the matching rear view around the planted foot."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QTransform

from deskpet.animation.backview import BackView


class DanceTurn:
    def __init__(self, name, *, outfit=""):
        """准备角色的背面图集与当前转身动画的缓存。"""
        self.name = name
        self.outfit = outfit
        self.back = BackView(name, outfit=outfit)
        self.rear_move = self.rear_view = None
        self.height = None

    def composite(self, rig, phase, origin, feet, pixel_scale, rear_motion=None):
        """围绕支撑脚投影正面姿态和背面帧，将合成结果写回帧缓冲并返回骨骼坐标变换。"""
        frame = rig.frame
        sole_y = origin.y() - feet[2]*pixel_scale
        if rear_motion:
            move, loop_phase = rear_motion
            if self.rear_move != move:
                self.rear_move = move
                self.rear_view = BackView(self.name, move, outfit=self.outfit)
            back = self.rear_view.frame(loop_phase)
        else:
            back = self.back.frame(phase)
        rear = back is not None and not back.isNull()
        # Accelerate out of the wind-up and slow through the finish. Rigs
        # without a reverse view pivot to three-quarter profile and return.
        pos = phase*phase*(3.-2.*phase)
        angle = 2.*math.pi*pos if rear else 1.25*math.sin(math.pi*pos)
        cosine, sine = math.cos(angle), math.sin(angle)
        width = math.hypot(cosine, .59*sine)
        pivot = QPointF(max(feet[:2]), -feet[2])
        # Project in desktop coordinates, then conjugate into the
        # high-resolution image. The same transform also locates grip targets.
        def projection(point):
            """围绕给定支点建立当前转身角度对应的横向压缩与剪切变换。"""
            transform = QTransform()
            transform.translate(point.x(), point.y())
            transform.shear(-.085*sine, 0.)
            transform.scale(width, 1.)
            transform.translate(-point.x(), -point.y())
            return transform
        rear_weight = max(0., min(1., .5-cosine/.46)) if rear else 0.
        rear_weight *= rear_weight*(3.-2.*rear_weight)
        # Keep the pose running while omitting the front raster once the back fills the view.
        if rear_weight < 1. or self.height is None or rig.costume:
            rig.draw_front()
        if self.height is None:
            mask = frame.createAlphaMask(Qt.ThresholdDither)
            bits = bytes(mask.constBits())
            top = (len(bits)-len(bits.lstrip(b'\0'))) // mask.bytesPerLine()
            self.height = max(1, round(sole_y-top))
        if rear_weight < 1.:
            region = rig.paint_region
            front = frame.copy(region)
        frame.fill(Qt.transparent)
        painter = QPainter(frame)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setTransform(projection(origin+pivot*pixel_scale))
        if rear_weight < 1.:
            painter.setOpacity(1.-rear_weight)
            painter.drawImage(region.topLeft(), front)
        if rear_weight > 0.:
            if rear_weight < 1.:
                # Cross-dissolve premultiplied edges without losing opacity
                # in regions covered by both silhouettes at the side view.
                painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.setOpacity(rear_weight)
            center = origin.x() + .5*(feet[0]+feet[1])*pixel_scale
            width_px = self.height * back.width()/back.height()
            painter.drawImage(QRectF(center-width_px/2, sole_y-self.height, width_px, self.height), back)
        painter.end()
        return projection(pivot)
