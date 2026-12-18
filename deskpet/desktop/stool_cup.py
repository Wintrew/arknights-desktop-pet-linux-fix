"""A local five-lap event, separate from Logos's free-roaming stool ride."""
from time import monotonic, perf_counter

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QToolTip

from deskpet.animation.role_assets import installed_roles
from deskpet.desktop.race_hud import RaceHud
from deskpet.desktop.race_model import Race
from deskpet.desktop.race_track import RaceTrack
from deskpet.desktop.race_view import AimView, BLUE, CourseView, GOLD, RED, Rider, _offset


_THROTTLE = (Qt.Key_W, Qt.Key_D)
_BRAKE = (Qt.Key_A, Qt.Key_S)


class StoolCup(QObject):
    """One simulation clock, including when a racer crosses a monitor boundary."""

    def __init__(self, desktop):
        super().__init__(desktop)
        self.desktop = desktop
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.suspended = {}
        self.views, self.aims, self.riders = [], [], []
        self.hud = None
        self.held = set()
        self.notices = []
        self.aiming = False
        self.started = None
        self.closed = False

    def start(self):
        desk = self.desktop
        if (not desk.home.isVisible() or desk.home.file_drag_over or desk.home.portal
                or desk.home.mode in ("enter", "exit", "cross", "held")
                or desk.home.control.editor or desk.outbound_delivery
                or desk.files.sender_busy() or desk.policy_runner):
            raise RuntimeError("请先结束当前动作再发车")
        desk.home.control.stop()
        pets = [pet for pet in (desk.home, *desk.visitor_pets)
                if pet.isVisible() and pet.exit_direction is None and not pet.portal]
        roster = [(pet.rig.name, pet.rig.outfit) for pet in pets]
        # A fresh install contains two built-in operators. Fill an otherwise
        # empty grid locally, without downloading or adding permanent residents.
        if len(roster) < 3:
            for name in installed_roles():
                if name not in {entry[0] for entry in roster}:
                    roster.append((name, ""))
                if len(roster) >= 3:
                    break
        self.names = [name for name, _ in roster]
        screens = QApplication.screens()
        if desk.home.display in screens:
            screens.insert(0, screens.pop(screens.index(desk.home.display)))
        self.areas = []
        for screen in screens:
            area = screen.availableGeometry()
            if area not in self.areas:
                self.areas.append(area)
        self.track = RaceTrack([area.getRect() for area in self.areas])
        for i, (name, outfit) in enumerate(roster):
            rider = Rider(name, outfit)
            rider.age = i/(len(roster)*16)
            self.riders.append(rider)
        self.started = monotonic()
        for pet in pets:
            self.suspended[pet] = pet.timer.isActive()
            pet.timer.stop()
            pet.hide()
            if pet.edge_view:
                pet.edge_view.hide()
        for area in self.areas:
            aim = AimView(area)
            aim.clicked.connect(self.launch)
            aim.cancelled.connect(self.cancel_aim)
            aim.installEventFilter(self)
            self.aims.append(aim)
        app = QApplication.instance()
        app.applicationStateChanged.connect(self.application_state)
        app.focusWindowChanged.connect(self.focus_changed)
        app.screenAdded.connect(self.screen_changed)
        app.screenRemoved.connect(self.screen_changed)
        for screen in screens:
            screen.availableGeometryChanged.connect(self.screen_changed)
            screen.geometryChanged.connect(self.screen_changed)
        self.restart()

    def application_state(self, state):
        if not self.closed and state != Qt.ApplicationActive:
            self.held.clear()
            self.cancel_aim()

    def focus_changed(self, window):
        if not self.closed and window and self.hud and window is not self.hud.windowHandle():
            if not any(window is aim.windowHandle() for aim in self.aims):
                self.held.clear()
                self.cancel_aim()

    def screen_changed(self, *_):
        # Don't leave a mouse-catching aim window stranded on a removed screen.
        if not self.closed:
            self.close()
            QToolTip.showText(QCursor.pos(), "屏幕布局已变化，请重新开始圆凳竞赛")

    def restart(self):
        self.timer.stop()
        self.held.clear()
        self.notices.clear()
        self.cancel_aim()
        self.race = Race(self.track, self.names)
        for view in self.views:
            view.race = self.race
        if not self.views:
            for area in self.areas:
                view = CourseView(area, self.race, self.riders)
                self.views.append(view)
                view.show()
        if self.hud:
            self.hud.removeEventFilter(self)
            self.hud.hide()
            self.hud.deleteLater()
        self.hud = RaceHud(self.race)
        self.hud.takeOver.connect(self.take_over)
        self.hud.installEventFilter(self)
        self.hud.fit(self.areas[0])
        self.hud.show()
        self.focus()
        self.render(0.)
        self.last = perf_counter()
        self.timer.start(round(1000/self.desktop.frame_rate))

    def focus(self):
        self.hud.raise_()
        self.hud.activateWindow()
        self.hud.setFocus()

    def cancel_aim(self):
        self.aiming = False
        for view in self.aims:
            view.hide()

    def toggle_aim(self):
        race = self.race
        if self.aiming:
            self.cancel_aim()
        elif race.player is not None and not race.countdown:
            rider = race.racers[race.player]
            if rider.finish is None and rider.snow_cd <= 0:
                self.aiming = True
                self.update_aim()
                for view in self.aims:
                    view.show()
                    view.raise_()
        self.hud.refresh(self.aiming)

    def update_aim(self):
        pos = QCursor.pos()
        arc = self.race.trajectory(pos.x(), pos.y())
        if not arc:
            self.cancel_aim()
            return
        for view in self.aims:
            view.refresh(arc)

    def launch(self, pos):
        if self.aiming:
            self.race.throw(pos.x(), pos.y())
            self.cancel_aim()
            self.focus()

    def take_over(self, index):
        if self.race.take_over(index):
            self.cancel_aim()
            self.hud.refresh(False)

    def switch_rider(self):
        order = [i for i, racer in enumerate(self.race.racers) if racer.finish is None]
        current = self.race.player
        if order:
            self.take_over(order[(order.index(current)+1) % len(order)] if current in order else order[0])

    def eventFilter(self, watched, event):
        if self.closed:
            return False
        kind = event.type()
        if kind == QEvent.Close:
            self.close()
            return True
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        key = event.key()
        if event.isAutoRepeat():
            return True
        if kind == QEvent.KeyRelease:
            self.held.discard(key)
        elif key == Qt.Key_Escape:
            self.close()
        elif self.race.done:
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self.restart()
        elif key in _THROTTLE or key in _BRAKE:
            self.held.add(key)
        elif key == Qt.Key_Tab:
            self.switch_rider()
        elif key == Qt.Key_T:
            if self.race.player is None:
                self.switch_rider()
            else:
                self.take_over(None)
        elif key == Qt.Key_F:
            self.race.drift()
        elif key == Qt.Key_R:
            self.race.use_boost()
        elif key == Qt.Key_Q:
            self.toggle_aim()
        elif key == Qt.Key_E:
            self.race.drop_banana()
        else:
            return False
        return True

    def tick(self):
        now = perf_counter()
        dt, self.last = min(.25, now-self.last), now
        brake = not self.held.isdisjoint(_BRAKE)
        throttle = not brake and not self.held.isdisjoint(_THROTTLE)
        self.race.step(dt, accelerate=throttle, brake=brake)
        if self.race.done:
            self.timer.stop()
            self.cancel_aim()
        self.render(dt)

    def render(self, dt):
        race = self.race
        points = [self.track.sample(r.distance) for r in race.racers]
        for model, driver in zip(self.riders, race.racers):
            if driver.finish is None:
                model.advance(dt, driver.speed > 1.)
        self.notices = [(pt, text, tint, age+dt) for pt, text, tint, age in self.notices if age+dt < 1.]
        for kind, i, value in race.events:
            text, tint = {"sp": (f"SP +{int(value)}", BLUE), "hit": ("−50%", RED),
                          "boost": ("BOOST", BLUE), "finish": ("FINISH", GOLD)}[kind]
            pt = _offset(points[i], 167)
            area = self.areas[points[i].screen]
            pt.setY(max(area.top()+72, min(area.bottom()-16, pt.y())))
            pt.setX(max(area.left()+75, min(area.right()-75, pt.x())))
            # A driver can earn the last SP and fire the skill on the same tick.
            # Stack those notifications, including simultaneous hits at a bend.
            for old, _, _, age in reversed(self.notices):
                if (abs(old.x()-pt.x()) < 100 and abs(old.y()-42*age-pt.y()) < 28):
                    pt.setY(pt.y() + (30 if pt.y() < area.center().y() else -30))
            self.notices.append((pt, text, tint, 0.))
        race.events.clear()
        if race.done:
            self.notices.clear()
        for view in self.views:
            view.refresh(points, self.notices)
        if self.aiming:
            self.update_aim()
        self.hud.refresh(self.aiming)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        if self.hud:
            self.hud.removeEventFilter(self)
        for window in [self.hud, *self.aims, *self.views]:
            if window:
                window.hide()
                window.deleteLater()
        for rider in self.riders:
            rider.rig.close()
        desk = self.desktop
        desk.cup = None
        desk.cup_action.setText("圆凳竞赛")
        live = {desk.home, *desk.visitor_pets, *desk.leaving}
        now = monotonic()
        for pet, active in self.suspended.items():
            if pet not in live:
                continue
            if pet in desk.local_guests:
                desk.local_guests[pet] += now-self.started
            pet.last_time = now
            pet.show()
            pet.redraw()
            if active:
                pet.timer.start()
        self.deleteLater()
