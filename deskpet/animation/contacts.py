"""Resolve contact targets in Qt's logical desktop coordinates."""
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPointF

from deskpet.animation.rig import CHEST, LEG


def free_hands(rig):
    """返回能参与新接触的手，避开已占用的手和模型未提供的手。"""
    sides = rig.profile.hand_sides
    if rig.carrying:
        occupied = rig.carry_side
    elif not rig.clipboard_dropped and not rig.clipboard_image.isNull():
        # The authored clipboard is attached to the forward arm.
        occupied = max(sides, key=lambda side: rig.shoulder(side).x())
    else:
        return sides
    return tuple(side for side in sides if side != occupied)


def world_anchor(pet, kind, side=0):
    """返回 pet 的指定锚点在全局桌面上的逻辑像素坐标。

    kind 可用 hand、shoulder、hip、chest 或 leg。
    side 选择手、肩或腿的骨骼侧别，未知 kind 会抛出 ValueError。
    """
    rig = pet.rig
    if kind == "hand":
        local = rig.palm(side)
    elif kind == "shoulder":
        local = rig.shoulder(side)
    elif kind == "hip":
        local = rig.hip()
    elif kind in ("chest", "leg"):
        local = rig.grip_point(CHEST if kind == "chest" else LEG, side)
    else:
        raise ValueError(f"Unknown contact anchor: {kind}")
    return pet.root + pet.basis().map(local)


def reach_hand(pet, side, target, weight=1., *, redraw=True, elbow_down=False):
    """让 pet 的 side 一侧手臂伸向全局桌面 target。

    target 使用 Qt 逻辑像素，weight 控制 IK 混合幅度，redraw 控制立即绘制。
    elbow_down 让横向接触的肘部朝下弯，避免宽袖遮住搭档的脸。
    返回当前掌心到 target 的曼哈顿距离，单位为逻辑像素。
    """
    inverse, _ = pet.basis().inverted()
    pet.rig.aim_hand(side, inverse.map(target-pet.root), weight, redraw=redraw, elbow_down=elbow_down)
    return (world_anchor(pet, "hand", side)-target).manhattanLength()


@dataclass(frozen=True)
class Attachment:
    """用两个桌面锚点保持跟随者与驱动者的平移约束。

    driver 和 follower_anchor 逐帧返回各自的全局锚点。
    translate 将求得的位移应用到角色或物件。
    """

    driver: Callable[[], QPointF]
    follower_anchor: Callable[[], QPointF]
    translate: Callable[[QPointF], None]

    def solve(self, weight=1.):
        """按 weight 缩放两锚点间的位移，应用到跟随者后返回该位移。"""
        delta = (self.driver()-self.follower_anchor())*weight
        self.translate(delta)
        return delta
