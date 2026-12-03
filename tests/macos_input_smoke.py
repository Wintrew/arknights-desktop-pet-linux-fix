"""Run with QT_QPA_PLATFORM=cocoa python -m tests.macos_input_smoke on a macOS desktop."""
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from pet import Amiya, pet_window_flags


def check():
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "cocoa"
    back = QWidget(None, pet_window_flags())
    back.setAttribute(Qt.WA_ShowWithoutActivating)
    back.setAutoFillBackground(True)
    pet = Amiya("阿米娅", size=100)
    pet.setAttribute(Qt.WA_ShowWithoutActivating)
    pet.timer.stop()
    try:
        # Own both windows so this check can run without clicking another app.
        pet.root = QPointF(app.primaryScreen().availableGeometry().center())
        pet.redraw()
        back.setGeometry(pet.geometry())
        back.show()
        pet.show()
        pet.raise_()
        assert QTest.qWaitForWindowExposed(pet)
        for carrying in (False, True):
            pet.carry_files(carrying)
            for facing in (1, -1):
                pet.facing = facing
                pet.rig.step(.14, 1, 0., 0.)
                pet.redraw()
                QTest.qWait(50)
                corner = pet.mapToGlobal(QPoint(8, 8))
                bounds = pet.body_region.boundingRect()
                center = pet.mapToGlobal(bounds.center())
                ears = pet.mapToGlobal(QPoint(bounds.center().x(), bounds.top()+12))
                assert app.topLevelAt(corner) is back, "transparent margin swallowed input"
                assert app.topLevelAt(ears) is back, "empty space between ears swallowed input"
                assert app.topLevelAt(center) is pet, "body lost input"
                assert not pet.mask().isEmpty()
                # Expand the logical-pixel mask on the display's physical pixel
                # grid. Even a one-alpha hair tip must remain inside the window.
                mask_image = QImage(pet.frame.size(), QImage.Format_ARGB32_Premultiplied)
                mask_image.setDevicePixelRatio(pet.frame.devicePixelRatio())
                mask_image.fill(Qt.transparent)
                painter = QPainter(mask_image)
                painter.setClipRegion(pet.mask())
                painter.fillRect(pet.rect(), Qt.white)
                painter.end()
                alpha = bytes(pet.frame.constBits())[3::4]
                covered = bytes(mask_image.constBits())[3::4]
                assert any(0 < a < 255 for a in alpha)
                lost = sum(1 for a, visible in zip(alpha, covered) if a and not visible)
                assert not lost, f"window mask clipped {lost} physical pixels"
    finally:
        pet.close()
        pet.rig.close()
        back.close()


if __name__ == "__main__":
    check()
