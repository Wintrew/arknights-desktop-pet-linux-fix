import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import sync_prts_sources as prts


class PrtsSourceTest(unittest.TestCase):
    def test_profile_uses_game_id_preserves_multiline_and_story_parts(self):
        source = {
            "name": "示例(近卫)", "pageid": 1, "revid": 2,
            "text": """{{CharinfoV2
|干员id=char_123_operator2
|职业=近卫
}}
{{人员档案
|档案3=学生概况
|档案3文本=第一次任务。
同行的朋友。
}}
{{干员密录/list
|storySetName=某一天
|storyIntro1=出发
|storyTxt1={{FULLPAGENAME}}/干员密录/1-1
|storyIntro2=返程
|storyTxt2={{FULLPAGENAME}}/干员密录/1-2
}}""",
        }
        record = prts.record(source)
        self.assertEqual(record["id"], "char_123_operator2")
        self.assertEqual(record["profile"], "第一次任务。\n同行的朋友。")
        self.assertEqual([part["intro"] for part in record["stories"]], ["出发", "返程"])
        self.assertEqual(record["stories"][1]["title"], "示例(近卫)/干员密录/1-2")
        self.assertEqual(record["url"], "https://prts.wiki/index.php?oldid=2")

    def test_narration_dialogue_and_stickers_in_transcluded_script(self):
        script = '[delay(time=1)]\n入夜。\n[name="甲"]  我来了。\n[Sticker(text="船内记录")]'
        self.assertEqual(prts.dialogue(script), "入夜。\n甲：我来了。\n船内记录")
        self.assertEqual(prts.dialogue("{{剧情模拟器|文本数据=\n" + script + "\n}}"), prts.dialogue(script))

    def test_repeat_download_only_checks_revision(self):
        info = {"query": {"pages": [{"title": "甲", "pageid": 8, "lastrevid": 19}]}}
        revisions = {"query": {"pages": [{
            "title": "甲", "pageid": 8,
            "revisions": [{"revid": 19, "timestamp": "2020", "slots": {"main": {"content": "正文"}}}],
        }]}}
        with TemporaryDirectory() as tmp, patch.object(prts, "query", side_effect=[info, revisions, info]) as query:
            cache = prts.Pages(Path(tmp))
            self.assertEqual(cache.get(["甲"]), cache.get(["甲"]))
            self.assertEqual(query.call_count, 3)
