"""Turn a chance meeting on a screen into a bounded, asynchronous Qwen decision."""
from concurrent.futures import Future
from dataclasses import dataclass
from itertools import combinations
import json
import os
from pathlib import Path
from threading import Thread
from time import monotonic

from PySide6.QtCore import QTimer

from deskpet import ROOT
from deskpet.animation.policy import validate_policy
from deskpet.animation.roster import ROSTER
from deskpet.animation.wheelchair import pair_allowed, uses_wheelchair
from deskpet.social.planner import (
    ACTION_LABELS, MAX_DISTANCE, OP_NAMES, SYSTEM_PROMPT, ActorView, accept_choice,
    build_encounter, encounter_distance, make_payload,
)
from deskpet.social.qwen import QwenError, chat_json


CARD_FILE = ROOT / "assets/social/operator_cards.json"
SETTING = "social/qwenEnabled"
REQUEST_INTERVAL = 45.
PAIR_INTERVAL = 150.
MAX_REPLY_AGE = 9.
SCAN_MS = 600
REPLY_POLL_MS = 80


def load_roster_cards(path=CARD_FILE):
    """Join wiki cards to local display names by game character ID, including alternate forms."""
    with Path(path).open(encoding="utf-8") as source:
        data = json.load(source)
    by_id = {card["id"]: card for card in data["cards"].values()}
    return {name: by_id[role.asset.removeprefix("build_")] for name, role in ROSTER.items()
            if role.asset.removeprefix("build_") in by_id}


def request_decision(payload):
    """Only immutable scene data and the result future cross the GUI thread boundary."""
    result = Future()

    def worker():
        try:
            reply = chat_json(SYSTEM_PROMPT, payload, timeout=7, max_tokens=40)
        except Exception as exc:
            result.set_exception(exc)
        else:
            result.set_result(reply)

    Thread(target=worker, name="deskpet-social", daemon=True).start()
    return result


@dataclass
class PendingEncounter:
    pets: tuple
    screen: object
    scene: object
    sent: float
    reply: Future
    interrupted: bool = False


