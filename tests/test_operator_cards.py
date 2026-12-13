import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from deskpet.animation.roster import ROSTER
from deskpet.social.qwen import chat_json, QwenError
from tools.build_operator_cards import materials, validate


class OperatorCardsTest(unittest.TestCase):
    def test_roster_cards_have_unique_asset_ids_and_cited_stories(self):
        path = Path(__file__).resolve().parents[1] / "assets/social/operator_cards.json"
        cards = json.loads(path.read_text(encoding="utf-8"))["cards"]
        by_id = {card["id"]: card for card in cards.values()}
        self.assertEqual(len(cards), len(by_id))
        for data in ROSTER.values():
            if data.asset.startswith("build_char_"):
                self.assertIn(data.asset.removeprefix("build_"), by_id)
        for name, card in cards.items():
            self.assertEqual(name, card["name"])
            self.assertTrue(card["profile"] and card["sources"])
            self.assertEqual(bool(card["story"]), bool(card["story_source"]))
            self.assertTrue(all(peer in cards and peer != name for peer in card["relations"]))
            for scene in card.get("scenes", []):
                self.assertIn("oldid=", scene["url"])
                self.assertTrue(scene["summary"])

    def test_common_profession_and_uncited_relation_are_rejected(self):
        source = dict(name="Sharp", archives={}, stories=[], intro="他见到了医生。", profile="和凯尔希共事。", metadata={})
        prompt, sections = materials(source, {"医生", "凯尔希"})
        self.assertEqual(prompt["候选干员"], ["凯尔希"])
        draft = dict(profile="精英干员", history="", story="误认的剧情", traits="", story_ref="不存在",
                     relations=[{"name": "医生", "ref": "简介"}, {"name": "凯尔希", "ref": "简介"}])
        checked = validate(draft, prompt["候选干员"], sections)
        self.assertEqual(checked["story"], "")
        self.assertEqual(checked["relations"], [])

    def test_provider_errors_do_not_echo_private_data(self):
        error = HTTPError("https://unused", 403, "secret-header", {}, io.BytesIO(b"secret-body"))
        with patch.dict(os.environ, DASHSCOPE_API_KEY="secret-key"), patch(
                "deskpet.social.qwen.urllib.request.build_opener") as factory:
            factory.return_value.open.side_effect = error
            with self.assertRaises(QwenError) as raised:
                chat_json("secret-system", {})
        self.assertEqual(raised.exception.status, 403)
        self.assertNotIn("secret", str(raised.exception))
