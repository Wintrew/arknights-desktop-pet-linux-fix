"""Verify the real GPU-backed pet window on an interactive Windows desktop."""

from pathlib import Path
import argparse
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QImage
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from shiboken6 import Shiboken

from benchmark_qt_quick import desktop_pixels, sprite_samples
from deskpet.animation.actions.broom_ride import ANGELINA
from deskpet.desktop.quick_display import enable_gpu_display
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya, pet_window_flags
from windows_window_seat_smoke import Desktop, wait_for


def compare_silhouette(reference, actual):
    assert reference.size() == actual.size()
    reference = reference.convertToFormat(QImage.Format_RGBA8888)
    actual = actual.convertToFormat(QImage.Format_RGBA8888)
    a, b = bytes(reference.constBits())[3::4], bytes(actual.constBits())[3::4]
    overlap = sum(x >= 128 and y >= 128 for x, y in zip(a, b))
    union = sum(x >= 128 or y >= 128 for x, y in zip(a, b))
    assert union and overlap / union >= .95, "GPU and software outlines do not align"
    return overlap / union


def check(actor, backdrop):
    actor.timer.stop()
    area = QApplication.primaryScreen().availableGeometry()
    actor.root = QPointF(area.center().x(), area.bottom() - 16 + actor.ground_offset())
    actor.redraw()
    backdrop.setStyleSheet("background: #1d6e2b")
    backdrop.setGeometry(actor.geometry())
    backdrop.show()
    actor.show()
    actor.raise_()

    display = actor.gpu_display
    assert display is not None
    wait_for(lambda: display.backend, "The actual pet did not initialize its hardware display")
    desktop = Desktop()
    window = display.window
    reference = window.grabWindow()
    actor.redraw()
    assert display.draws_mesh, "The desktop pet did not switch to GPU geometry"
    mesh_image = window.grabWindow()
    silhouette_overlap = compare_silhouette(reference, mesh_image)
    if actor.owner:
        assert not display.badge_item.frame.isNull() and display.badge_item.isVisible(), "GPU visitor name label is missing"
    pet = int(actor.winId())
    canvas = int(window.winId())
    back = int(backdrop.winId())
    assert desktop.rect(canvas) == desktop.rect(pet)
    assert desktop.user.GetWindow(canvas, 4) == pet
    blank, body = sprite_samples(actor.frame, actor.size())
    origin = desktop.rect(pet).topLeft()
    ratio = window.devicePixelRatio()

    def physical(point):
        return QPoint(round(point.x()*ratio), round(point.y()*ratio))

    def hit(hwnd, point):
        p = origin + physical(point)
        return desktop.hit(hwnd, p.x(), p.y())

    assert hit(back, blank) and hit(pet, body), "The display window changed desktop input routing"
    captured = window.grabWindow()
    assert captured.pixelColor(physical(blank)).alpha() == 0
    sample = captured.pixelColor(physical(body))
    assert sample.alpha() == 255
    expected = (0x2b6e1d, sample.red() | sample.green() << 8 | sample.blue() << 16)
    sample_points = (origin + physical(blank), origin + physical(body))
    wait_for(lambda: desktop_pixels(sample_points) == expected,
             "The hardware-rendered frame did not reach the desktop")

    actor.set_character_opacity(50)
    assert window.grabWindow() == captured, "Opacity changed the composition inside the rendered sprite"
    # GDI returns a COLORREF, with channels ordered red, green, blue.
    background, foreground = expected
    blended = tuple((((background >> shift) & 255) + ((foreground >> shift) & 255)) / 2
                    for shift in (0, 8, 16))

    def correct_opacity():
        blank_pixel, body_pixel = desktop_pixels(sample_points)
        return blank_pixel == background and all(abs(((body_pixel >> shift) & 255)-value) <= 2
                                                 for shift, value in zip((0, 8, 16), blended))

    wait_for(correct_opacity, "Windows did not blend the final sprite at half opacity")
    assert int(window.winId()) == canvas and hit(pet, body)
    actor.set_character_opacity(100)
    wait_for(lambda: desktop_pixels(sample_points) == expected, "The sprite did not return to full opacity")

    # Each visible step must move the native canvas, even while a distant
    # actor's hit image is reused. Refreshing input must not move it again.
    start = QPointF(actor.root)
    initial = window.position()
    for step in (*range(1, 14), *range(12, -1, -1)):
        actor.root = start + QPointF(step, 0)
        actor.rig.draw_mesh()
        actor.redraw(reuse_input=True)
        assert window.position() == initial + QPoint(step, 0), "GPU window accumulated walking steps"
        if step % 4:
            continue
        position = desktop.rect(canvas).topLeft()
        actor.redraw(refresh_hover_area=True)
        assert desktop.rect(canvas).topLeft() == position, "Input refresh displaced the visible sprite"
        point = position + physical(body)
        wait_for(lambda: desktop.rect(canvas) == desktop.rect(pet)
                 and desktop.hit(pet, point.x(), point.y())
                 and desktop_pixels((point,))[0] == foreground,
                 f"GPU walking pose or hit area did not follow the root at offset {step}")

    actor.mode = "hover"
    actor.hover_time = 1.2
    actor.redraw()
    media = actor.buttons[0]
    wait_for(lambda: media.isVisible() and hit(pet, media.geometry().center()),
             "The hover media button did not receive native input")
    assert window.grabWindow().pixelColor(physical(media.geometry().center())).alpha() > 100

    actions = []

    def dismiss_menu():
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            actions.extend(action.text() for action in menu.actions())
            menu.close()

    QTimer.singleShot(50, dismiss_menu)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(QApplication.closeAllWindows)
    timeout.start(1000)
    try:
        QApplication.sendEvent(actor, QContextMenuEvent(QContextMenuEvent.Mouse, body, actor.mapToGlobal(body)))
    finally:
        timeout.stop()
    expected_actions = {"送回主人身边"} if actor.owner else {"设置", "退出桌宠"}
    assert expected_actions.issubset(actions), "The real context menu did not open"

    actor.set_mouse_passthrough(True)
    wait_for(lambda: window.isVisible() and hit(back, body), "Native pass-through did not enable")
    actor.set_mouse_passthrough(False)
    wait_for(lambda: window.isVisible() and hit(int(actor.winId()), body), "Native pass-through did not disable")
    actor.hide()
    assert not window.isVisible(), "The GPU viewport stayed visible after the pet hid"
    actor.show()
    wait_for(window.isVisible, "The GPU viewport did not restore with the pet")
    assert display.draws_mesh
    actor.root = start + QPointF(3, 0)
    actor.rig.draw_mesh()
    actor.redraw(reuse_input=True)
    assert actor.pos() == initial and window.position() == initial + QPoint(3, 0)
    with patch("deskpet.desktop.quick_display.log_render_error"):
        display.use_software("simulated lost GPU surface")
    assert actor.pos() == initial + QPoint(3, 0) and not actor.rig.mesh_only
    assert not window.isVisible() and actor.input_contains(body)
    print(f"{display.backend} ({display.adapter}): {silhouette_overlap:.2%} silhouette overlap. "
          "Desktop pixels, native input, media, menu, visibility, walking and fallback passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", default="阿米娅")
    parser.add_argument("--guest", action="store_true", help="also verify the GPU visitor name label")
    parser.add_argument("--transitions", action="store_true", help="verify two pets keep their windows during input")
    parser.add_argument("--broom", action="store_true", help="verify both riders remain visible at landing")
    parser.add_argument("--departure", action="store_true", help="check screen lifetime when the last GPU visitor leaves")
    args = parser.parse_args()
    app = QApplication([])
    assert app.platformName() == "windows"
    enable_gpu_display(app)
    with tempfile.TemporaryDirectory() as temporary:
        settings = QSettings(str(Path(temporary) / "gpu.ini"), QSettings.IniFormat)
        if args.departure:
            check_departure(settings, Path(temporary))
            return
        if args.broom:
            check_broom_landing(settings, Path(temporary))
            return
        if args.transitions:
            check_transitions(settings)
            return
        with patch("pet.QSettings", return_value=settings):
            actor = Amiya(args.role, owner=args.role if args.guest else "")
        backdrop = QWidget(None, pet_window_flags())
        try:
            check(actor, backdrop)
        finally:
            actor.close()
            actor.rig.close()
            backdrop.close()


