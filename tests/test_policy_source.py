import unittest

from deskpet.animation.policy import MAX_POLICY_BYTES
from deskpet.animation.policy_source import load_policy_source


class PolicySourceTest(unittest.TestCase):
    def test_reads_utf8_and_infers_a_top_level_sequence(self):
        """验证 UTF-8 多条顶层语句被解析成顺序执行节点。"""
        source = '\ufeff# 招呼搭档\nwave(target="partner", intensity=0.6)\nwait(seconds=0.25)\n'
        self.assertEqual(load_policy_source(source.encode()), {
            "op": "sequence", "steps": [
                {"op": "wave", "actor": "self", "target": "partner", "duration_s": 1.2, "intensity": .6},
                {"op": "wait", "seconds": .25},
            ],
        })

    def test_lowers_repeat_elif_and_boolean_precedence(self):
        """验证循环、elif 和布尔优先级正确转换为策略树。"""
        tree = load_policy_source('''\
for _ in range(2):
    if not has_fallen_item() and can_start(high_five()) or has_fallen_item(actor="home"):
        high_five()
    elif can_start(pickup()):
        pickup()
    else:
        nod()
''')
        self.assertEqual((tree["op"], tree["count"]), ("repeat", 2))
        branch = tree["body"]
        self.assertEqual(branch["op"], "if")
        self.assertEqual(branch["condition"], {
            "op": "any", "conditions": [
                {"op": "all", "conditions": [
                    {"op": "not", "condition": {"op": "has_fallen_item", "actor": "self"}},
                    {"op": "can_start", "action": {"op": "high_five", "actor": "self", "target": "partner"}},
                ]},
                {"op": "has_fallen_item", "actor": "home"},
            ],
        })
        self.assertEqual(branch["then"]["op"], "high_five")
        self.assertEqual(branch["else"]["condition"]["action"]["op"], "pickup")
        self.assertEqual(branch["else"]["then"]["op"], "pickup")
        self.assertEqual(branch["else"]["else"]["op"], "nod")

    def test_attempt_accepts_a_single_optional_fallback_action(self):
        """验证 attempt 只接受一个主动作和可选的单个备用动作。"""
        action = {"op": "high_five", "actor": "self", "target": "partner"}
        self.assertEqual(load_policy_source("attempt(high_five())"), {"op": "attempt", "action": action})
        self.assertEqual(load_policy_source("attempt(high_five(), otherwise=nod())"), {
            "op": "attempt", "action": action,
            "else": {"op": "nod", "actor": "self", "duration_s": .8, "intensity": .8},
        })

    def test_drag_hold_accepts_only_boolean_literals(self):
        """验证持续拖行只接受布尔开关，并能用于条件中的启动检查。"""
        held = {"op": "drag", "actor": "self", "target": "partner", "hold": True}
        self.assertEqual(load_policy_source("drag(hold=True)"), held)
        self.assertEqual(load_policy_source("drag()"), {**held, "hold": False})
        self.assertEqual(load_policy_source("if can_start(drag(hold=True)):\n    drag(hold=True)"), {
            "op": "if", "condition": {"op": "can_start", "action": held}, "then": held,
        })
        for value in ('"True"', "1", "None", "False or True"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                load_policy_source(f"drag(hold={value})")

    def test_push_wheelchair_accepts_both_bindings_and_ends_automatically(self):
        self.assertEqual(load_policy_source("push_wheelchair()"),
                         {"op": "push_wheelchair", "actor": "self", "target": "partner"})
        request = 'push_wheelchair(actor="partner", target="self")'
        reverse = {"op": "push_wheelchair", "actor": "partner", "target": "self"}
        self.assertEqual(load_policy_source(f"if can_start({request}):\n    {request}"), {
            "op": "if", "condition": {"op": "can_start", "action": reverse}, "then": reverse,
        })
        for field in ("hold=True", 'target="self"', "duration_s=3"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                load_policy_source(f"push_wheelchair({field})")

    def test_rejects_statements_and_arguments_outside_the_policy_language(self):
        """验证源码解析拒绝动作语言之外的语句和传参方式。"""
        for code in (
            "import math", "plan = nod()", "while True:\n    nod()",
            "for step in range(2):\n    nod()", "for _ in range(1, 2):\n    nod()",
            "for _ in range(2):\n    nod()\nelse:\n    pickup()", "other.nod()",
            'wave(target="partner", target="self")', 'wave(**{"target": "partner"})',
            "nod(0.5)", "nod(intensity=0.1+0.2)", "nod(intensity=1j)",
            "attempt(nod(), pickup())", "attempt(nod(), otherwise=wait(seconds=1))",
            "attempt(nod(), otherwise=attempt(wave()))",
            "if can_start(wait(seconds=0)):\n    nod()",
            "if True:\n    nod()", "if can_gesture():\n    nod()",
            '{"op": "nod"}',
        ):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "第 [1-9] 行"):
                load_policy_source("# 策略\n" + code)

    def test_reports_syntax_errors_and_invalid_encoding(self):
        """验证错误信息能指出语法错误和无效编码。"""
        with self.assertRaisesRegex(ValueError, "第 2 行语法错误"):
            load_policy_source("nod()\nif can_start(wave())\n    wave()")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            load_policy_source(b"\xffnod()")
        with self.assertRaisesRegex(ValueError, "至少需要一条"):
            load_policy_source("# 还未编写")

    def test_keeps_action_ranges_and_complexity_limits(self):
        """验证策略源码继续遵循动作参数与复杂度限制。"""
        for code, error in (
            ("nod(duration_s=4)", "duration_s"),
            ('wave(target="visitor")', "target"),
            ("for _ in range(17):\n    nod()", "count"),
            ("for _ in range(16):\n    for _ in range(16):\n        nod()", "展开"),
            ("nod()\n" * 65, "节点"),
            ("if " + "not " * 70 + "has_fallen_item():\n    pickup()", "嵌套"),
            ("# " + "长" * (MAX_POLICY_BYTES // 2) + "\nnod()", "16 KiB"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                load_policy_source(code)
