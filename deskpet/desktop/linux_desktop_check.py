"""Exercise the installed Qt windows and their tray host on a running X11 desktop."""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSystemTrayIcon
from PySide6.QtDBus import QDBusConnection

from deskpet.animation.role_assets import installed_roles
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms.dialog import RoomDialog


def check_panel(app, dialog):
    """Floating pet windows must not pin their pickers above other X11 applications."""
    deadline = time.monotonic() + 5
    while not dialog.windowHandle().isExposed():
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Window did not appear: {dialog.windowTitle()}")
        app.processEvents()
        time.sleep(.02)
    window = dialog.windowHandle()
    forbidden = Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.X11BypassWindowManagerHint
    if window.transientParent() is not None or window.flags() & forbidden:
        raise RuntimeError(f"Unexpected stacking or focus policy: {dialog.windowTitle()}")


def check_role_picker(app, pet):
    """确认选择器是可聚焦的独立窗口，不继承桌宠的置顶或绕过窗管标志。"""
    pet.show_role_picker()
    picker = pet.role_picker
    if picker is None:
        raise RuntimeError("The operator picker could not be opened")
    try:
        check_panel(app, picker)
        if not picker.folder.isVisible() or not picker.folder.isEnabled():
            raise RuntimeError("The resource folder button is unavailable")
    finally:
        picker.reject()
        app.processEvents()


def check_room_and_settings(app, pet):
    """Open both resource views in the unpacked application without deleting anything."""
    room = RoomDialog(pet)
    room.show()
    try:
        check_panel(app, room)
        if not room.folder.isVisible() or not room.catalog or room.view.image.isNull():
            raise RuntimeError("The furniture catalogue or preview is missing")
    finally:
        room.reject()
        app.processEvents()
    settings = pet.show_settings()
    try:
        check_panel(app, settings)
        settings.cleanup.click()
        review = settings.archive_dialog
        deadline = time.monotonic() + 15
        while review.working or not review.windowHandle().isExposed():
            if time.monotonic() >= deadline:
                raise RuntimeError("Archive review did not become ready")
            app.processEvents()
            time.sleep(.02)
        if review.failures or not review.status.text():
            raise RuntimeError(f"Archive review failed: {review.failures}")
        review.close_button.click()
        if review.queue.cleaning:
            raise RuntimeError("Archive review did not release the import queue")
        print(f"X11 opened the {len(room.catalog)}-theme catalogue and the archive cleanup dialog", flush=True)
    finally:
        settings.close()
        app.processEvents()


def check_desktop(app, pet_type):
    """检查 Linux 打包后的 X11、D-Bus 和透明桌宠窗体能否正常工作。"""
    if app.platformName() != "xcb":
        raise RuntimeError(f"Expected the X11 desktop backend, got {app.platformName()}")
    if not QDBusConnection.sessionBus().interface().registeredServiceNames().isValid():
        raise RuntimeError("The installed QtDBus module could not access the desktop session bus")
    pet = pet_type()
    desktop = RoamingDesktop(pet)
    try:
        if desktop.tray.icon().pixmap(32, 32).isNull() or pet.windowIcon().pixmap(32, 32).isNull():
            raise RuntimeError("The X11 tray or window icon could not be rendered")
        pet.timer.stop()
        pet.show()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            app.processEvents()
            if (pet.windowHandle().isExposed() and QSystemTrayIcon.isSystemTrayAvailable()
                    and desktop.tray.geometry().isValid()):
                break
            time.sleep(.02)
        else:
            raise RuntimeError("The pet window or its X11 tray icon did not appear")
        check_role_picker(app, pet)
        check_room_and_settings(app, pet)
        for role in installed_roles():
            pet.switch_role(role)
            pet.repaint()
            app.processEvents()
            if (pet.windowTitle() != role or not pet.windowHandle().isExposed() or
                    pet.body_region.isEmpty() or pet.grab().isNull()):
                raise RuntimeError(f"Could not display {role}")
            print(f"X11 window rendered {role}", flush=True)
    finally:
        desktop.close()
        pet.close()
    return 0
