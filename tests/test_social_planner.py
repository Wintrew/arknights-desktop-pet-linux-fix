import unittest
from dataclasses import replace

from deskpet.animation.policy import validate_policy
from deskpet.social.planner import ActorView, accept_choice, build_encounter, encounter_distance, make_payload


class SocialPlannerTest(unittest.TestCase):
    def setUp(self):
        # A display above and to the left of the primary display.
        self.area = (-1280, -900, 1280, 800)
        self.a = ActorView("阿米娅", -800, -107, 200, 1, "walk")
        self.b = ActorView("塞雷娅", -560, -107, 280, -1, "walk")
        self.available = [("A", "nod"), ("B", "wave"), ("B", "high_five")]

    def encounter(self, a=None, b=None, available=None):
        return build_encounter(a or self.a, b or self.b, self.area,
                               self.available if available is None else available)

    def test_spatial_units_and_facing_use_current_work_area(self):
        cases = ((1, -1, "相向而行"), (-1, 1, "背向而行"), (-1, -1, "同向行走"))
        for facing_a, facing_b, label in cases:
            encounter = self.encounter(replace(self.a, facing=facing_a), replace(self.b, facing=facing_b))
            payload = make_payload(encounter, {})
            self.assertEqual(payload["角色"]["A"]["脚底_xy"], [.375, .991])
            self.assertEqual(payload["角色"]["B"]["身高占屏高"], .35)
            self.assertEqual(payload["同屏关系"]["B相对A_xy_身高"], [1., 0.])
            self.assertEqual(payload["同屏关系"]["相对朝向"], label)
        reversed_roles = make_payload(self.encounter(self.b, self.a), {})
        self.assertEqual(reversed_roles["同屏关系"]["相对朝向"], "相向而行")
        self.assertEqual(reversed_roles["同屏关系"]["B相对A_xy_身高"], [-1., 0.])

    def test_busy_invalid_out_of_view_or_distant_participant_blocks_encounter(self):
        for changes in ({"busy": True}, {"mode": "pinned"}, {"mode": "hover"}, {"mode": "sit"},
                        {"x": 20}, {"x": -90}, {"height": float("nan")}, {"y": float("inf")},
                        {"height": 0}, {"facing": 0}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.encounter(b=replace(self.b, **changes)))
        self.assertIsNone(self.encounter(b=self.a))
        self.assertIsNone(self.encounter(available=[]))
        self.assertEqual(encounter_distance(self.a, self.b), 1.0)

    def test_same_operator_can_meet_another_instance_without_binding_confusion(self):
        encounter = self.encounter(b=replace(self.b, role=self.a.role))
        response = {"choice": "B.wave"}
        choice = accept_choice(response, encounter)
        self.assertEqual((choice.actor, choice.op), ("B", "wave"))
        self.assertEqual(validate_policy(choice.policy())["target"], "partner")
        moved = self.encounter(available=[("A", "nod")])
        self.assertIsNone(accept_choice(response, moved))

    def test_chosen_action_requires_exact_shortlisted_id_and_reply_schema(self):
        encounter = self.encounter(available=self.available + [("A", "pickup"), ("A", "broom_ride")])
        for response in (None, [], "A.nod", {"choice": []}, {"choice": "A.drag"},
                         {"choice": "B.broom_ride"}, {"choice": "A.pickup"}, {"choice": "B.nod"},
                         {"choice": "A.broom_ride"}, {"choice": "none"}, {"op": "A.nod"},
                         {"choice": "A.nod", "program": {"op": "pickup"}}):
            with self.subTest(response=response):
                self.assertIsNone(accept_choice(response, encounter))
        for choice in encounter.choices:
            self.assertEqual(accept_choice({"choice": choice.id}, encounter), choice)
            self.assertEqual(validate_policy(choice.policy())["op"], "sequence" if choice.op == "greet" else choice.op)
        with_pilot = self.encounter(b=replace(self.b, role="予愿安洁莉娜"),
                                    available=[("A", "broom_ride"), ("B", "broom_ride")])
        self.assertEqual([item.id for item in with_pilot.choices], ["B.broom_ride"])

    def test_playful_transport_always_releases_partner(self):
        scene = self.encounter(available=[("A", "carry"), ("B", "drag")])
        for action in ("A.carry", "B.drag"):
            self.assertIsNotNone(accept_choice({"choice": action}, scene))
        drag = accept_choice({"choice": "B.drag"}, scene).policy()
        self.assertIs(validate_policy(drag)["hold"], False)
        self.assertIsNone(accept_choice({"choice": "B.drag", "hold": True}, scene))

    def test_push_requires_one_seated_passenger_and_a_prepared_direction(self):
        available = [("A", "push_wheelchair"), ("B", "push_wheelchair")]
        seated_a = replace(self.a, wheelchair=True)
        seated_b = replace(self.b, wheelchair=True)
        self.assertIsNone(self.encounter(available=available))
        self.assertIsNone(self.encounter(seated_a, seated_b, available))
        self.assertIsNone(self.encounter(seated_a, self.b, available[:1]))
        for a, b, pusher, rider in ((seated_a, self.b, "B", "A"), (self.a, seated_b, "A", "B")):
            scene = self.encounter(a, b, available)
            payload = make_payload(scene, {})
            self.assertEqual(payload["角色"][rider]["状态"], "坐轮椅移动")
            self.assertEqual(payload["角色"][pusher]["状态"], "自由行走")
            self.assertEqual(set(payload["候选"]), {f"{pusher}.push_wheelchair", "none"})
            choice = accept_choice({"choice": f"{pusher}.push_wheelchair"}, scene)
            self.assertEqual(validate_policy(choice.policy()),
                             {"op": "push_wheelchair", "actor": "self", "target": "partner"})

    def test_reciprocal_greeting_uses_two_available_gestures(self):
        scene = self.encounter(available=[("B", "wave"), ("A", "nod")])
        choice = accept_choice({"choice": "B.greet"}, scene)
        steps = validate_policy(choice.policy())["steps"]
        self.assertEqual([(s["actor"], s["op"]) for s in steps], [("self", "wave"), ("partner", "nod")])
        self.assertIsNone(accept_choice({"choice": "A.greet"}, scene))
        self.assertIsNone(accept_choice({"choice": "B.greet"}, self.encounter(available=[("B", "wave")])))

    def test_only_curated_card_fields_leave_desktop(self):
        scene = {"kind": "主线", "title": "初遇", "summary": "两人结伴同行。"}
        cards = {self.a.role: {"traits": "谨慎", "relations": ["塞雷娅"], "sources": ["private"],
                               "scenes": [dict(scene, url="private", synopsis_url="private")],
                               "device_name": "private", "files": ["private"]}}
        payload = make_payload(self.encounter(), cards)
        self.assertNotIn("private", repr(payload))
        self.assertEqual(payload["角色"]["A"]["角色卡"],
                         {"traits": "谨慎", "relations": ["塞雷娅"], "scenes": [scene]})
        self.assertEqual(payload["角色"]["B"]["角色卡"], {})
        self.assertIn("none", payload["候选"])
