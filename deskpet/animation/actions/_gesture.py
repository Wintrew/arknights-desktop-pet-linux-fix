"""Frame and interruption handling shared by standing gestures."""
from abc import abstractmethod
from functools import partial

from deskpet.animation.actions._base import PolicyAction
from deskpet.desktop.screen_edges import DOWN, WALK_DIRECTION, grounded_point, project, surface_floor


def _can_animate(pet):
    """判断角色当前是否可切换到单人手势。"""
    return (pet.isVisible() and pet.portal is None and pet.descent is None and pet.window_seat is None
            and not (pet.menu_open or pet.file_drag_over or pet.file_press is not None))


def _target_available(actor, target):
    """判断手势的目标是否可用，或该手势是否无需目标。"""
    return target is None or (target is not actor and target.display == actor.display and target.isVisible())


class GestureAction(PolicyAction):
    """管理单人手势的基准姿势和收势，由子类在 pose 中修正局部骨骼。"""

    @classmethod
    def prepare(cls, desktop, node, actor, target):
        """校验参与角色并返回启动手势的回调，条件不满足时返回 None。"""
        if not desktop.gesture_available(actor, cls.action, target):
            return None
        return partial(desktop._begin_gesture, cls, actor, node["duration_s"], node["intensity"], target)

    @classmethod
    def can_start(cls, actor, target=None) -> bool:
        """判断发起者和可选目标是否满足手势的启动条件。"""
        standing = actor.mode in ("walk", "hover") or (actor.mode == "exit" and actor.visible_departure())
        return standing and _can_animate(actor) and _target_available(actor, target)

    def __init__(self, actor, *, duration: float, intensity: float, target=None):
        """记录手势参数和进入手势前的角色状态。

        actor 是执行者，duration 以秒计，intensity 为零到一的幅度权重。
        target 可选，指定时用其位置确定执行者的初始朝向。
        """
        self.actor, self.target = actor, target
        self.duration, self.intensity = duration, intensity
        self.rig = actor.rig
        self.screen = actor.display
        self.area = self.screen.availableGeometry()
        self.surface = getattr(actor, "surface", DOWN)
        self.floor = surface_floor(self.area, self.surface)
        self.size = actor.size_percent
        self.mode, self.facing = actor.mode, actor.facing
        self.walk_phase = self.rig.walk_phase()
        self.carrying = self.rig.carrying
        self.carry_side = self.rig.carry_side
        self.clipboard_dropped = self.rig.clipboard_dropped
        self.elapsed = 0.
        if target is not None:
            dx = project(target.root-actor.root, WALK_DIRECTION[self.surface])
            if abs(dx) > 1.:
                actor.facing = 1 if dx > 0 else -1
        self.rig.walk(False)

    def still_available(self) -> bool:
        """检查动作进行期间角色、屏幕和目标是否仍满足约束。"""
        pet = self.actor
        return (pet.mode == "gesture" and _can_animate(pet) and pet.display == self.screen
                and pet.rig is self.rig and pet.size_percent == self.size
                and self.screen.availableGeometry() == self.area
                and self.rig.carrying == self.carrying
                and (not self.carrying or self.rig.carry_side == self.carry_side)
                and self.rig.clipboard_dropped == self.clipboard_dropped
                and _target_available(pet, self.target))

    def _step_base(self, dt):
        """推进站立基准姿态，留待手势叠加后统一绘制。"""
        pet = self.actor
        if self.rig.stool:
            self.rig.stool.face_target(pet.facing)
        impact, face = pet.reaction(dt)
        self.rig.step(dt, pet.side, 0., pet.angle*pet.facing, impact=impact, face=face, redraw=False)
        self.align_feet()

    def align_feet(self):
        pet = self.actor
        pet.root = grounded_point(pet.root, self.surface, self.floor, pet.ground_offset())

    @abstractmethod
    def pose(self):
        """将子类的手势叠加到当前基准姿态上，供后续绘制使用。"""

    def advance(self, dt: float) -> bool:
        """按 dt 秒推进手势并绘制姿态，返回动作是否还在进行。"""
        self.elapsed = min(self.duration, self.elapsed+dt)
        self._step_base(dt)
        if self.elapsed < self.duration:
            self.pose()
            # Finish the last frame synchronously before release restores walking.
            timer = getattr(self.actor, "timer", None)
            if self.action in ("wave", "nod") and timer is not None:
                timer.render(self.rig.draw, self.actor.redraw)
                return True
        self.rig.draw()
        self.actor.redraw()
        return self.elapsed < self.duration

    def release(self, *, interrupted=False, preserve_pose=False):
        """结束手势并恢复原有模式和步态。

        interrupted 标记中断，preserve_pose 为真时把当前姿态留给鼠标交互。
        """
        pet = self.actor
        if pet.mode != "gesture":
            return
        if not preserve_pose:
            pet.facing = self.facing
            if interrupted and pet.rig is self.rig and pet.display == self.screen and pet.isVisible():
                self._step_base(0.)
                self.rig.draw()
        pet.mode = self.mode
        walking = self.mode in ("walk", "exit") and not (pet.local_guest and pet.rig.carrying)
        pet.rig.walk(walking)
        if walking and pet.rig is self.rig:
            pet.rig.set_walk_phase(self.walk_phase)
        if not preserve_pose and pet.isVisible():
            pet.redraw()