class SocialDirector:
    def __init__(self, desktop):
        self.desktop = desktop
        self.timer = QTimer(desktop.home)
        self.timer.setInterval(SCAN_MS)
        self.timer.timeout.connect(self.tick)
        self.cards = {}
        self.recent = {}
        self.pending = None
        self.next_request = 0.
        self.failures = 0
        self.enabled = False
        self.status = "已关闭"
        if desktop.settings.value(SETTING, False, type=bool):
            self.set_enabled(True)

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.desktop.settings.setValue(SETTING, self.enabled)
        self.timer.stop()
        if self.pending:
            self.pending.interrupted = True
        if not self.enabled:
            self.status = "已关闭"
            return
        if not os.environ.get("DASHSCOPE_API_KEY", "").strip():
            self.status = "请从已设置 DASHSCOPE_API_KEY 的环境启动桌宠"
            return
        try:
            self.cards = load_roster_cards()
            if not self.cards:
                raise ValueError("empty catalog")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.status = "无法读取随应用提供的干员角色卡"
            return
        self.status = "等待同屏干员相遇"
        self.failures = 0
        self.timer.start(REPLY_POLL_MS if self.pending else SCAN_MS)

    def close(self):
        self.timer.stop()
        self.enabled = False
        self.pending = None
        self.recent.clear()

    def interrupt(self, pet):
        if self.pending and pet in self.pending.pets:
            self.pending.interrupted = True

    def actors(self):
        d = self.desktop
        candidates = []
        if d.policy_runner is not None or d.gesture_action is not None or d.pair_contact is not None:
            return candidates
        for pet in (d.home, *d.visitor_pets):
            if (pet.mode != "walk" or pet.control.active or pet.exit_direction is not None
                    or pet.rig.name not in self.cards or not d.contact_available(pet)
                    or pet.grab_start is not None or pet.descent is not None or pet.tickle_started is not None
                    or (pet is d.home and (d.net.pending or d.net.active or d.outbound_delivery))
                    or pet is d.duet_traveller or (d.duet and pet in (d.home, d.duet.guest))
                    or any(item.pet is pet for item in d.files.parcels)):
                continue
            candidates.append(pet)
        return candidates

    @staticmethod
    def view(pet):
        return ActorView(pet.rig.name, pet.root.x(), pet.root.y()-pet.ground_offset(),
                         pet.rig.standing_height, pet.facing, pet.mode,
                         wheelchair=uses_wheelchair(pet.rig))

    def scene(self, pets):
        a, b = pets
        if a.display != b.display:
            return None
        views = self.view(a), self.view(b)
        area = a.display.availableGeometry().getRect()

        def available():
            for alias, actor, target in (("A", a, b), ("B", b, a)):
                roles = {"self": actor, "partner": target, "home": self.desktop.home}
                for op in OP_NAMES:
                    if not pair_allowed(op, actor, target):
                        continue
                    node = validate_policy({"op": op, "target": "partner"})
                    if self.desktop.check_policy_condition({"op": "can_start", "action": node}, roles):
                        yield alias, op

        return build_encounter(*views, area, available())

    def tick(self):
        if not self.enabled or not self.timer.isActive():
            return
        now = monotonic()
        if self.pending:
            if self.pending.reply.done():
                self.finish(now)
            elif not self.pending.interrupted:
                live = self.actors()
                self.pending.interrupted = any(p not in live for p in self.pending.pets)
            return
        if now < self.next_request:
            return
        self.recent = {pair: expiry for pair, expiry in self.recent.items() if expiry > now}
        actors = self.actors()
        if len(actors) < 2:
            return
        views = {p: self.view(p) for p in actors}
        pairs = []
        for a, b in combinations(actors, 2):
            if a.display == b.display and frozenset((a, b)) not in self.recent:
                distance = encounter_distance(views[a], views[b])
                if distance <= MAX_DISTANCE:
                    pairs.append((distance, (a, b)))
        for _, pets in sorted(pairs, key=lambda pair: pair[0]):
            scene = self.scene(pets)
            if scene is None:
                continue
            reply = request_decision(make_payload(scene, self.cards))
            self.pending = PendingEncounter(pets, pets[0].display, scene, now, reply)
            self.timer.setInterval(REPLY_POLL_MS)
            self.recent[frozenset(pets)] = now + PAIR_INTERVAL
            self.next_request = now + REQUEST_INTERVAL
            self.status = "千问正在选择动作"
            return

    def finish(self, now):
        pending, self.pending = self.pending, None
        self.timer.setInterval(SCAN_MS)
        if pending.interrupted:
            self.status = "现场已变化，等待下次相遇"
            return
        try:
            reply = pending.reply.result()
        except Exception as exc:
            if isinstance(exc, QwenError) and exc.status in (401, 403):
                self.timer.stop()
                self.status = f"{exc} · 检查密钥及权限后重新开启"
                return
            self.failures = min(self.failures + 1, 5)
            self.next_request = max(self.next_request, now + min(600., 30. * 2**self.failures))
            detail = str(exc) if isinstance(exc, QwenError) else "服务暂不可用"
            self.status = f"稍后重试 · {detail}"
            return
        self.failures = 0
        choice = accept_choice(reply, pending.scene)
        if choice is None:
            self.status = "两位干员继续走动"
            return
        a, b = pending.pets
        live = self.actors()
        if (now - pending.sent <= MAX_REPLY_AGE and a in live and b in live
                and a.display == pending.screen and b.display == pending.screen
                and (a.rig.name, b.rig.name) == (pending.scene.a.role, pending.scene.b.role)
                and pending.scene.area == a.display.availableGeometry().getRect()):
            fresh = self.scene(pending.pets)
            # A greeting picked on approach expires once the two have passed one another.
            if (fresh and choice in fresh.choices
                    and (fresh.a.facing, fresh.b.facing) == (pending.scene.a.facing, pending.scene.b.facing)
                    and (fresh.b.x-fresh.a.x)*(pending.scene.b.x-pending.scene.a.x) >= 0):
                actor, target = (a, b) if choice.actor == "A" else (b, a)
                if self.desktop.run_policy(choice.policy(), actor, target):
                    self.status = f"{actor.rig.name}与{target.rig.name} · {ACTION_LABELS[choice.op]}"
                    return
        self.status = "现场已变化，等待下次相遇"
