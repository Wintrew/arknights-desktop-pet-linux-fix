"""Validate and advance small action programs on the desktop clock."""
from dataclasses import dataclass
import math

from deskpet.animation.interaction_props import INTERACTION_PROPS


MAX_POLICY_BYTES = 16 * 1024
MAX_REPEAT_COUNT = 16
MAX_EXPANDED_NODES = 256
PAIR_ACTIONS = ("drag", "carry", "high_five", "hug", "hand_run", "broom_ride", "push_wheelchair")
TICKLE_DURATION = .85
GESTURE_DURATIONS = {"nod": .80, "wave": 1.20, "bow": 1.25, "tickle": TICKLE_DURATION, "use_item": 2.4}
GESTURES = tuple(GESTURE_DURATIONS)
ACTIONS = (*GESTURES, *PAIR_ACTIONS, "pickup")
ACTORS = ("self", "partner", "home")


def _number(node, key, default, low, high):
    """读取指定参数或默认值，校验它是落在允许范围内的有限数字。"""
    value = node.get(key, default)
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"「{key}」必须是 {low:g} 至 {high:g} 的数字")
    return float(value)


def _fields(node, *allowed):
    """拒绝策略节点中不属于当前操作的字段。"""
    unknown = node.keys()-{"op", *allowed}
    if unknown:
        raise ValueError(f"「{node['op']}」未定义字段「{sorted(unknown)[0]}」")


def _actor(node, key, default):
    """校验并返回节点指定的参与角色标识。"""
    value = node.get(key, default)
    if value not in ACTORS:
        raise ValueError(f"「{key}」必须是 self、partner 或 home")
    return value


def _validate_action(node, op):
    """校验原子动作的参数并补齐默认值。"""
    if op in PAIR_ACTIONS:
        _fields(node, "actor", "target", *(["hold"] if op == "drag" else []))
        actor, target = _actor(node, "actor", "self"), _actor(node, "target", "partner")
        if actor == target:
            raise ValueError(f"「{op}」需要两个角色")
        result = dict(op=op, actor=actor, target=target)
        if op == "drag":
            hold = node.get("hold", False)
            if type(hold) is not bool:
                raise ValueError("「hold」必须是 True 或 False")
            result["hold"] = hold
        return result
    if op == "use_item":
        _fields(node, "actor", "item", "duration_s")
        item = node.get("item")
        if not isinstance(item, str) or item not in INTERACTION_PROPS:
            raise ValueError("「item」需要填写已登记的互动物件 ID")
        return dict(op=op, actor=_actor(node, "actor", "self"), item=item,
                    duration_s=_number(node, "duration_s", GESTURE_DURATIONS[op], .8, 5.))
    if op in GESTURES:
        _fields(node, "actor", "target", "duration_s", "intensity")
        result = dict(op=op, actor=_actor(node, "actor", "self"),
                      duration_s=_number(node, "duration_s", GESTURE_DURATIONS[op], .30, 3.),
                      intensity=_number(node, "intensity", .8, 0., 1.))
        if "target" in node:
            result["target"] = _actor(node, "target", "partner")
        return result
    if op == "pickup":
        _fields(node, "actor")
        return dict(op=op, actor=_actor(node, "actor", "self"))
    raise ValueError(f"未知动作「{op}」")


def _expanded_nodes(node):
    """估算序列、分支和循环展开后的执行规模。"""
    op = node["op"]
    if op == "sequence":
        return 1+sum(_expanded_nodes(step) for step in node["steps"])
    if op == "if":
        otherwise = _expanded_nodes(node["else"]) if "else" in node else 0
        return 1+_expanded_nodes(node["condition"])+max(_expanded_nodes(node["then"]), otherwise)
    if op == "repeat":
        return 1+node["count"]*_expanded_nodes(node["body"])
    if op in ("all", "any"):
        return 1+sum(_expanded_nodes(child) for child in node["conditions"])
    if op == "not":
        return 1+_expanded_nodes(node["condition"])
    if op == "can_start":
        return 1+_expanded_nodes(node["action"])
    if op == "attempt":
        # A rejection may reach both the primary action and the fallback.
        return 1+_expanded_nodes(node["action"])+(_expanded_nodes(node["else"]) if "else" in node else 0)
    return 1


