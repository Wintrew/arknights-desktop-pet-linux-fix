"""Route AppKit mouse input through non-interactive parts of pet windows."""
import ctypes as ct
from weakref import WeakSet

from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from deskpet.animation.rig import load_library


_MouseMoved = ct.CFUNCTYPE(None)


class CocoaPointerRouter:
    """Share mouse-movement monitors across the visible Cocoa pet windows."""

    def __init__(self, app):
        api = load_library()
        self._set_ignored = api.pet_set_mouse_ignored
        self._watch = api.pet_watch_mouse
        self._watch.argtypes, self._watch.restype = [_MouseMoved], ct.c_void_p
        self._unwatch = api.pet_unwatch_mouse
        self._unwatch.argtypes, self._unwatch.restype = [ct.c_void_p], None
        self._callback = _MouseMoved(self.refresh)
        self._monitors = None
        self._pets = WeakSet()
        app.aboutToQuit.connect(self.stop)

    def show(self, pet):
        self._pets.add(pet)
        if self._monitors is None:
            self._monitors = self._watch(self._callback)
        self.update(pet, QCursor.pos())

    def hide(self, pet):
        self._pets.discard(pet)
        if not self._pets:
            self.stop()

    def stop(self):
        if self._monitors is not None:
            self._unwatch(self._monitors)
            self._monitors = None

    def refresh(self):
        cursor = QCursor.pos()
        for pet in tuple(self._pets):
            self.update(pet, cursor)

    def update(self, pet, cursor):
        if not pet.isVisible() or pet.windowHandle() is None:
            return
        receives_mouse = not pet.passes_mouse_input and (
            pet.captures_pointer() or pet.input_contains(pet.mapFromGlobal(cursor))
        )
        self._set_ignored(int(pet.winId()), not receives_mouse)


def cocoa_pointer_router():
    app = QApplication.instance()
    if not hasattr(app, "_pet_pointer_router"):
        app._pet_pointer_router = CocoaPointerRouter(app)
    return app._pet_pointer_router