def check_departure(settings, directory):
    """Dispose the last walking GPU window while five pets share the same QScreen."""
    settings.setValue("frameRate", 90)
    settings.setValue("orbitEnabled", True)
    with patch("pet.QSettings", return_value=settings), patch("pet.QCursor.pos", return_value=QPoint(-5000, -5000)):
        home = Amiya("莫斯提马", size=100)
        desk = RoamingDesktop(home, identity_directory=directory)
        screen = home.display
        area = screen.availableGeometry()

        def add_guest(role):
            actor = Amiya(role, size=100, owner=role)
            actor.local_guest = True
            actor.desktop = desk
            desk.local_guests[actor] = float("inf")
            actor.join_after = actor.next_rest = float("inf")
            actor.show()
            return actor

        try:
            home.show()
            sitters = [home, *(add_guest(name) for name in ("刻俄柏", "霍尔海雅", "玛恩纳", "缪尔赛思"))]
            for index, actor in enumerate(sitters):
                actor.root.setX(area.left()+(index+.5)*area.width()/len(sitters))
                actor.start_rest()
            wait_for(lambda: all(p.bench and p.rest_progress == 1. for p in sitters), "Seats did not settle")
            guest = add_guest(ANGELINA)
            wait_for(lambda: guest.gpu_display.draws_mesh, "Visitor did not start GPU rendering")
            desk.end_local_visit(guest)
            edge = area.right()+1 if guest.facing > 0 else area.left()
            guest.root.setX(edge+guest.facing*(guest.edge_span()+3))
            guest.advance_crossing(.02)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            wait_for(lambda: not Shiboken.isValid(guest), "Visitor window was not destroyed")
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            assert Shiboken.isValid(screen), "Visitor destruction invalidated the shared QScreen"
            counts = [p.rendered_frame_count for p in sitters]
            wait_for(lambda: all(p.rendered_frame_count >= count+5 for p, count in zip(sitters, counts)),
                     "Seated pets stopped rendering after the visitor left")
            assert all(p.mode == "rest" and p.display is screen for p in sitters)
            home.start_rise()
            wait_for(lambda: home.mode == "walk" and home.gpu_display.draws_mesh, "Home could not resume walking")
            home.show_role_picker()
            home.role_picker.search.setText("新约能天使")
            home.role_picker.apply_button.click()
            assert home.rig.name == "新约能天使"
            print("After Angelina left, five sitters kept rendering and the home pet switched roles.")
        finally:
            desk.close()


