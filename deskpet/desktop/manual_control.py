"""Keyboard control of the local pet while the shortcut guide has focus."""
import math

from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtWidgets import QApplication
from shiboken6 import Shiboken

from deskpet.animation.jump import Jump
from deskpet.animation.rig import HAND
from deskpet.animation.wheelchair import UOFFICIAL, pair_allowed, uses_seat
from deskpet.desktop import stool_race
from deskpet.desktop.control_hint import ControlHint
from deskpet.desktop.depth_guide import FAR_SCALE, DepthGuide
from deskpet.desktop.depth_order import DepthOrder
from deskpet.desktop.screen_edges import DOWN, surface_floor


SOLO = (("点头", "nod"), ("招手", "wave"), ("行礼", "bow"),
        ("后空翻", "flip"), ("坐下 / 起身", "rest"))
PAIRED = (("拖拉", "drag"), ("牵手跑", "hand_run"), ("扛上肩", "carry"),
          ("击掌", "high_five"), ("拥抱", "hug"))
_PAIR_KEYS = {op: ord(key) for key, (_, op) in zip("67890", PAIRED)}
_ACTIONS = {ord(key): op for key, (_, op) in zip("12345", SOLO)}
_ACTIONS.update({key: op for op, key in _PAIR_KEYS.items()})
# Key 6 offers a push in place of a drag when just one partner is seated.
_PAIR_KEYS["push_wheelchair"] = _PAIR_KEYS["drag"]
_STEERED_ACTIONS = {"drag", "hand_run", "carry"}
_LONG_ACTIONS = _STEERED_ACTIONS | {"push_wheelchair"}
_LEFT, _RIGHT = {Qt.Key_Left, Qt.Key_A}, {Qt.Key_Right, Qt.Key_D}
_AWAY, _NEAR = {Qt.Key_Up, Qt.Key_W}, {Qt.Key_Down, Qt.Key_S}
_MOVEMENT = _LEFT | _RIGHT | _AWAY | _NEAR
_MOVE_SPEED = 220.  # logical pixels per second


def _pair_order(action, pet, partner):
    """The controlled pet can request a push from the passenger's seat."""
    if action == "push_wheelchair" and uses_seat(pet.rig):
        return partner, pet
    return pet, partner