def validate_policy(program):
    """校验根节点字典 program，返回补齐默认值的独立执行树。

    节点包含超限的参数、未知操作或非法结构时抛出 ValueError。
    """
    count = 0

    def read_op(node, depth):
        """校验节点深度和结构，返回其操作名。"""
        nonlocal count
        count += 1
        if depth > 8 or count > 64:
            raise ValueError("动作策略过于复杂，最多 64 个节点和 8 层")
        if (not isinstance(node, dict) or not isinstance(node.get("op"), str)
                or any(not isinstance(key, str) for key in node)):
            raise ValueError("每个节点需要字符串 op 字段")
        return node["op"]

    def visit_condition(node, depth):
        """校验条件表达式并递归整理其子条件。"""
        op = read_op(node, depth)
        if op in ("all", "any"):
            _fields(node, "conditions")
            children = node.get("conditions")
            if not isinstance(children, list) or not children:
                raise ValueError(f"{op} 需要非空的 conditions 列表")
            return dict(op=op, conditions=[visit_condition(child, depth+1) for child in children])
        if op == "not":
            _fields(node, "condition")
            return dict(op=op, condition=visit_condition(node.get("condition"), depth+1))
        if op == "can_start":
            _fields(node, "action")
            action = node.get("action")
            return dict(op=op, action=_validate_action(action, read_op(action, depth+1)))
        if op == "has_fallen_item":
            _fields(node, "actor")
            return dict(op=op, actor=_actor(node, "actor", "self"))
        raise ValueError(f"未知条件「{op}」")

    def visit(node, depth):
        """递归校验动作和控制节点，构造供执行器使用的节点。"""
        op = read_op(node, depth)
        if op == "sequence":
            _fields(node, "steps")
            steps = node.get("steps")
            if not isinstance(steps, list) or not steps:
                raise ValueError("sequence 需要非空的 steps 列表")
            return dict(op=op, steps=[visit(step, depth+1) for step in steps])
        if op == "if":
            _fields(node, "condition", "then", "else")
            result = dict(op=op, condition=visit_condition(node.get("condition"), depth+1),
                          then=visit(node.get("then"), depth+1))
            if "else" in node:
                result["else"] = visit(node["else"], depth+1)
            return result
        if op == "repeat":
            _fields(node, "count", "body")
            repetitions = node.get("count")
            if type(repetitions) is not int or not 1 <= repetitions <= MAX_REPEAT_COUNT:
                raise ValueError(f"repeat 的 count 必须是 1 至 {MAX_REPEAT_COUNT} 的整数")
            return dict(op=op, count=repetitions, body=visit(node.get("body"), depth+1))
        if op == "attempt":
            _fields(node, "action", "else")
            action = node.get("action")
            result = dict(op=op, action=_validate_action(action, read_op(action, depth+1)))
            if "else" in node:
                fallback = node["else"]
                result["else"] = _validate_action(fallback, read_op(fallback, depth+1))
            return result
        if op == "wait":
            _fields(node, "seconds")
            return dict(op=op, seconds=_number(node, "seconds", None, 0., 15.))
        return _validate_action(node, op)

    tree = visit(program, 0)
    if _expanded_nodes(tree) > MAX_EXPANDED_NODES:
        raise ValueError(f"动作策略展开后最多允许 {MAX_EXPANDED_NODES} 个节点")
    return tree


@dataclass
class ActionReceipt:
    """保存 action 和可选的执行者 actor，让策略通过 status 查询动作进度。

    status 初始为 running，宿主更新为 completed 或 interrupted 后可结束等待。
    """

    action: object
    status: str = "running"
    actor: object = None

    def current_status(self):
        """返回动作回执的当前状态。"""
        return self.status


class PolicyRunner:
    """管理有序的策略步骤、等待时间与动作回执，由宿主提供运行时能力。"""

    def __init__(self, program, roles, start, check):
        """绑定已校验的 program 与名字到角色对象的映射 roles。

        start(node, roles) 启动动作，返回回执或 None。
        check(condition, roles) 根据宿主当前状态判定原子条件。
        roles 包含 self 和 program 用到的别名，所绑定的对象可哈希。
        """
        self.roles = roles
        self.participants = {roles[name] for name in ("self", *self._actor_names(program)) if roles[name] is not None}
        self.start = start
        self.check = check
        self.steps = self._steps(program)
        self.receipt = None
        self.delay = 0.
        self.status = "running"

    @staticmethod
    def _actor_names(node):
        """递归列出策略树引用的角色与目标标识。"""
        for key in ("actor", "target"):
            if key in node:
                yield node[key]
        for key in ("steps", "conditions"):
            for child in node.get(key, ()):
                yield from PolicyRunner._actor_names(child)
        for key in ("condition", "then", "else", "body", "action"):
            if key in node:
                yield from PolicyRunner._actor_names(node[key])

    def _condition_matches(self, node):
        """递归求值组合条件，并把原子条件交给桌面回调判断。"""
        op = node["op"]
        if op == "all":
            return all(self._condition_matches(child) for child in node["conditions"])
        if op == "any":
            return any(self._condition_matches(child) for child in node["conditions"])
        if op == "not":
            return not self._condition_matches(node["condition"])
        return self.check(node, self.roles)

    def _steps(self, node):
        """按执行顺序展开序列和有限循环，并按运行时条件选择分支。"""
        op = node["op"]
        if op == "sequence":
            for step in node["steps"]:
                yield from self._steps(step)
        elif op == "if":
            branch = "then" if self._condition_matches(node["condition"]) else "else"
            if branch in node:
                yield from self._steps(node[branch])
        elif op == "repeat":
            for _ in range(node["count"]):
                yield from self._steps(node["body"])
        else:
            yield node

    def advance(self, dt):
        """用 dt 秒推进策略等待时间，当前回执结束后执行下一步。"""
        if self.status != "running":
            return
        if self.receipt:
            status = self.receipt.current_status()
            if status == "running":
                return
            if status != "completed":
                self.status = status
                return
            self.receipt = None
        self.delay -= dt
        if self.delay > 0.:
            return
        for step in self.steps:
            if step["op"] == "wait":
                self.delay = step["seconds"]
                if self.delay > 0.:
                    return
                continue
            if step["op"] == "attempt":
                self.receipt = self.start(step["action"], self.roles)
                if self.receipt is not None:
                    return
                step = step.get("else")
                if step is None:
                    continue
            self.receipt = self.start(step, self.roles)
            if self.receipt is None:
                self.status = "rejected"
            return
        self.status = "completed"
