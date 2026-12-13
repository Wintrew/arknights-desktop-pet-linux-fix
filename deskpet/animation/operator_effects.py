"""Operator-specific desktop interactions and the short, click-through fire shower."""
import math
import time
from functools import lru_cache

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.animation.role_assets import asset_path

ANGEL = "新约能天使"
TALULAH = "塔露拉（友方）"


@lru_cache(maxsize=2)
def _sprite(path):
    """按资源名读取特效贴图，缓存预乘透明度格式的图像。"""
    return QImage(str(path)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


def sprite(name):
    path = asset_path(TALULAH, f"effects/{name}")
    return _sprite(path) if path.is_file() else QImage()


class FireRain(QWidget):
    lanes = 6
    waves = 4
    interval = .85
    travel_time = 2.6

    def __init__(self, pet, image):
        """在角色所在屏幕建立允许鼠标穿透的火雨覆盖层。"""
        super().__init__(pet, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setGeometry(pet.display.availableGeometry())
        self.image = image
        self.started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.timer.start(33)
        self.show()
        self.setGeometry(pet.display.availableGeometry())

    def advance(self):
        """在最后一波火雨飞出屏幕后关闭特效，否则请求更新一帧。"""
        if time.monotonic()-self.started >= (self.waves-1)*self.interval+self.travel_time:
            self.close()
        else:
            self.update()

    def paintEvent(self, event):
        """按波次与轨道计算火焰位置，绘制当前时刻的火雨。"""
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(event.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        elapsed = time.monotonic()-self.started
        width = min(190., self.height()/self.lanes*1.45, self.width()*.17)
        height = width*72/192
        for wave in range(self.waves):
            age = elapsed-wave*self.interval
            if not 0 <= age < self.travel_time:
                continue
            left = -width+(self.width()+width)*age/self.travel_time
            for lane in range(self.lanes):
                center = (lane+.5)*self.height()/self.lanes
                frame = (int(age*24)+lane*5+wave*3)%16
                p.drawImage(QRectF(left, center-height/2, width, height), self.image,
                            QRectF(frame%4*192, frame//4*72, 192, 72))
        p.end()


class OperatorEffects:
    def __init__(self, role):
        """初始化光环亮度、技能冷却及火雨窗体引用。"""
        self.halo = 0
        self.edr_active = False
        self.ready_at = time.monotonic()+45
        self.target = QRectF()
        self.rain = None
        self.skill_image = sprite("skill_ready.png") if role == TALULAH else QImage()
        self.rain_image = sprite("oxi_fire.png") if role == TALULAH else QImage()

    def clear(self, pet):
        """关闭当前角色的高亮光环和火雨，并清空特效命中区域。"""
        if self.edr_active:
            pet.rig.api.pet_halo_edr(int(pet.winId()), 0., 0., 0., 0.)
            self.edr_active = False
        if self.rain:
            self.rain.close()
            self.rain = None
        self.target = QRectF()

    def skill_rect(self, pet, origin, rear=False):
        """技能就绪时计算贴着塔露拉头顶的图标区域，并支持背面帧。"""
        if (pet.rig.name != TALULAH or time.monotonic() < self.ready_at
                or self.skill_image.isNull() or self.rain_image.isNull()):
            return QRectF()
        if rear:
            # The baked rear frames have their own head pose. Measure the
            # crown from the rendered upper band in these frames.
            body = pet.body_region.boundingRect()
            band = QRect(body.x(), body.y(), body.width(), max(1, body.height()//5))
            head = QRectF(pet.body_region.intersected(band).boundingRect())
        else:
            head = pet.basis().mapRect(pet.rig.head_bounds()).translated(origin)
        scale = pet.size_percent/100*pet.control.scale
        size = 27*scale
        return QRectF(head.center().x()-size/2, head.top()-size-3*scale, size, size)

    def paint_skill(self, painter, rect):
        """在指定区域绘制带轻微脉动的技能就绪图标。"""
        pulse = rect.width()*.04*(1+math.sin(4*time.monotonic()))
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(rect.adjusted(pulse,pulse,-pulse,-pulse), self.skill_image)

    def layout(self, pet):
        """按角色和当前骨骼姿态更新光环或技能图标的绘制及命中区域。"""
        self.target = QRectF()
        role = pet.rig.name
        visible = (not pet.portal and not pet.descent and pet.mode in ("walk","hover","rest","perch","dance")
                   and not pet.rig.turn_projection)
        if visible and role == ANGEL:
            halo = pet.rig.halo_bounds(self.halo)
            if not halo.isEmpty():
                self.target = pet.basis().mapRect(halo).translated(pet.origin)
        elif role == TALULAH:
            self.target = self.skill_rect(pet, pet.origin, pet.descent or pet.rig.turn_projection)
            if not self.target.isEmpty():
                p = pet.overlay_painter()
                if pet.portal:
                    p.setClipRect(pet.portal.clip(pet))
                self.paint_skill(p, self.target)
                p.end()
        if QApplication.platformName()=="cocoa" and (self.edr_active or
                (role==ANGEL and self.halo==1 and pet.isVisible() and not self.target.isEmpty())):
            r = self.target if role==ANGEL and self.halo==1 else QRectF()
            self.edr_active = bool(pet.rig.api.pet_halo_edr(int(pet.winId()), r.x(),r.y(),r.width(),r.height()))

    def click(self, pet, pos):
        """处理光环或技能图标的点击，返回事件是否被特效消费。"""
        if self.target.isEmpty() or not self.target.contains(pos):
            return False
        if pet.rig.name == ANGEL:
            self.halo = -1 if self.halo == 1 else 1
            pet.rig.halo_bounds(self.halo)
            pet.rig.draw()
        else:
            self.ready_at = time.monotonic()+45
            self.rain = FireRain(pet, self.rain_image)
            self.rain.destroyed.connect(self.rain_closed)
        pet.redraw()
        return True

    def rain_closed(self):
        """清空已关闭的火雨覆盖层引用。"""
        self.rain = None