class ManualControl(QObject):
    """让键盘临时接管移动，动作仍由桌宠原有的帧循环推进。"""

    def __init__(self, pet):
        super().__init__(pet)
        self.active = False
        self.hint = None
        self.guide = None
        self.room = None
        self.furniture = None
        self.edit_button = self.editor = None
        self.room_pair = False
        self.order = DepthOrder()
        self.depth = 0.
        self.keys = set()
        self.taps = set()
        self.pending = None
        self.chosen_target = None
        self.target = None
        self.jump = None

    @property
    def span(self):
        if self.room:
            return self.room.camera.span
        return max(1., min(280., self.area.height()*.28))

    @property
    def room_scale(self):
        if self.room and (self.room_pair or self.parent().mode in ("walk", "hover", "gesture")):
            return self.room.camera.zoom
        return 1.

    @property
    def scale(self):
        far = self.room.camera.far_scale if self.room else FAR_SCALE
        perspective = 1.-(1.-far)*self.depth/self.span if self.depth else 1.
        return perspective*self.room_scale

    @property
    def platform_height(self):
        return self.furniture.elevation*self.furniture.unit if self.furniture else 0.

    @property
    def floor(self):
        return surface_floor(self.area, DOWN)-self.depth-self.platform_height

    @property
    def lift(self):
        return self.jump.lift(self.scale, self.floor-self.area.top()) if self.jump else 0.

    def steers(self, action):
        return self.active and action in _STEERED_ACTIONS

    def _show_guide(self, partner=None):
        base = surface_floor(self.area, DOWN)
        self.guide.present(self.area, base-self.span, base, base-self.depth)
        if self.jump:
            pet = self.parent()
            x = pet.root.x()
            width = pet.rig.standing_height*.55*self.scale
            if partner is not None:
                width += abs(partner.root.x()-x)
                x = (partner.root.x()+x)/2
            self.guide.set_shadow(x, width, self.jump.progress, self.platform_height)

    def start(self, layout=None):
        pet = self.parent()
        if (self.active or pet.owner or pet.local_guest or (pet.desktop and pet.desktop.home is not pet)
                or pet.isHidden() or pet.menu_open or pet.passes_mouse_input or pet.pointer_locked()
                or pet.exit_direction is not None or pet.file_drag_over or pet.file_press is not None):
            return False
        # The first click may have picked up and released a hand, a leg or the head.
        pet.interactionStarted.emit()
        pet.cancel_pointer_interaction()
        pet.clear_window_highlight()
        pet.leave_bench()
        pet.detach_window()
        pet.descent = pet.pin = None
        pet.waiting_for_duet = False
        pet.wall_attempt = 0
        center = pet.rig.flip_center()
        old_center = pet.basis().map(center)
        pet.surface, pet.mode, pet.grip = DOWN, "hover", HAND
        pet.velocity = QPointF()
        pet.angle = pet.spin = pet.grip_speed = pet.leg_lag = pet.leg_rate = 0.
        pet.air = pet.weight = pet.hands = pet.hover_time = pet.dance_blend = 0.
        pet.root += old_center - pet.basis().map(center)
        self.area = pet.display.availableGeometry()
        height = surface_floor(self.area, DOWN)-(pet.root.y()-pet.ground_offset())
        from deskpet.rooms import store, viewport
        problem = ""
        self.drafting = layout is not None
        try:
            self.room = viewport.open_selected(self.area, pet.devicePixelRatioF(),
                                               view_name=pet.settings.value("room/view", ""),
                                               layout=layout)
            if self.room:
                from deskpet.rooms.interaction import FurnitureControl
                self.furniture = FurnitureControl(self)
        except store.RoomError as error:
            self.room = None
            problem = str(error)
        self.depth = min(height, self.span) if height > 10 else 0.
        self.guide = DepthGuide()
        self.guide.room = self.room
        pet.destroyed.connect(self.guide.deleteLater)
        self.hint = ControlHint()
        self.hint.installEventFilter(self)
        pet.destroyed.connect(self.hint.deleteLater)
        self.active = True
        self._move(0.)
        self._show_hint()
        if problem:
            self.hint.set_status(problem)
        # Cocoa's raise also activates the application. Only the explicit
        # double-click may do this, never a resize or a change in depth.
        if QApplication.platformName() == "cocoa":
            self.hint.raise_()
        self.hint.activateWindow()
        self.hint.setFocus(Qt.OtherFocusReason)
        self._sync_target()
        self.order.sync(pet)
        return True

    def _show_hint(self):
        # Only this click-through tool accepts focus. The layered pet window
        # retains its original no-focus flags and GPU surface throughout.
        if self.furniture:
            self.furniture.update_hint()
        pet = self.parent()
        self.hint.race = (pet.desktop.stool_race if stool_race.can_lead(pet) else None)
        self.hint.present(self.area, tuple(label for label, _ in SOLO), tuple(label for label, _ in PAIRED))
        if self.room:
            if self.edit_button is None:
                from deskpet.rooms.desktop import EditButton
                self.edit_button = EditButton()
                self.edit_button.clicked.connect(self.edit_room)
                self.parent().destroyed.connect(self.edit_button.deleteLater)
            self.edit_button.present(self.area, self.room)

    def edit_room(self):
        """Transfer input to a temporary layer over this room, keeping its walk camera intact."""
        pet = self.parent()
        if not self.active or not self.room or self.editor:
            return
        if self.jump or pet.mode not in ("walk", "hover"):
            self.hint.set_status("请等动作结束后再布置家具")
            return
        self.furniture.wake()
        from deskpet.rooms import store
        from deskpet.rooms.desktop import DesktopEditor

        try:
            self.editor = DesktopEditor(self.room, self.depth/self.span)
        except store.RoomError as error:
            self.hint.set_status(str(error))
            return
        pet.destroyed.connect(self.editor.deleteLater)
        self.keys.clear()
        self.taps.clear()
        self.pending = None
        self._set_target(None)
        self.edit_button.hide()
        self.hint.hide()
        self.room = self.guide.room = self.editor.view
        self.editor.changed.connect(self._preview_room)
        self.editor.finished.connect(self._finish_edit)
        self.editor.arrange(self.area, surface_floor(self.area, DOWN))
        self.editor.show()
        self.order.sync(pet)
        self.editor.activateWindow()
        self.editor.setFocus(Qt.OtherFocusReason)

    def _preview_room(self):
        if not self.active or not self.editor:
            return
        self.depth = self.editor.fraction*self.span
        self._show_guide()
        self.guide.update()
        pet = self.parent()
        x = self.room.camera.actor_x(self.editor.fraction)
        pet.root = QPointF(x, self.floor+pet.ground_offset())
        pet.redraw()

    def _finish_edit(self, applied):
        editor = self.editor
        if not editor:
            return
        editor.hide()
        editor.deleteLater()
        self.editor = None
        pet = self.parent()
        self.area = pet.display.availableGeometry()
        self.room = self.guide.room = editor.original
        self.room.camera.resize(self.area)
        self.depth = editor.fraction*self.span
        if not self.active:
            # An external stop can interrupt an edit with the operator panned
            # off screen. Reproject from the walk camera without reopening UI.
            x = self.room.camera.follow(pet.root.x(), 0., editor.fraction, 0.)
            pet.root = QPointF(x, self.floor+pet.ground_offset())
            return
        if applied:
            from deskpet.rooms import store
            try:
                store.select(self.room.layout)
            except store.RoomError as error:
                self.hint.set_status(str(error))
            self.drafting = False
        elif self.drafting:
            self._revert_draft()
            return
        self.furniture.fit()
        if applied:
            self.furniture.refresh()
        self._move(0.)
        self.guide.update()
        self._show_hint()
        self.hint.set_status("已应用当前布置" if applied else "已取消桌面修改")
        self.hint.activateWindow()
        self.hint.setFocus(Qt.OtherFocusReason)
        self._sync_target()
        self.order.sync(self.parent())

    def _revert_draft(self):
        """取消直接布置时回到进入布置前选中的宿舍。"""
        from deskpet.rooms import store, viewport
        from deskpet.rooms.interaction import FurnitureControl
        self.drafting = False
        layout = store.selected()
        if layout is None:
            self.stop()
            return
        pet = self.parent()
        self.room = viewport.open_selected(self.area, pet.devicePixelRatioF(),
                                           view_name=pet.settings.value("room/view", ""),
                                           layout=layout)
        self.guide.room = self.room
        if self.room:
            self.room.camera.resize(self.area)
            self.furniture = FurnitureControl(self)
        else:
            self.furniture = None
        height = surface_floor(self.area, DOWN)-(pet.root.y()-pet.ground_offset())
        self.depth = min(height, self.span) if height > 10 else 0.
        self._move(0.)
        self.guide.update()
        self._show_hint()
        self.hint.set_status("已取消桌面修改")
        self.hint.activateWindow()
        self.hint.setFocus(Qt.OtherFocusReason)
        self._sync_target()
        self.order.sync(pet)

    def _set_target(self, target, op=None, *, out_of_range=False):
        """提示和头顶箭头共用一个对象，只在对象改变时重绘干员。"""
        if target is not self.target:
            old, self.target = self.target, target
            for guest, marked in ((old, False), (target, True)):
                # A departing guest may have been deleted between two frames.
                if guest is not None and Shiboken.isValid(guest):
                    guest.control_target = marked
                    if guest.isVisible():
                        guest.redraw()
        self.hint.set_target(target.rig.name if target else "", _PAIR_KEYS.get(op),
                             out_of_range=out_of_range,
                             seated=uses_seat(self.parent().rig),
                             target_seated=target is not None and uses_seat(target.rig),
                             fixed_chair=self.parent().rig.name == UOFFICIAL or bool(self.parent().rig.stool)
                             or (target is not None and (target.rig.name == UOFFICIAL or bool(target.rig.stool))))

    def _cycle_target(self, reverse):
        pet = self.parent()
        desk = pet.desktop
        if self.pending or (desk and desk.pair_contact and pet in desk.pair_contact.pets):
            self.hint.set_status("请等当前动作结束")
            return
        candidates = list(desk.contact_candidates(pet)) if desk else []
        if not candidates:
            self.chosen_target = None
            self._set_target(None)
            self.hint.set_status("同屏暂无空闲干员")
            return
        if self.target in candidates:
            index = candidates.index(self.target) + (-1 if reverse else 1)
        else:
            index = -1 if reverse else 0
        self.chosen_target = candidates[index % len(candidates)]
        self.hint.set_status("")
        self._sync_target()

    def _sync_target(self):
        pet = self.parent()
        desk = pet.desktop
        pair = desk.pair_contact if desk else None
        if self.pending:
            op, partner = self.pending
            self._set_target(partner, op)
        elif pair and pet in pair.pets:
            self._set_target(pair.passenger if pair.actor is pet else pair.actor, pair.action)
        elif self.chosen_target is not None and desk and self.chosen_target in desk.contact_candidates(pet):
            # Keep the selection while walking, jumping or playing a solo action.
            self._set_target(self.chosen_target, out_of_range=not desk.in_contact_range(pet, self.chosen_target))
        else:
            self.chosen_target = None
            self._set_target(desk.nearby_contact_partner(pet, allow_approach=True) if desk else None)

    def stop(self):
        if not self.active:
            return
        self.active = False
        if self.editor:
            self._finish_edit(False)
        elevated = self.depth > 1. or self.lift > 0. or self.platform_height > 0.
        if self.edit_button:
            self.edit_button.hide()
            self.edit_button.deleteLater()
            self.edit_button = None
        had_room = self.room is not None
        if self.furniture:
            self.furniture.close()
            self.furniture = None
        self.room = None
        self.depth = 0.
        self.order.clear()
        self.keys.clear()
        self.taps.clear()
        self.pending = None
        self.chosen_target = None
        self._set_target(None)
        self.guide.hide()
        self.guide.deleteLater()
        self.guide = None
        self.hint.hide()
        self.hint.deleteLater()
        self.hint = None
        pet = self.parent()
        if pet.desktop and pet.mode in ("pair", "gesture"):
            pet.desktop.interrupt_actions(pet)
        self.jump = None
        if pet.mode == "rest":
            pet.start_rise()
        pet.skip_hover = True
        if pet.surface != pet.gravity_direction:
            pet.fall_toward_gravity()
        elif pet.mode in ("walk", "hover"):
            if elevated:
                pet.rig.walk(False)
                pet.begin_fall()
            else:
                pet.mode = "walk"
                pet.rig.walk(True)
                if had_room:
                    pet.root.setY(self.floor+pet.ground_offset())
                    pet.redraw()

    def eventFilter(self, watched, event):
        if not self.active or self.editor is not None or watched is not self.hint:
            return False
        kind = event.type()
        if kind == QEvent.WindowDeactivate:
            # Some window managers activate a newly shown pet or bench layer
            # despite its no-focus flag. Only reclaim focus from our own overlays.
            window = QApplication.focusWindow()
            if (QApplication.platformName() != "cocoa"
                    and window and window.flags() & Qt.WindowDoesNotAcceptFocus
                    and QApplication.applicationState() == Qt.ApplicationActive):
                self.hint.activateWindow()
                return False
            self.stop()
        elif kind == QEvent.Hide:
            self.stop()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        pet = self.parent()
        key = Qt.Key_Tab if event.key() == Qt.Key_Backtab else event.key()
        if (key in (Qt.Key_G, Qt.Key_R) and not event.modifiers() and stool_race.can_lead(pet)
                and (key == Qt.Key_G or pet.desktop.stool_race or key in self.keys)):
            if event.isAutoRepeat():
                return True
            if kind == QEvent.KeyRelease:
                self.keys.discard(key)
            else:
                self.keys.add(key)
                if key == Qt.Key_G:
                    self.hint.set_status(stool_race.toggle(pet))
                    self._show_hint()
                    self._sync_target()
                else:
                    stool_race.reverse(pet)
            self.hint.set_pressed(self.keys)
            return True
        if self.furniture and key in (Qt.Key_E, Qt.Key_F, Qt.Key_P) and not event.modifiers():
            if event.isAutoRepeat():
                return True
            if kind == QEvent.KeyRelease:
                self.keys.discard(key)
            elif key == Qt.Key_E:
                self.edit_room()
            elif key == Qt.Key_F:
                self.furniture.toggle()
            elif self.jump or self.parent().mode not in ("walk", "hover") or self.pending:
                self.hint.set_status("请等当前动作结束后再切换视角")
            else:
                self.furniture.cycle()
                if self.furniture.pose:
                    self.furniture.rest(0.)
                else:
                    self._move(0.)
                self._show_hint()
            if self.editor is None:
                if kind == QEvent.KeyPress:
                    self.keys.add(key)
                self.hint.set_pressed(self.keys)
            return True
        if key not in _MOVEMENT and key not in _ACTIONS and key not in (Qt.Key_Escape, Qt.Key_Space, Qt.Key_Tab):
            return False
        modified = event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
        if modified and key not in self.keys:
            return False
        if event.isAutoRepeat():
            return True
        if kind == QEvent.KeyRelease:
            self.keys.discard(key)
        elif key == Qt.Key_Escape:
            self.stop()
            return True
        elif (key == Qt.Key_5 and key not in self.keys and self.furniture
              and self.furniture.try_sit()):
            self.keys.add(key)
        elif key not in self.keys:
            self.keys.add(key)
            if self.furniture and self.furniture.pose and key != Qt.Key_Tab:
                self.furniture.wake()
            if key == Qt.Key_Tab:
                self._cycle_target(event.key() == Qt.Key_Backtab or bool(event.modifiers() & Qt.ShiftModifier))
            elif key == Qt.Key_Space:
                self._start_jump()
            elif key in _MOVEMENT:
                pet = self.parent()
                if self.pending:
                    self.pending = None
                    self.hint.set_status("")
                    self._sync_target()
                if pet.mode == "rest":
                    pet.start_rise()
                # A quick tap can begin and end between two animation frames.
                if pet.mode in ("walk", "hover", "rise") or (
                        pet.mode == "pair" and pet.desktop.pair_contact.manual is self):
                    self.taps.add(key)
            else:
                if not self._stop_long_action():
                    self._action(_ACTIONS[key])
                if self.active:
                    self._sync_target()
        if self.active:
            self.hint.set_pressed(self.keys)
        return True

    def _start_jump(self):
        if self.jump:
            return
        if self.furniture and self.furniture.velocity:
            self.hint.set_status("等站稳后再跳")
            return
        pet = self.parent()
        pair = pet.desktop.pair_contact if pet.mode == "pair" else None
        if uses_seat(pet.rig) or (pair and pair.action == "push_wheelchair"):
            self.hint.set_status("按 G 结束滑行后再跳跃" if pet.rig.stool else
                                 "电竞椅无法跳跃" if pet.rig.name == UOFFICIAL else "轮椅无法跳跃")
            return
        if pair and pair.manual is self and pair.can_jump:
            partner = pair.passenger
        elif pet.mode in ("walk", "hover") and not self.pending:
            partner = None
        else:
            self.hint.set_status("等站稳后再跳")
            return
        self.hint.set_status("")
        self.jump = Jump(pet, partner)
        if self.furniture and partner is None:
            from deskpet.rooms.interaction import JUMP_HEIGHT
            self.jump.height = JUMP_HEIGHT*self.furniture.unit/self.scale

    def _stop_long_action(self):
        """新按下的数字键仅用于停止当前长动作，包括走向搭档的阶段。"""
        pet = self.parent()
        pair = pet.desktop.pair_contact if pet.desktop else None
        if self.pending and self.pending[0] in _LONG_ACTIONS:
            self.pending = None
        elif pair and pet in pair.pets and pair.action in _LONG_ACTIONS:
            pet.desktop.interrupt_actions(pet)
        else:
            return False
        self.taps.clear()
        self.hint.set_status("")
        return True

    def _action(self, op, partner=None):
        pet = self.parent()
        desk = pet.desktop
        if self.jump:
            self.hint.set_status("落地后再做动作")
            return
        seated = uses_seat(pet.rig)
        if seated and op in ("rest", "flip"):
            self.hint.set_status("请先按 G 结束滑行" if pet.rig.stool else
                                 "坐电竞椅时无法做这个动作" if pet.rig.name == UOFFICIAL else "坐轮椅时无法做这个动作")
            return
        if op == "rest" and pet.mode == "rest":
            pet.start_rise()
            return
        if pet.mode not in ("walk", "hover") or self.pending:
            self.hint.set_status("请等当前动作结束")
            return
        self.hint.set_status("")
        actor, target = pet, partner
        if op in _PAIR_KEYS:
            if pet.rig.carrying:
                self.hint.set_status("请先放下手中的文件")
                return
            choosing = partner is None
            if choosing:
                partner = self.chosen_target
            partner = desk.nearby_contact_partner(pet, partner, allow_approach=True) if desk else None
            if partner is None:
                if self.chosen_target is None:
                    self.hint.set_status("请靠近同屏空闲的干员")
                elif not desk or self.chosen_target not in desk.contact_candidates(pet):
                    self.hint.set_status("搭档已离开或正在忙")
                elif desk.in_contact_range(pet, self.chosen_target):
                    self.hint.set_status("当前暂时无法互动")
                return
            # Resolve the key once. A change of seat during approach must
            # cancel the request instead of silently turning it into a drag.
            if choosing and op == "drag" and seated != uses_seat(partner.rig):
                op = "push_wheelchair"
            actor, target = _pair_order(op, pet, partner)
            if not pair_allowed(op, actor, target):
                self.hint.set_status("电竞椅不支持这个动作" if UOFFICIAL in (actor.rig.name, target.rig.name) else "当前轮椅状态无法做这个动作")
                return
        # Only the controlled pet leaves the desktop plane. Walk back before
        # handing over to the existing contact, bench or flip choreography.
        if (self.depth or self.platform_height) and (partner or op in ("rest", "flip")):
            self.pending = (op, partner)
            self.hint.set_status("正在靠近搭档" if partner else "正在走回前景")
            return
        if op == "rest":
            pet.start_rest()
            started = pet.mode == "rest"
        elif op == "flip":
            pet.start_flip()
            started = pet.mode == "flip"
        elif partner:
            started = desk.run_policy({"op": op, "target": "partner"}, actor, target)
        else:
            started = desk and desk.run_policy({"op": op}, pet)
            if started:
                desk.gesture_action.floor = self.floor
        if not started:
            self.hint.set_status("当前站位或状态无法执行")

    def advance(self, dt):
        """返回真表示已处理本帧，否则继续推进正在播放的动作。"""
        pet = self.parent()
        if self.jump and not self.jump.advance(dt):
            self.jump = None
            self.guide.set_shadow(None)
            self.hint.set_status("")
        area = pet.display.availableGeometry()
        if self.editor:
            if pet.mode not in ("hover", "walk"):
                self.stop()
                return False
            if area != self.area:
                self.area = area
                self.editor.arrange(area, surface_floor(area, DOWN))
            pet.rig.walk(False)
            pet.rig.step(dt, pet.side, 0., 0., face=pet.reaction(dt)[1], walk_broom=True)
            pet.root.setY(self.floor+pet.ground_offset())
            pet.redraw()
            self.order.sync(pet)
            return True
        if area != self.area:
            fraction = self.depth/self.span
            self.area = area
            if self.room:
                self.room.camera.resize(area)
                self.furniture.fit()
            self.depth = fraction*self.span
            self._show_guide()
            self._show_hint()
        if self.furniture and self.furniture.pose:
            self.furniture.rest(dt)
            self._sync_target()
            self.order.sync(pet)
            return True
        if pet.mode in ("gesture", "pair", "flip", "rest", "rise"):
            if self.furniture:
                self.furniture.update_hint()
            self._sync_target()
            # RoamingDesktop syncs both partners after their new pose is drawn.
            if pet.mode != "pair":
                self.order.sync(pet)
            return False
        if pet.mode not in ("walk", "hover"):
            self.stop()
            return False
        if pet.mode == "walk":
            # Finishing a pair, flip or rise hands movement back on the floor.
            pet.mode = "hover"
            self.depth = 0.
            if self.room:
                self.room.camera.u = None
        if self.pending:
            op, partner = self.pending
            if partner and pet.desktop.nearby_contact_partner(pet, partner, allow_approach=True) is None:
                self.pending = None
                self.hint.set_status("搭档已离开或正在忙")
            elif partner and not pair_allowed(op, *_pair_order(op, pet, partner)):
                self.pending = None
                self.hint.set_status("轮椅状态已改变，已取消互动")
        self._move(dt)
        self.order.sync(pet)
        if self.pending and not self.depth and not self.platform_height:
            op, partner = self.pending
            self.pending = None
            self._action(op, partner)
        self._sync_target()
        return True

    def _step(self, dt, speed=_MOVE_SPEED, companion=0.):
        """单人和双人共用方向、斜向限速和透视投影，返回屏幕上的实际步长。"""
        pet = self.parent()
        keys = self.keys | self.taps
        if self.room:
            fraction = self.depth/self.span
            self.room.camera.advance(dt, bool(keys & _MOVEMENT or self.pending))
            self.depth = fraction*self.span
        self.taps.clear()
        dx = bool(keys & _RIGHT) - bool(keys & _LEFT)
        dz = bool(keys & _AWAY) - bool(keys & _NEAR)
        if pet is not None and pet.rig.stool and not self.pending and pet.mode in ("walk", "hover"):
            dx, dz = pet.rig.stool.steer(dx, dz, dt)
        if self.pending:
            # The pair action handles the final horizontal approach at equal depth.
            dx, dz = 0, -1
            partner = self.pending[1]
            if partner and abs(partner.root.x()-pet.root.x()) > pet.rig.standing_height:
                dx = 1 if partner.root.x() > pet.root.x() else -1
        if (dz > 0 and self.depth >= self.span) or (dz < 0 and self.depth <= 0.):
            dz = 0
        if self.furniture:
            return self.furniture.step(dt, dx, dz, speed/_MOVE_SPEED, companion)
        # Use the same projected speed on both axes. Average the scale over
        # this step so equal walks away and back return to the same position.
        travel = speed*dt / max(1., math.hypot(dx, dz))
        travel *= self.scale / (1.+dz*(1.-FAR_SCALE)*self.room_scale*travel/(2.*self.span))
        previous = self.depth
        self.depth = min(self.span, max(0., self.depth+dz*travel))
        if self.depth < .01:
            self.depth = 0.
        return dx*travel, self.depth-previous

    def move_pair(self, pair, dt, left_margin, right_margin):
        """以受控干员为基准平移两人，接触动作继续约束各自的骨骼。"""
        actor, passenger = pair.pets
        previous_scale = self.scale
        if self.room and not self.room_pair:
            # Approach is staged on the desktop. Once contact is complete the
            # two operators share the same depth, zoom and foreground mask.
            self.room_pair = passenger.control.room_pair = True
            passenger.control.room = self.room
            self.room.camera.u = None
        companion = 0.
        if self.furniture and pair.action != "carry":
            companion = (passenger.root.x()-actor.root.x())/self.furniture.unit
        dx, dz = self._step(dt, companion=companion)
        scale = self.scale
        left = self.area.left()+left_margin*scale
        right = self.area.right()-right_margin*scale
        x = actor.root.x()+dx
        if self.room:
            camera = self.room.camera
            x = camera.follow(actor.root.x(), dx, self.depth/self.span, max(left_margin, right_margin)*scale)
        x = min(right, max(left, x))
        # Scaling back up near an edge can nudge the pair sideways. That
        # correction must not turn the two pets when walking only in depth.
        moved = self.room.camera.travel if self.room else x-actor.root.x()
        dx = moved if dx*moved > 0. else 0.
        pivot = QPointF(actor.root.x(), pair.floor)
        pair.floor = self.floor-self.lift
        passenger.control.area = self.area
        passenger.control.depth = self.depth
        # Reproject the formation around the actor's feet as depth changes.
        for pet in pair.pets:
            pet.root = QPointF(x, pair.floor)+(pet.root-pivot)*(scale/previous_scale)
        self._show_guide(passenger)
        if (previous_scale == 1.) != (scale == 1.):
            self.order.sync(actor)
        return dx, dz

    def _move(self, dt):
        pet = self.parent()
        rig = pet.rig
        area = self.area
        seated = uses_seat(rig)
        speed = min(_MOVE_SPEED, rig.walk_speed) if seated else _MOVE_SPEED
        if rig.stool:
            speed = _MOVE_SPEED*1.65
        sprint = None if seated else pet.sprint
        if sprint:
            # The sprint lean belongs to the running pose only. Stop leaning
            # on a jump, a released key, or the frame the ten seconds expire.
            pet.angle = 0.
            if sprint.active() and not (self.jump or self.pending or rig.carrying):
                speed *= sprint.factor
            else:
                sprint = None
        dx, dz = self._step(dt, speed)
        if dx:
            pet.facing = 1 if dx > 0 else -1
        moving = bool(dx or dz) and self.jump is None
        if rig.stool:
            rig.stool.turn(pet.facing, dt, moving)
        rig.walk(moving)
        face = pet.reaction(dt)[1]
        pose = self.jump.pose(rig) if self.jump else None
        rate = 1.8 if moving and not seated else 1.
        running = moving and sprint is not None
        rig.step(dt*rate, pet.side, 0., 0., face=face, flip=pose, walk_broom=True, redraw=not running)
        if running:
            sprint.pose(pet, math.hypot(dx, dz), self.floor, self.scale)
            rig.draw()
        bounds = pet.basis().mapRect(rig.paint_rect())
        margin = min(area.width()/2, rig.standing_height*.75*self.scale)
        left = area.left()+min(margin, -bounds.left())
        right = area.right()-min(margin, bounds.right())
        if running:
            offset = pet.root.y()-self.floor
        else:
            offset = self.jump.offset(pet) if self.jump else pet.ground_offset()
        start = pet.root.x()
        x = start+dx
        if self.room:
            margin = max(left-area.left(), area.right()+1-right)
            x = self.room.camera.follow(pet.root.x(), dx, self.depth/self.span, margin)
            self.furniture.land(dt)
            x = self.furniture.settle(x, margin)
            self.furniture.update_hint()
            if self.jump:
                offset = self.jump.offset(pet)
        pet.root = QPointF(min(right, max(left, x)), self.floor+offset-self.lift)
        if running and dx:
            sprint.pass_by(pet, start)
        self._show_guide()
        pet.redraw()
