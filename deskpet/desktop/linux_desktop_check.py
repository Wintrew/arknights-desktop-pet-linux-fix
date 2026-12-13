"""Exercise the installed Qt windows and their tray host on a running X11 desktop."""
import time

from PySide6.QtWidgets import QSystemTrayIcon
from PySide6.QtDBus import QDBusConnection

from deskpet.animation.role_assets import installed_roles
from deskpet.network.roaming_ui import RoamingDesktop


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
