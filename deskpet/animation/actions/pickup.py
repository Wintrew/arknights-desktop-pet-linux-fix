"""Approach, grasp and lift a fallen file packet or clipboard."""
from functools import partial
import math

from deskpet.animation.actions._base import PolicyAction, ease
from deskpet.animation.contacts import reach_hand, world_anchor
from deskpet.animation.policy import ActionReceipt
from deskpet.desktop.displays import display_distance


PICKUP_REACH = .24
PICKUP_ARM_REACH = .11
PICKUP_LIFT = .26


class PickupReceipt(ActionReceipt):
    """根据同一件掉落物的实际拾起状态给策略返回结果。"""

    def __init__(self, courier, actor, packet):
        """绑定文件管理器 courier、执行角色 actor 和待拾起的 packet。"""
        super().__init__(packet, actor=actor)
        self.courier = courier

    def current_status(self):
        """根据待拾取文件与角色手中的文件判断动作完成、运行或中断状态。"""
        # The same packet can disappear through pickup or through cancellation.
        if self.status == "running" and self.action is not self.courier.fallen_packets.get(self.actor):
            self.status = "completed" if self.action.picked_up else "interrupted"
        return self.status


class Pickup(PolicyAction):
    """接入文件管理器的拾取帧循环，向策略提供真实的拾取回执。"""

    action = "pickup"

    @classmethod
    def prepare(cls, desktop, node, actor, target):
        """确认可拾取的地面文件并返回启动拾取的操作。"""
        courier = desktop.files
        packet = courier.fallen_packets.get(actor)
        if actor.mode != "walk" or packet is None:
            return None
        return partial(PickupReceipt, courier, actor, packet)

    @staticmethod
    def advance(courier, pet, dt, area):
        """推进走近、伸手和拾取，返回本帧是否已接管角色。

        courier 查找 pet 对应的掉落物，dt 为秒数，area 为屏幕工作区。
        """
        packet = courier.fallen_packets.get(pet)
        if packet is None:
            return False
        if pet.menu_open or pet.file_drag_over:
            packet.interrupt()
            return False
        if any(item.pet is pet and item.shelf.dragging for item in courier.parcels):
            packet.interrupt()
            return True
        if packet.reach_time and packet.reach_rig is not pet.rig:
            packet.interrupt()
        if packet.display != pet.display:
            packet.interrupt()
            hops = display_distance(pet.display, packet.display)
            if hops is None or hops == 0:
                courier.clear_fallen_packet(pet)
                courier.update_hand(pet)
                return False
            pet.facing = 1 if hops > 0 else -1
            pet.walk_across_displays(area, pet.rig.walk_speed*dt)
        elif packet.attachment:
            packet.lift_time += dt
        elif packet.reach_time:
            packet.reach_time += dt
        else:
            distance = packet.grip_position().x() - pet.root.x()
            approach = .25*pet.rig.standing_height
            if abs(distance) > approach+.1:
                pet.facing = 1 if distance > 0 else -1
                pet.root.setX(pet.root.x() + pet.facing*min(abs(distance)-approach, pet.rig.walk_speed*dt))
            elif packet.on_floor:
                pet.facing = 1 if distance > 0 else -1
                if packet.side not in pet.rig.profile.hand_sides:
                    packet.side = pet.rig.profile.hand_sides[0]
                packet.reach_rig = pet.rig
                packet.reach_time = dt
        _step_pickup(courier, pet, packet, dt, area.bottom()-6)
        return True


def _step_pickup(courier, pet, packet, dt, floor):
    """逐帧下蹲、伸手并抬起文件，完成后回到持文件状态。"""
    bending = packet.reach_time > 0.
    bend = ease(min(1., packet.reach_time/PICKUP_REACH))
    lift = ease(min(1., packet.lift_time/PICKUP_LIFT))
    dip = bend*(1.-lift)
    if bending:
        pet.angle = math.radians(65.*dip)*pet.facing
    pet.rig.walk(not bending)
    face = pet.face_override if pet.face_override is not None else 0
    pet.rig.step(dt, pet.side, 0., 0., face=face,
                 flip=(80.*dip, 0., 0., 27., 18., .85*dip) if dip else None, redraw=False)
    if dip:
        pet.rig.crouch(.40*pet.rig.standing_height*dip, redraw=False)
        # Keep the head above the desktop as the shoulders dip toward the packet.
        pet.rig.rotate_joint("head", -75.*dip, redraw=False)
    if bending:
        pet.root.setY(floor+pet.rig.support(pet.angle*pet.facing)[2])
    if packet.attachment:
        if lift < 1.:
            palm = world_anchor(pet, "hand", packet.side)
            raised = world_anchor(pet, "shoulder", packet.side) + packet.reach_offset
            reach_hand(pet, packet.side, raised*(1.-lift)+palm*lift, redraw=False)
        packet.follow_hand(pet, lift)
    elif bending:
        target = packet.grip_position()
        arm = ease(min(1., packet.reach_time/PICKUP_ARM_REACH))
        error = reach_hand(pet, packet.side, target, arm, redraw=False)
        if error <= .5:
            packet.start_lift(pet)
        elif bend == 1.:
            _adjust_pickup_distance(pet, packet.side, target, dt)
    if lift == 1.:
        packet.picked_up = True
        courier.clear_fallen_packet(pet)
        pet.rig.walk(packet.clipboard or not pet.local_guest)
        if packet.clipboard:
            pet.rig.step(0., pet.side, 0., 0., face=face, redraw=False)
    pet.rig.draw()
    if not bending:
        pet.root.setY(floor+pet.ground_offset())
    if lift == 1.:
        courier.update_hand(pet)
        pet.rig.carry_side = packet.side
    pet.redraw()


def _adjust_pickup_distance(pet, side, target, dt):
    """按手臂可达距离微调脚下站位，让角色能够够到文件。"""
    shoulder = world_anchor(pet, "shoulder", side)
    palm = world_anchor(pet, "hand", side)
    span = math.hypot(palm.x()-shoulder.x(), palm.y()-shoulder.y())
    dx, dy = target.x()-shoulder.x(), target.y()-shoulder.y()
    # A folded elbow needs more room. A straight arm needs to get closer.
    offset = math.sqrt(max(0., span*span-dy*dy))
    distance = dx-math.copysign(offset, dx)
    stride = pet.rig.walk_speed*dt
    pet.root.setX(pet.root.x() + max(-stride, min(stride, distance)))
