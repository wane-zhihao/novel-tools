#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_probe.py 的回归测试

锁住的行为（都是曾经算错或容易算错的地方）：
  1. 裸代词标签正则必须能匹配「他说：“……」」——旧写法只认 ASCII 引号，
     导致所有书该指标恒为 0，一个恒 0 的指标不能进任何对照。
  2. 「知道」「道理」里的「道」不算说话标签。
  3. 动作标签（「沈括把册子合上」）不算 speech tag。
  4. 心理直述词只认直述形式；纯动作句应为 0。
  5. 说话轮口径与 mood_probe 一致（分割式算 1 轮）。
  6. 等长句的变异系数为 0。
"""
import importlib.util
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def load():
    spec = importlib.util.spec_from_file_location('_t_craft', TOOLS / 'craft_probe.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class CraftProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cp = load()

    def test_bare_pronoun_tag_matches_curved_quote(self):
        """`他说：“……”` 必须被识别为裸标签（旧正则漏掉弯引号，恒为 0）。"""
        import re
        cleaned = re.sub(r'知道|道理|道路|难道|味道', '', '“走。”他说：“好。”')
        self.assertTrue(self.cp.BARE_TAG.search(cleaned))

    def test_bare_pronoun_tag_ignores_line_with_action(self):
        """带动作/状语的标签不算裸标签。"""
        self.assertFalse(self.cp.BARE_TAG.search('“走。”他笑着说。'))

    def test_dao_in_zhidao_is_not_a_tag(self):
        """「知道」不是「道」标签。"""
        m = self.cp.metrics('“我知道。”')
        self.assertEqual(m['speech_tag_ratio'], 0.0, m)

    def test_action_beat_tag_is_not_speech_tag(self):
        """动作标签不应计入 speech tag。"""
        m = self.cp.metrics('“走。”沈括把册子合上。')
        self.assertEqual(m['speech_tag_ratio'], 0.0, m)

    def test_named_speech_tag_is_counted(self):
        m = self.cp.metrics('“走。”沈括说。')
        self.assertEqual(m['speech_tag_ratio'], 1.0, m)

    def test_psych_tell_recognises_direct_statement(self):
        m = self.cp.metrics('他感到很累。')
        self.assertGreater(m['psych_tell_per_1000'], 0, m)

    def test_pure_action_has_no_psych_tell(self):
        m = self.cp.metrics('他把手按在桌上。')
        self.assertEqual(m['psych_tell_per_1000'], 0, m)
        self.assertGreater(m['action_beat_per_1000'], 0, m)

    def test_split_dialogue_is_one_turn(self):
        m = self.cp.metrics('“这账不对，”他说，“我看了三遍。”')
        self.assertEqual(m['dialogue_turns'], 1, m)

    def test_equal_length_sentences_have_zero_cv(self):
        m = self.cp.metrics('他走了。他来了。他坐着。')
        self.assertEqual(m['sent_len_cv'], 0.0, m)

    def test_simile_and_abstract_are_counted(self):
        m = self.cp.metrics('命运像一块石头。')
        self.assertGreater(m['simile_per_1000'], 0, m)
        self.assertGreaterEqual(m['abstract_per_1000'], 1, m)

    def test_empty_input_returns_none(self):
        self.assertIsNone(self.cp.metrics('   \n\n'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
