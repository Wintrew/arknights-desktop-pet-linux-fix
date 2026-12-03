"""The whale maid's illustrated parts follow the two-arm animation skeleton."""
import ctypes as ct
import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QTransform


@lru_cache(maxsize=1)
def parts():
    root = Path(__file__).resolve().parent / "assets/dafeiyu"
    images = {}
    for name in ("head", "back", "hair", "tail", "dress", "dress_back",
                 "upper_arm", "sleeve", "hand", "thigh", "sock", "shoe"):
        image = QImage(str(root / (name + ".png")))
        if image.isNull():
            raise RuntimeError(f"大肥鱼部件缺失 {name}")
        images[name] = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    # Split inside the waistband with an overlap to keep the join covered
    # when the flared lower panel follows the thighs.
    dress = images.pop("dress")
    bodice_end = round(dress.height()*.40)
    skirt_start = round(dress.height()*.34)
    images["bodice"] = dress.copy(0, 0, dress.width(), bodice_end)
    images["skirt"] = dress.copy(0, skirt_start, dress.width(), dress.height()-skirt_start)
    images["tail"] = images["tail"].mirrored(True, False)
    smile = images["head"].copy()
    painter = QPainter(smile)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#ffe9df"))
    painter.drawEllipse(QRectF(240, 298, 20, 13))
    mouth = QPainterPath(QPointF(239, 304))
    mouth.quadTo(251, 309, 259, 300)
    mouth.quadTo(252, 322, 239, 304)
    painter.setBrush(QColor("#ce7d7b"))
    painter.drawPath(mouth)
    painter.end()
    # This edge overlaps the ankle drawn into the shoe. Remove the sock
    # sprite's closed bottom cuff and the shoe sprite's cutout top outline.
    sock = images["sock"]
    images["sock"] = sock.copy(0, 0, sock.width(), round(sock.height()*.81))
    shoe = images["shoe"]
    images["shoe"] = shoe.copy(0, 6, shoe.width(), shoe.height()-6)
    images["smile"] = smile
    return images


def segment(p, image, start, end, width):
    direction = end-start
    length = math.hypot(direction.x(), direction.y())
    if length < .01:
        return
    p.save()
    p.translate(start)
    p.rotate(math.degrees(math.atan2(-direction.x(), direction.y())))
    p.drawImage(QRectF(-width/2, -2., width, length+4.), image)
    p.restore()


