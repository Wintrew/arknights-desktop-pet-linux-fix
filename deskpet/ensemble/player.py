"""One draggable, transparent desktop window per installed musician."""
from time import monotonic

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.animation.rig import DESKTOP_BASE_SCALE
from deskpet.animation.role_assets import PackError
from deskpet.desktop.macos_pointer import cocoa_pointer_router
from deskpet.network.file_widgets import prepare_overlay
from . import number, packs


def _grounded(left, size, area):
    return QPoint(max(area.left(), min(left, area.right()+1-size.width())),
                  max(area.top(), area.bottom()+1-size.height()))


class Player(QWidget):
    def __init__(self, slot, role, settings=None):
        from pet import pet_window_flags

        super().__init__(None, pet_window_flags())
        prepare_overlay(self)
        self.slot = slot
        self.role = role if role in packs.candidates(slot) else ""
        self.setAccessibleName(self.role)
        self.settings = settings
        self.position_key = "rehearsal/position/"+self.role
        self.saved = settings.value(self.position_key) if settings is not None else None
        self.drag = None
        self.display = None
        self.passes_mouse_input = False
        self.cocoa = cocoa_pointer_router() if QApplication.platformName() == "cocoa" else None
        self.sheet = None
        self.attempted = False
        self.frame = 0
        self.duration = 0.
        self.idle_sheet = None
        self.idle_frame = 0
        self.idle_duration = 0.
        self.idle_started = None
        self.gain = 1.
        self.solo = False
        self.audible_parts = set()

        # Keep exactly the same crop, scale and ground across idle and all
        # playing frames. Only remove the unused margins around the clip.
        width, height = packs.source_extents(self.role)
        self.units_per_pixel = max(width, height)/(packs.SIZE-8)
        w = round(width/self.units_per_pixel)+8
        h = round(height/self.units_per_pixel)+8
        self.crop = QRect((packs.SIZE-w)//2, packs.SIZE-h, w, h)
        self.set_size(100)

    @property
    def available(self):
        return bool(self.role and (not self.attempted or self.sheet is not None))

    def load(self):
        if not self.role or self.attempted:
            return
        self.attempted = True
        try:
            self.sheet, self.duration = packs.load(self.slot, self.role)
        except PackError:
            # Retry after a role pack refresh. Never show an empty window.
            return
        try:
            self.idle_sheet, self.idle_duration = packs.load(self.slot, self.role, idle=True)
        except PackError:
            # Older offline installations have only the first, resting cell.
            self.idle_sheet = None
        self._refresh()

    def closeEvent(self, event):
        self.sheet = None
        self.idle_sheet = None
        self.idle_frame = 0
        self.idle_started = None
        self.attempted = False
        self.frame = 0
        super().closeEvent(event)

    def set_size(self, percent):
        scale = DESKTOP_BASE_SCALE * percent/100 * self.units_per_pixel
        size = QSize(round(self.crop.width()*scale), round(self.crop.height()*scale))
        if size != self.size():
            self.resize(size)
            self._refresh()

    def place(self, home, screens, default_x):
        if self.drag is not None:
            if self.display in screens:
                return
            self.drag = None
        self.display = home
        saved = self.saved
        if isinstance(saved, dict):
            self.display = next((s for s in screens if s.name() == saved.get("screen")), home)
        area = self.display.availableGeometry()
        # Remember the centre of the feet, so scale changes don't lift the
        # musician off the floor. Keep an unplugged monitor's saved position.
        x = default_x
        if isinstance(saved, dict):
            x = area.x()+round(max(0., min(1., number(saved.get("x"), .5)))*area.width())
        self.move(_grounded(x-self.width()//2, self.size(), area))

    def set_passthrough(self, enabled):
        if self.passes_mouse_input == enabled:
            return
        self.passes_mouse_input = enabled
        self.drag = None
        self.setAttribute(Qt.WA_TransparentForMouseEvents, enabled)
        if self.cocoa:
            self.cocoa.update(self, QCursor.pos())
        else:
            self.setWindowFlag(Qt.WindowTransparentForInput, enabled)

    def advance(self, seconds):
        frame = idle_frame = 0
        if self.sheet is not None and self.gain > 0 and seconds is not None and self.duration > 0:
            frames = packs.COLS*packs.ROWS-1
            phase = (seconds % self.duration)/self.duration
            frame = 1 + min(frames-1, int(phase*frames))
            self.idle_started = None
        elif self.idle_sheet is not None:
            # A quiet track and a paused song both leave the musician at
            # rest. The resting clip keeps its own clock while audio stops.
            now = monotonic()
            if self.idle_started is None:
                self.idle_started = now
            frames = self.idle_sheet.height()//packs.SIZE*packs.COLS
            idle_frame = int((now-self.idle_started)*frames/self.idle_duration) % frames
        if frame != self.frame or idle_frame != self.idle_frame:
            self.frame, self.idle_frame = frame, idle_frame
            self._refresh()

    def _image(self):
        return self.idle_sheet if not self.frame and self.idle_sheet is not None else self.sheet

    def _source(self):
        cell = self.frame or self.idle_frame
        return self.crop.translated(cell % packs.COLS*packs.SIZE, cell // packs.COLS*packs.SIZE)

    def _refresh(self):
        if self.sheet is None:
            return
        # Windows layered windows already pass through zero-alpha pixels.
        # Share the regular pets' pointer routing on macOS and mask on X11.
        if self.cocoa:
            self.cocoa.update(self, QCursor.pos())
        elif QApplication.platformName() not in ("windows", "offscreen"):
            from pet import set_visible_shape, visible_region
            set_visible_shape(self, visible_region(self._image().copy(self._source()), self.size()))
        self.update()

    def paintEvent(self, event):
        if self.sheet is not None:
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawImage(self.rect(), self._image(), self._source())

    def showEvent(self, event):
        super().showEvent(event)
        if self.cocoa:
            self.cocoa.show(self)

    def hideEvent(self, event):
        self.drag = None
        if self.cocoa:
            self.cocoa.hide(self)
        super().hideEvent(event)

    def captures_pointer(self):
        return self.drag is not None

    def input_contains(self, pos):
        if self.sheet is None or not self.rect().contains(pos):
            return False
        src = self._source()
        x = src.left() + pos.x()*src.width()//self.width()
        y = src.top() + pos.y()*src.height()//self.height()
        return self._image().pixelColor(x, y).alpha() != 0

    def mousePressEvent(self, event):
        if (event.button() == Qt.LeftButton and not self.passes_mouse_input
                and self.input_contains(event.position().toPoint())):
            self.drag_origin = self.pos()
            self.drag = event.globalPosition().toPoint()-self.drag_origin
            self.raise_()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            # Let the pointer cross screen boundaries before fitting the
            # whole character to the destination work area on release.
            self.move(event.globalPosition().toPoint()-self.drag)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag is None:
            return
        point = event.globalPosition().toPoint()
        position = point-self.drag
        self.drag = None
        if position == self.drag_origin:
            self.move(position)
            return
        self.display = QApplication.screenAt(point) or self.screen()
        area = self.display.availableGeometry()
        self.move(_grounded(position.x(), self.size(), area))
        self.saved = dict(screen=self.display.name(), x=(self.x()+self.width()//2-area.x())/area.width())
        if self.settings is not None:
            self.settings.setValue(self.position_key, self.saved)
