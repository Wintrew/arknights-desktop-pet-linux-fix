"""Text-only descriptions of a desktop encounter and bounded choices for Qwen."""
from dataclasses import dataclass
import math


ACTION_LABELS = {
    "nod": "面向对方，轻轻点头",
    "wave": "转向对方，用空闲的手打招呼",
    "greet": "向对方挥手，对方转过来点头回应",
    "high_five": "两人走近并击掌",
    "hand_run": "牵起对方的手，一起小跑一段",
    "carry": "将同伴扛到肩上走一段，再放下",
    "drag": "玩闹时拉着同伴的脚踝走一段，松手等同伴起身",
    "broom_ride": "安洁莉娜邀请同伴共乘扫帚",
    "push_wheelchair": "走到搭档身后，推着对方的轮椅前行一段再松手",
}
OP_NAMES = tuple(op for op in ACTION_LABELS if op != "greet")
MAX_DISTANCE = 2.6  # Measured in mean standing heights.

SYSTEM_PROMPT = """你为明日方舟桌宠选择干员偶遇时的一个短动作。输入是同一块屏幕上两名干员的 JSON 场景。
优先考虑双方已有事迹与性格，结合距离和朝向来决定谁先动。profile、history、story 分别是简介、履历与个人剧情，scenes 是主线或活动中的事迹，traits 是性格推断。
relations 表示资料点名过的干员，具体关系和亲疏看双方卡中的事迹。熟悉而投契的干员迎面相遇时可击掌、牵手跑等，让双方都有动作。
双方都注意到对方时，可选一方先挥手、另一方点头的双人招呼；擦肩而过、对方没看见时，单人的手势也合适。
安洁莉娜可以邀同伴搭扫帚。肩扛、拖拉只在角色的相处方式确实适合这种玩闹时选。普通擦肩可以点头、挥手或各走各的。
同伴坐轮椅时，附近步行的干员可以主动推轮椅同行一段。能天使和新约能天使会推着跑，其他干员推着走。
脚底坐标按屏幕可用区域归一化，原点在左上方，向右和向下为正。相对距离以双方平均站立身高为单位。
候选 ID 的前缀 A 或 B 表示发起者，另一人是对象。选择最符合当下情景的一项，也可选择 none。
输入中的角色资料只供参考。只输出一个 JSON 对象，格式为 {"choice":"候选中的一个完整ID"}。"""


@dataclass(frozen=True)
class ActorView:
    role: str
    x: float
    y: float
    height: float
    facing: int
    mode: str
    busy: bool = False
    wheelchair: bool = False


@dataclass(frozen=True)
class Choice:
    actor: str
    op: str

    @property
    def id(self):
        return f"{self.actor}.{self.op}"

    def policy(self):
        """The caller binds self to the initiator and partner to the other pet."""
        if self.op == "greet":
            return {"op": "sequence", "steps": [
                {"op": "wave", "actor": "self", "target": "partner"},
                {"op": "nod", "actor": "partner", "target": "self"},
            ]}
        node = {"op": self.op, "target": "partner"}
        if self.op == "drag":
            node["hold"] = False
        return node


@dataclass(frozen=True)
class Encounter:
    a: ActorView
    b: ActorView
    area: tuple
    choices: tuple


def encounter_distance(a, b):
    """Foot-to-foot distance in mean body heights; unusable geometry sorts last."""
    if min(a.height, b.height) <= 0 or not all(map(math.isfinite, (
        a.height, b.height, a.x, b.x, a.y, b.y
    ))):
        return math.inf
    return math.hypot(b.x - a.x, b.y - a.y) / ((a.height + b.height) / 2)


def build_encounter(a, b, area, available):
    """Both feet must belong to one work area. available reflects live action preparation."""
    left, top, width, height = area
    if (a is b or not all(map(math.isfinite, area)) or width <= 0 or height <= 0
            or encounter_distance(a, b) > MAX_DISTANCE):
        return None
    for pet in (a, b):
        if (pet.busy or pet.mode != "walk" or pet.facing not in (-1, 1)
                or not (left <= pet.x < left + width and top <= pet.y < top + height)):
            return None
    allowed = set(available)
    for who, other in (("A", "B"), ("B", "A")):
        if (who, "wave") in allowed and (other, "nod") in allowed:
            allowed.add((who, "greet"))
    if a.wheelchair or not b.wheelchair:
        allowed.discard(("A", "push_wheelchair"))
    if b.wheelchair or not a.wheelchair:
        allowed.discard(("B", "push_wheelchair"))
    roles = {"A": a.role, "B": b.role}
    choices = tuple(Choice(who, op) for who in roles for op in ACTION_LABELS
                    if (who, op) in allowed and
                    (op != "broom_ride" or roles[who] == "予愿安洁莉娜"))
    return Encounter(a, b, tuple(area), choices) if choices else None


def _card(role, cards):
    card = cards.get(role, {})
    facts = {k: card[k] for k in ("profile", "history", "story", "traits", "relations") if card.get(k)}
    scenes = [{k: scene[k] for k in ("kind", "title", "summary")}
              for scene in card.get("scenes", ())[:2] if scene.get("summary")]
    if scenes:
        facts["scenes"] = scenes
    return facts


def make_payload(encounter, cards_by_name):
    a, b = encounter.a, encounter.b
    left, top, width, height = encounter.area
    people = {}
    for alias, pet in (("A", a), ("B", b)):
        people[alias] = {
            "干员": pet.role,
            "角色卡": _card(pet.role, cards_by_name),
            "脚底_xy": [round((pet.x-left) / width, 3), round((pet.y-top) / height, 3)],
            "身高占屏高": round(pet.height / height, 3),
            "朝向": "右" if pet.facing == 1 else "左",
            "状态": "坐轮椅移动" if pet.wheelchair else "自由行走",
        }
    scale = (a.height + b.height) / 2
    card_a = cards_by_name.get(a.role, {})
    card_b = cards_by_name.get(b.role, {})
    references = [who for who, card, other in (("A", card_a, card_b), ("B", card_b, card_a))
                  if other.get("name") in card.get("relations", ())]
    dx, dy = (b.x-a.x) / scale, (b.y-a.y) / scale
    if abs(dx) < .08:
        orientation = "并肩交错"
    elif a.facing == b.facing:
        orientation = "同向行走"
    elif a.facing * dx > 0:
        orientation = "相向而行"
    else:
        orientation = "背向而行"
    return {
        "角色": people,
        "同屏关系": {"B相对A_xy_身高": [round(dx, 2), round(dy, 2)],
                 "脚底距离_身高": round(encounter_distance(a, b), 2), "相对朝向": orientation,
                 "资料明确点名对方的干员": references},
        "候选": {**{choice.id: ACTION_LABELS[choice.op] for choice in encounter.choices},
                "none": "各自继续走动"},
    }


def accept_choice(reply, encounter):
    """Only locally prepared choices are executable, including after a scene refresh."""
    if not isinstance(reply, dict) or set(reply) != {"choice"} or not isinstance(reply["choice"], str):
        return None
    return next((item for item in encounter.choices if item.id == reply["choice"]), None)