def check_transitions(settings):
    screen = QApplication.primaryScreen()
    area = screen.availableGeometry()
    backdrop = QWidget(None, pet_window_flags() & ~Qt.WindowStaysOnTopHint)
    backdrop.setStyleSheet("background: #1d6e2b")
    backdrop.setGeometry(area)
    backdrop.show()
    with patch("pet.QSettings", return_value=settings):
        actors = [Amiya("阿米娅"), Amiya("异客", owner="Visitor")]
    desktop = Desktop()
    try:
        for index, actor in enumerate(actors):
            actor.timer.stop()
            actor.set_window_seating_enabled(False)
            actor.root = QPointF(area.left() + area.width() * (1 + 2*index) / 4,
                                 area.bottom() - 6 + actor.ground_offset())
            actor.show()
            actor.raise_()
            actor.redraw()
        wait_for(lambda: all(actor.gpu_display.backend for actor in actors), "GPU did not initialize")
        back = int(backdrop.winId())
        handles = []
        for actor in actors:
            actor.redraw()
            display = actor.gpu_display
            window = display.window
            assert display.draws_mesh and window.transientParent() == actor.windowHandle()
            wait_for(window.isExposed, "The GPU window did not become exposed")
            canvas = int(window.winId())
            handles.append(canvas)
            ratio = window.devicePixelRatio()
            frame = window.grabWindow()
            screen_origin = desktop.rect(canvas).topLeft()
            blank, body = sprite_samples(actor.frame, actor.size())
            origin = desktop.rect(int(actor.winId())).topLeft()
            blank, body = (origin + QPoint(round(p.x()*ratio), round(p.y()*ratio)) for p in (blank, body))
            assert desktop.hit(back, blank.x(), blank.y())
            assert desktop.hit(int(actor.winId()), body.x(), body.y())
            sample = frame.pixelColor(body - screen_origin)
            assert sample.alpha() >= 240, (actor.rig.name, body, screen_origin, sample.getRgb(), actor.geometry())

            def reached_desktop():
                bg, color = desktop_pixels((blank, body))
                return bg == 0x2b6e1d and all(abs((color >> shift & 255) - value) <= 2
                                              for shift, value in zip((0, 8, 16), sample.getRgb()))

            wait_for(reached_desktop, "The GPU window did not reach the Windows desktop")
        actor = actors[0]
        window = actor.gpu_display.window
        canvas = handles[0]
        assert handles[0] != handles[1]
        visibility = QSignalSpy(window.visibilityChanged)
        _, body = sprite_samples(actor.frame, actor.size())
        pointer = actor.mapToGlobal(body)
        pose = (actor.root.x(), actor.facing)
        observed = []

        def redraw_during_menu():
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                actor.update_hover(QPointF(pointer), .016)
                actor.redraw()
                above = desktop.user.GetWindow(canvas, 3)  # GW_HWNDPREV
                popup = int(menu.winId())
                while above and above != popup:
                    above = desktop.user.GetWindow(above, 3)
                observed.append((actor.mode, int(window.winId()), actor.root.x(), actor.facing,
                                 above == popup))
                menu.close()

        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(QApplication.closeAllWindows)
        QTimer.singleShot(50, redraw_during_menu)
        timeout.start(1000)
        try:
            QApplication.sendEvent(actor, QContextMenuEvent(QContextMenuEvent.Mouse, body, pointer))
        finally:
            timeout.stop()
        assert observed == [("hover", canvas, *pose, True)], observed
        before = actor.pos()
        input_handle = int(actor.winId())
        origin = desktop.rect(input_handle).topLeft()
        ratio = window.devicePixelRatio()
        grip = next(QPoint(x, y) for y in range(0, actor.height(), 4) for x in range(0, actor.width(), 4)
                    if actor.pick_grip(QPointF(x, y)) is not None
                    and desktop.hit(input_handle, origin.x()+round(x*ratio), origin.y()+round(y*ratio)))
        pointer = origin + QPoint(round(grip.x()*ratio), round(grip.y()*ratio))
        desktop.move(pointer.x(), pointer.y())
        desktop.button(True)
        wait_for(lambda: actor.mode == "held", "The native press did not pick up the actor")
        actor.redraw()
        assert actor.pos() == before, (before, actor.pos())
        assert int(window.winId()) == canvas and desktop.user.IsWindowVisible(canvas)

        lifted = actor.root.y()
        desktop.move(pointer.x(), pointer.y()-round(110*ratio))
        actor.tick()
        assert actor.root.y() < lifted-50, (lifted, actor.root.y())
        assert int(window.winId()) == canvas and desktop.user.IsWindowVisible(canvas)
        desktop.button(False)
        wait_for(lambda: actor.mode == "fall", "The native release did not drop the actor")
        for _ in range(180):
            actor.last_time -= .016
            actor.tick()
            assert int(window.winId()) == canvas and desktop.user.IsWindowVisible(canvas)
            if actor.mode == "walk":
                break
        assert actor.mode == "walk" and visibility.count() == 0, (actor.mode, visibility.count())

        away = desktop.rect(back).topLeft()+QPoint(10, 10)
        desktop.move(away.x(), away.y())
        actor.next_rest = 0.
        for visitor in actors:
            visitor.timer.start()
        wait_for(lambda: actor.mode == "rest" and actor.rest_progress == 1., "Automatic rest never settled")
        assert actor.background_layer.isVisible() and not window.isVisible()
        actor.rest_until = 0.
        wait_for(lambda: actor.mode == "walk" and not actor.skip_hover and window.isExposed(),
                 "The GPU window did not resume after automatic rest")
        origin = desktop.rect(int(actor.winId())).topLeft()
        _, body = sprite_samples(actor.frame, actor.size())
        desktop.move(origin.x()+round(body.x()*ratio), origin.y()+round(body.y()*ratio))
        wait_for(lambda: actor.mode == "hover" and actor.buttons[0].isVisible(), "Hover after rest failed")
        desktop.move(away.x(), away.y())
        wait_for(lambda: actor.mode == "walk", "Mouse departure did not release hover")
        position, frames = actor.root.x(), actor.rendered_frame_count
        wait_for(lambda: abs(actor.root.x()-position) > 5 and actor.rendered_frame_count >= frames+3,
                 "The GPU window stopped moving or presenting after hover")
        assert actor.gpu_display.draws_mesh and not actor.background_layer.isVisible()

        for actor in actors:
            actor.timer.stop()
            actor.hide()
            assert not actor.gpu_display.window.isVisible()
        print("Two pets kept their GPU windows through hover, the context menu, grab, lift and drop.")
    finally:
        desktop.button(False)
        for actor in actors:
            actor.timer.stop()
            actor.close()
            actor.rig.close()
        backdrop.close()


