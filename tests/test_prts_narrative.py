import unittest

from tools.sync_prts_narrative import appearances, event_info, evidence, speakers


class PrtsNarrativeTest(unittest.TestCase):
    def test_forms_do_not_inherit_speech_and_archives_are_not_main_story(self):
        text = ("|-\n|{{干员头像/情报|甲}}{{干员头像/情报|甲(医疗)}}\n"
                "|[[0-2 见面/BEG|行动前]]\n|[[CW-1 回忆/END|行动后]]\n|[[乙/干员密录/1|同伴]]")
        appearances_by_role = appearances([{"text": text}], {"甲", "甲(医疗)"})
        result = appearances_by_role["甲(医疗)"]
        self.assertEqual(result, {"主线": ["0-2 见面/BEG"], "活动": ["CW-1 回忆/END"]})
        page = dict(name="0-2 见面/BEG", text="", revid=1234)
        lines = speakers('[name="甲"]我们一起去看新年演出。')
        self.assertIsNone(evidence("甲(医疗)", page, "主线", "", lines, {}))

    def test_exact_scene_and_exact_speaker(self):
        info = ("{{锚点|活动}}\n{{剧情简介|CW-1|起点|行动前|战斗打响。}}\n"
                "{{剧情简介|CW-1|起点|行动后|阿米娅离开城市。其他人在远处休息。|链接=另一页/END}}\n"
                "{{剧情跳转|text=归档|link=XY-ST1 某故事/NBT}}")
        summaries, collections = event_info(info)
        self.assertIn("CW-1 起点/BEG", summaries)
        self.assertIn("XY-ST1 某故事/NBT", collections)
        group, synopsis = summaries["另一页/END"]
        page = dict(name="另一页/END", text=f"|剧情分组={group}|文本数据=", revid=111)
        lines = speakers('[name="阿米娅"]\n[name="阿米娅"]我是来帮{@Nickname}医生的。\n'
                         '[name="可疑的阿米娅"]我要偷走你的工牌。')
        scene = evidence("阿米娅", page, "活动", synopsis, lines, {"name": "情报处理室", "revid": 222})
        self.assertIn("阿米娅离开城市", scene["summary"])
        self.assertNotIn("其他人在远处休息", scene["summary"])
        self.assertNotIn("工牌", scene["summary"])
        self.assertIn("博士医生", scene["summary"])
        self.assertTrue(scene["url"].endswith("=111"))
        self.assertTrue(scene["synopsis_url"].endswith("=222"))

    def test_skip_distant_quotes_and_common_word_in_summary(self):
        page = {"name": "0-1/BEG", "text": "", "revid": 12}
        lines = {"空": [(1, "以前我说的事发生了。"), (40, "一" * 51), (41, "还有需要留下的事情吗？")]}
        scene = evidence("空", page, "主线", "天空晴朗，学校举行比赛。", lines, {})
        self.assertNotIn("以前", scene["summary"])
        self.assertNotIn("学校", scene["summary"])
        self.assertNotIn("synopsis_url", scene)
