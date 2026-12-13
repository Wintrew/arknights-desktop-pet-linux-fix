"""The whale maid's illustrated parts follow the two-arm animation skeleton."""
import ctypes as ct
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QTransform

from deskpet.animation.blink import eyelid_closure
from deskpet.animation.rig import ALL_PARTS, BODY, DENSITY, FOOT, FOREARM, HEAD, PALM, SHIN, THIGH, UPPER_ARM

HEAD_RECT = QRectF(-99, -148, 189, 175)


def paint_eyelids(painter, closure, image):
    """Move the illustrated eyelids across the eyes in source-image coordinates."""
    if closure <= .001:
        return
    painter.save()
    painter.translate(HEAD_RECT.topLeft())
    painter.scale(HEAD_RECT.width()/image.width(), HEAD_RECT.height()/image.height())
    for left, right, upper, lower, drop in (
        (QPointF(138, 250), QPointF(219, 253), (157, 232, 188, 220), (157, 297, 223, 309), 48.),
        (QPointF(261, 251), QPointF(302, 237), (266, 228, 290, 222), (267, 291, 297, 301), 49.),
    ):
        mask = QPainterPath(left)
        mask.cubicTo(*upper, right.x(), right.y())
        mask.cubicTo(*lower[2:], *lower[:2], left.x(), left.y())
        mask.closeSubpath()

        lid = QPainterPath(left)
        lid.cubicTo(upper[0], upper[1]+drop*closure,
                    upper[2], upper[3]+drop*closure, right.x(), right.y())
        cover = QPainterPath(lid)
        cover.cubicTo(*upper[2:], *upper[:2], left.x(), left.y())
        cover.closeSubpath()
        skin = QLinearGradient(0., min(upper[1], upper[3]), 0., max(lower[1], lower[3]))
        skin.setColorAt(0., QColor("#f8ddd4"))
        skin.setColorAt(.55, QColor("#fde8e0"))
        skin.setColorAt(1., QColor("#fbdacf"))
        painter.save()
        painter.setClipPath(mask)
        painter.fillPath(mask if closure >= .96 else cover, skin)
        painter.strokePath(lid, QPen(QColor("#493342"), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.restore()
    painter.restore()
MOUTH_PIXEL = QPointF(250, 305)

@lru_cache(maxsize=1)
def parts(root):
    """读取并缓存大肥鱼前景部件、肢体贴图与绘制数据。"""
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


def segment_geometry(start, end, width):
    """根据骨节两端和指定宽度构造贴图的局部变换与目标矩形。"""
    direction = end-start
    length = math.hypot(direction.x(), direction.y())
    if length < .01:
        return
    transform = QTransform()
    transform.translate(start.x(), start.y())
    transform.rotate(math.degrees(math.atan2(-direction.x(), direction.y())))
    return transform, QRectF(-width/2, -2., width, length+4.)


def paint_segment(p, image, transform, rect):
    """使用指定变换将一个肢体贴图绘制到目标矩形。"""
    p.save()
    p.setTransform(transform, True)
    p.drawImage(rect, image)
    p.restore()


def segment(p, image, start, end, width):
    """按两个骨骼端点的位置和宽度绘制一段肢体贴图。"""
    geometry = segment_geometry(start, end, width)
    if geometry:
        paint_segment(p, image, *geometry)


class WhaleCostume:
    def __init__(self, rig, root):
        """通过参考骨骼创建大肥鱼的分件外观，并记录局部对齐参数。"""
        self.pose = (ct.c_float * 36)()
        self.head_bounds = QRectF()
        self.images = parts(root / "dafeiyu")
        rig.api.model_costume_pose(rig.handle, self.pose)
        self.head_rest = self.pose[34]

    def arm_segments(self, side, parts=ALL_PARTS):
        """根据所选手臂的骨架坐标生成上臂、前臂与手掌的绘制参数。"""
        values = self.pose[6+6*side:12+6*side]
        shoulder, elbow, hand = (QPointF(x, y) for x, y in zip(values[::2], values[1::2]))
        # The right-facing drawing places the near shoulder on image left.
        shoulder += QPointF(-8, 2) if side else QPointF(5, -3)
        elbow += QPointF(-3, 0) if side else QPointF(2, 0)
        depth = 1. if side else .87
        wrist = .28*elbow + .72*hand
        for bit, name, start, end, width in ((UPPER_ARM[side], "upper_arm", shoulder, elbow, 48),
                                             (FOREARM[side], "sleeve", elbow, wrist, 39),
                                             (PALM[side], "hand", wrist, hand, 25)):
            if not parts & bit:
                continue
            geometry = segment_geometry(start, end, width*depth)
            if geometry:
                yield self.images[name], *geometry

    def arm_bounds(self, side):
        """返回指定一侧大肥鱼手臂的局部绘制范围。"""
        bounds = QRectF()
        for _, transform, rect in self.arm_segments(side):
            bounds = bounds.united(transform.mapRect(rect))
        return bounds

    def paint_arm(self, painter, side, parts=ALL_PARTS):
        """绘制独立的一侧大肥鱼手臂，供覆盖层处理遮挡。"""
        for image, transform, rect in self.arm_segments(side, parts):
            paint_segment(painter, image, transform, rect)

    def parts_bounds(self, parts, rig):
        """躯干与披发使用整图范围，肢体使用活动骨节范围。"""
        if parts & BODY:
            rect = rig.paint_rect()
            scale = DENSITY / rig.scale
            return QRectF(rect.topLeft()*scale, rect.bottomRight()*scale)
        bounds = QRectF(self.head_bounds) if parts & HEAD else QRectF()
        for side in (0, 1):
            for _, transform, rect in self.arm_segments(side, parts):
                bounds = bounds.united(transform.mapRect(rect))
            if parts & (THIGH[side] | SHIN[side] | FOOT[side]):
                # Allow for the width of the calf and the rotated boot.
                for joint in (9+side*3, 10+side*3, 11+side*3, 15+side):
                    x, y = self.pose[joint*2:joint*2+2]
                    bounds = bounds.united(QRectF(x-80, y-80, 160, 160))
        return bounds

    def _head_transform(self, head, torso_axis):
        # Lift the illustrated jaw off the donor rig's collar along the torso.
        head = head + torso_axis * (6 / max(1., math.hypot(torso_axis.x(), torso_axis.y())))
        transform = QTransform()
        transform.translate(head.x(), head.y())
        transform.rotate(self.pose[34]-self.head_rest)
        return transform

    def mouth(self, rig):
        """Read this frame's illustrated mouth, even before the next draw."""
        rig.api.model_costume_pose(rig.handle, self.pose)
        head, chest, hip = (QPointF(*self.pose[i:i+2]) for i in (0, 2, 4))
        image = self.images["head"]
        local = HEAD_RECT.topLeft() + QPointF(MOUTH_PIXEL.x()*HEAD_RECT.width()/image.width(),
                                               MOUTH_PIXEL.y()*HEAD_RECT.height()/image.height())
        return self._head_transform(head, chest-hip).map(local)

    def draw(self, rig, multiplier):
        """根据当前参考骨骼姿态分层合成大肥鱼的衣服、脸和四肢。"""
        rig.api.model_costume_pose(rig.handle, self.pose)
        rig.frame.fill(Qt.transparent)
        p = QPainter(rig.frame)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(rig.base*multiplier)
        p.scale(rig.scale*multiplier, rig.scale*multiplier)
        self.paint_parts(p, ALL_PARTS, rig)
        p.end()

    def paint_parts(self, p, parts, rig):
        """将手臂、腿和头部按原有衣物顺序及裙摆裁剪分层绘制。"""
        joints = [QPointF(x, y) for x, y in zip(self.pose[:34:2], self.pose[1:34:2])]
        head, chest, hip = joints[:3]
        if parts & BODY:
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
        head_transform = self._head_transform(head, torso_axis)
        head_angle = self.pose[34]-self.head_rest
        if parts & BODY:
            p.save()
            p.translate(head_transform.dx(), head_transform.dy())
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
            if not parts & (THIGH[side] | SHIN[side] | FOOT[side]):
                continue
            thigh, knee, ankle = joints[9+3*side:12+3*side]
            sole = joints[15+side]
            depth = .90 if side == 0 else 1.
            if parts & THIGH[side]:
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
            if parts & FOOT[side]:
                paint_segment(p, self.images["shoe"], foot, box)
            if parts & SHIN[side]:
                segment(p, self.images["sock"], knee, join, 37*depth)
        p.restore()

        self.paint_arm(p, 0, parts)
        if parts & BODY:
            self._paint_dress(p, head_transform, torso, torso_length, skirt, hem)
        self.paint_arm(p, 1, parts)
        if parts & HEAD:
            self._paint_head(p, head_transform, rig)

    def _paint_dress(self, p, head_transform, torso, torso_length, skirt, hem):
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

    def _paint_head(self, p, head_transform, rig):
        p.save()
        p.setTransform(head_transform, True)
        self.head_bounds = head_transform.mapRect(HEAD_RECT)
        p.drawImage(HEAD_RECT, self.images["head"])
        if self.pose[35] > .001:
            p.setOpacity(min(1., self.pose[35]*1.8))
            p.drawImage(HEAD_RECT, self.images["smile"])
        p.setOpacity(1.)
        paint_eyelids(p, eyelid_closure(rig.lid_phase), self.images["head"])
        p.restore()