def check_broom_landing(settings, directory):
    with patch("pet.QSettings", return_value=settings):
        pilot = Amiya(ANGELINA)
        passenger = Amiya("阿米娅", owner="Visitor")
    actors = (pilot, passenger)
    controller = RoamingDesktop(pilot, identity_directory=directory)
    controller.local_guests[passenger] = float("inf")
    passenger.desktop = controller
    native = Desktop()
    area = pilot.display.availableGeometry()
    backdrop = QWidget(None, pet_window_flags() & ~Qt.WindowStaysOnTopHint)
    backdrop.setGeometry(area)
    backdrop.setStyleSheet("background: #1d6e2b")
    backdrop.show()
    try:
        for index, actor in enumerate(actors):
            actor.timer.stop()
            actor.root = QPointF(area.center().x()+index*120, area.bottom()-6+actor.ground_offset())
            actor.show()
            actor.raise_()
            actor.redraw()
        wait_for(lambda: all(actor.gpu_display.supports_mesh for actor in actors), "D3D11 unavailable")
        windows = [actor.gpu_display.window for actor in actors]
        handles = [int(window.winId()) for window in windows]
        visibility = [QSignalSpy(window.visibilityChanged) for window in windows]
        with (patch("deskpet.animation.actions.broom_ride.QCursor.pos", return_value=area.center()),
              patch("deskpet.animation.actions.broom_ride.left_button_pressed", return_value=False)):
            assert controller.start_broom_flight(pilot, passenger)
            flight = controller.pair_contact
            # Deliver real swap events during this accelerated flight. A tight loop
            # can otherwise trigger the two-second no-swap fallback on high DPI.
            for step in range(140):
                if not step % 8:
                    QTest.qWait(1)
                assert flight.advance(.016)
            assert flight.weight > .99
            flight.request_landing()
            for step in range(180):
                if not step % 8:
                    QTest.qWait(1)
                if not flight.advance(.016):
                    break
            else:
                raise AssertionError("Both riders should have landed within the flight's landing duration")
        before = [native.rect(handle) for handle in handles]
        roots = [QPointF(actor.root) for actor in actors]
        points, colors = [], []
        for actor, window, rect in zip(actors, windows, before):
            frame = window.grabWindow()
            _, body = sprite_samples(actor.frame, actor.size())
            ratio = window.devicePixelRatio()
            physical = QPoint(round(body.x()*ratio), round(body.y()*ratio))
            color = frame.pixelColor(physical)
            assert color.alpha() >= 240
            points.append(rect.topLeft()+physical)
            colors.append(color.red() | color.green() << 8 | color.blue() << 16)
        expected = tuple(colors)
        wait_for(lambda: desktop_pixels(points) == expected, "The two riders did not reach the desktop")

        controller.end_pair_contact(interrupted=False)
        assert [actor.root for actor in actors] == roots
        after = [native.rect(handle) for handle in handles]
        assert before == after, (before, after)
        assert all(int(window.winId()) == handle and native.user.IsWindowVisible(handle)
                   for window, handle in zip(windows, handles))
        assert all(spy.count() == 0 for spy in visibility)
        assert all(actor.mode == "walk" and not actor.passes_mouse_input and actor.gpu_display.draws_mesh
                   for actor in actors)
        assert desktop_pixels(points) == expected
        QTest.qWait(40)
        assert desktop_pixels(points) == expected
        print("Both broom riders kept their native window position and visible GPU frame when landing.")
    finally:
        controller.close()
        backdrop.close()


if __name__ == "__main__":
    main()
