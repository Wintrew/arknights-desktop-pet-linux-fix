"""Click-through presentation of seated groups and separate walking props."""
import sys
from weakref import WeakSet

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget

from deskpet.desktop.depth_order import actor_depth


class BackgroundLayer(QWidget):
    """A painted prop layer that cannot receive mouse input."""

    visible_layers = WeakSet()

    def __init__(self, view, flags):
        super().__init__(view, flags | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.view = view
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.source = QImage()
        self.opacity = 1.
        self.seated = False

    @classmethod
    def refresh_overlapping(cls, bounds):
        """Refresh occlusion when a nearby sprite moves, changes pose, or hides."""
        for layer in tuple(cls.visible_layers):
            if layer.geometry().intersects(bounds):
                layer.update()

    def foreground_views(self):
        pet = getattr(self.view, "pet", self.view)
        desktop = pet.desktop
        pets = (pet,) if desktop is None else (pet, desktop.home, *desktop.visitor_pets, *desktop.leaving)
        depth = actor_depth(pet)
        for actor in dict.fromkeys(pets):
            # A distant sprite must not cut a transparent hole in a nearer prop.
            if actor_depth(actor) > depth:
                continue
            if actor.isVisible():
                yield actor
            if actor.edge_view is not None and actor.edge_view.isVisible():
                yield actor.edge_view

    def set_opacity(self, opacity):
        if self.opacity != opacity:
            self.setWindowOpacity(opacity)
            self.opacity = opacity

    def begin_layer(self, geometry, opacity):
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        self.set_opacity(opacity)
        ratio = self.view.devicePixelRatioF()
        size = geometry.size()*ratio
        if self.source.size() != size or self.source.devicePixelRatio() != ratio:
            self.source = QImage(size, QImage.Format_ARGB32_Premultiplied)
            self.source.setDevicePixelRatio(ratio)
        self.source.fill(Qt.transparent)
        painter = QPainter(self.source)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        return painter

    def show_bench(self, rect, image, weight, sitters):
        """Submit furniture, bodies and labels to the compositor as one window."""
        self.seated = True
        self.visible_layers.discard(self)
        bounds = rect.toAlignedRect()
        for pet in sitters:
            bounds |= pet._painted_bounds.translated(pet.pos())
        # Keep the native surface stable while hair and hands move slightly.
        geometry = self.geometry()
        if not geometry.contains(bounds) or not bounds.adjusted(-32, -32, 32, 32).contains(geometry):
            geometry = bounds.adjusted(-12, -12, 12, 12)
        geometry = geometry.intersected(self.view.rest_area())
        if geometry.isEmpty():
            self.hide()
            return
        with self.begin_layer(geometry, self.view.opacity_percent/100.) as painter:
            painter.translate(-geometry.topLeft())
            painter.setOpacity(weight)
            painter.drawImage(rect, image)
            painter.setOpacity(1.)
            for pet in sitters:
                painter.setClipRect(pet._painted_bounds.translated(pet.pos()))
                painter.drawImage(pet.pos(), pet.frame)
        if not self.isVisible():
            self.show()
        # A busy Qt Quick loop can merge two successive QWidget updates.
        # Flush the completed bench once, after all sitters have drawn.
        if self.view.gpu_display and self.view.gpu_display.available:
            self.repaint()
        else:
            self.update()

    def show_broom(self, broom, transform, clip, opacity):
        """Keep the walking broom behind all nearby foreground sprites."""
        self.seated = False
        point, image = broom
        bounds = transform.mapRect(QRectF(point, image.deviceIndependentSize()))
        rect = bounds.intersected(QRectF(clip)).toAlignedRect()
        if rect.isEmpty() or not self.view.isVisible():
            self.hide()
            return
        painter = self.begin_layer(rect.translated(self.view.pos()), opacity)
        painter.translate(-rect.topLeft())
        painter.setClipRect(clip)
        painter.setTransform(transform, True)
        painter.drawImage(*broom)
        painter.end()
        if not self.isVisible():
            self.show()
        self.visible_layers.add(self)
        self.update()

    def composed_frame(self):
        """Only loose props need silhouette cutouts. A bench group is opaque to passers-by."""
        if self.seated:
            return self.source
        frame = self.source.copy()
        if frame.isNull():
            return frame
        painter = QPainter(frame)
        painter.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        for view in self.foreground_views():
            if not view.frame.isNull() and self.geometry().intersects(view._painted_bounds.translated(view.pos())):
                painter.drawImage(QPointF(view.pos()-self.pos()), view.frame)
        painter.end()
        return frame

    def hideEvent(self, event):
        self.visible_layers.discard(self)
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(0, 0, self.composed_frame())
        painter.end()
        if self.seated and self.view.bench:
            for sitter in self.view.bench.occupants.values():
                if sitter.isVisible():
                    sitter.record_rendered_frame()
