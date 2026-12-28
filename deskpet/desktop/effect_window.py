"""Small desktop effects, independent of the pet's input mask and rendering backend."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget


class EffectWindow(QWidget):
    def __init__(self, owner):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)

    def present(self, rect):
        """Position a transparent tile in desktop logical coordinates."""
        if isinstance(rect, QRectF):
            rect = rect.toAlignedRect()
        if rect.isEmpty():
            self.hide()
            return
        self.setWindowOpacity(self.parentWidget().opacity_percent / 100.)
        self.setGeometry(rect)
        if self.isHidden():
            self.show()
            self.setGeometry(rect)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            painter.fillRect(event.rect(), Qt.transparent)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            self.paint_effect(painter)

    def paint_effect(self, painter):
        raise NotImplementedError