class WhaleCostume:
    def __init__(self, rig):
        self.pose = (ct.c_float * 36)()
        self.head_bounds = QRectF()
        self.images = parts()
        rig.api.model_costume_pose(rig.handle, self.pose)
        self.head_rest = self.pose[34]

    def draw(self, rig, multiplier):
        rig.api.model_costume_pose(rig.handle, self.pose)
        joints = [QPointF(x, y) for x, y in zip(self.pose[:34:2], self.pose[1:34:2])]
        head, chest, hip = joints[:3]
        rig.frame.fill(Qt.transparent)
        p = QPainter(rig.frame)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(rig.base*multiplier)
        p.scale(rig.scale*multiplier, rig.scale*multiplier)
        p.save()
        p.translate(hip)
        p.rotate(6*math.sin(2*math.pi*rig.walk_phase()))
        p.drawImage(QRectF(-151, 12, 152, 70), self.images["tail"])
        p.restore()
        torso_axis = chest-hip
        torso_length = math.hypot(torso_axis.x(), torso_axis.y())
        waist = hip + torso_axis*(20/max(1., torso_length))
        torso = QTransform()
        torso.translate(waist.x(), waist.y())
        torso.rotate(math.degrees(math.atan2(torso_axis.x(), -torso_axis.y())))
        # The donor skeleton places the jaw directly on the collar. Lift the
        # illustrated head along the body's axis, including when held upside down.
        head += torso_axis*(6/max(1., torso_length))
        head_angle = self.pose[34]-self.head_rest
        head_transform = QTransform()
        head_transform.translate(head.x(), head.y())
        head_transform.rotate(head_angle)
        p.save()
        p.translate(head)
        p.rotate(.45*head_angle + 2*math.sin(2*math.pi*rig.walk_phase()))
        p.drawImage(QRectF(-118, -130, 208, 263), self.images["hair"])
        p.restore()
        local, _ = torso.inverted()
        knees = [local.map(joints[i]) for i in (10, 13)]
        # Gather the skirt over a raised knee, and let the hem follow the
        # collective leg movement without pulling the belt off the torso.
        gather = min(1., max(0., (55-min(k.y() for k in knees))/55))
        hem = 116-27*gather
        skirt = QTransform(torso)
        skirt.shear(max(-.23, min(.23, (knees[0].x()+knees[1].x())/260)), 0.)

        # Opaque cloth occludes legs up to the opening. A tall knee must
        # not reappear beside the waist when the body's pose folds forward.
        legs_visible = QPainterPath()
        legs_visible.addRect(QRectF(-1600, hem-19, 3200, 1600))
        p.save()
        p.setClipPath(skirt.map(legs_visible), Qt.IntersectClip)
        for side in (0, 1):
            thigh, knee, ankle = joints[9+3*side:12+3*side]
            sole = joints[15+side]
            depth = .90 if side == 0 else 1.
            segment(p, self.images["thigh"], thigh, knee, 49*depth)
            delta = sole-ankle
            foot = QTransform()
            foot.translate(sole.x(), sole.y())
            foot.rotate(math.degrees(math.atan2(-delta.x(), delta.y()))+11.)
            width = 54*depth
            height = width*self.images["shoe"].height()/self.images["shoe"].width()
            box = QRectF(-width*.60, -height, width, height)
            # The two sprites meet inside the stocking, above the instep.
            join = foot.map(QPointF(box.left()+width*.30, box.top()+height*.22))
            p.save()
            p.setTransform(foot, True)
            p.drawImage(box, self.images["shoe"])
            p.restore()
            segment(p, self.images["sock"], knee, join, 37*depth)
        p.restore()

        def arm(side):
            shoulder, elbow, hand = joints[3+3*side:6+3*side]
            # The right-facing drawing shows the shoulder on image left in
            # front. Bring its sleeve out while keeping the IK palm fixed.
            near = side == 1
            shoulder += QPointF(-8 if near else 5, 2 if near else -3)
            elbow += QPointF(-3 if near else 2, 0)
            depth = 1. if near else .87
            wrist = .28*elbow + .72*hand
            segment(p, self.images["upper_arm"], shoulder, elbow, 48*depth)
            segment(p, self.images["sleeve"], elbow, wrist, 39*depth)
            segment(p, self.images["hand"], wrist, hand, 25*depth)

        arm(0)
        neckline = 20-torso_length-40
        # Attach the upper edge to the jaw and tuck the lower edge behind
        # the ruff. These anchors follow different bones during a lift.
        jaw_left = head_transform.map(QPointF(1, -2))
        jaw_right = head_transform.map(QPointF(21, -2))
        collar_left = torso.map(QPointF(-3, neckline+8))
        collar_right = torso.map(QPointF(23, neckline+7))
        neck = QPainterPath(jaw_left)
        neck.lineTo(jaw_right)
        neck.quadTo((jaw_right+collar_right)*.5-QPointF(1, 0), collar_right)
        neck.lineTo(collar_left)
        neck.quadTo((jaw_left+collar_left)*.5+QPointF(2, 0), jaw_left)
        p.fillPath(neck, QColor("#f8d8ca"))
        shade = QPainterPath(jaw_left)
        shade.lineTo(jaw_right)
        shade.lineTo(.58*jaw_right+.42*collar_right)
        shade.quadTo(.40*jaw_left+.60*collar_left, .22*jaw_left+.78*collar_left)
        p.fillPath(shade, QColor("#e7bcb3"))
        p.save()
        p.setTransform(torso, True)
        p.drawImage(QRectF(-73, neckline, 147, 7-neckline), self.images["bodice"])
        p.restore()
        p.save()
        p.setTransform(skirt, True)
        p.drawImage(QRectF(-73, -4, 147, hem+4), self.images["skirt"])
        p.restore()
        arm(1)
        p.save()
        p.setTransform(head_transform, True)
        rect = QRectF(-99, -148, 189, 175)
        self.head_bounds = head_transform.mapRect(rect)
        p.drawImage(rect, self.images["head"])
        if self.pose[35] > .001:
            p.setOpacity(min(1., self.pose[35]*1.8))
            p.drawImage(rect, self.images["smile"])
        p.restore()
        p.end()
