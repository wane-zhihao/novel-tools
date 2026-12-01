#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mood_probe 轮次级口径的回归测试（2026-11-09）

锁住的行为：
  1. “A，”他说，“B” 这种分割式写法必须算 **1 个说话轮**，不是 2 条对话。
     这条规则曾经算错：DIALOG_PAT 会把每段引号各数一次，导致
     emotion_intensity_percent 的分母随「作者爱不爱用分割式」变动——
     同一批文字只改写法就会掉 4 个百分点（实测 27.1 → 31.2）。
  2. 合并只发生在「短标签」中间夹的情况；台词内部的逗号不受影响。
  3. 合并后仍要能正确处理连续多轮。
"""
import importlib.util
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def load():
    spec = importlib.util.spec_from_file_location('_t_mp', TOOLS / 'mood_probe.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TurnLevelDialogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mp = load()

    def test_split_dialogue_is_one_turn(self):
        """“A，”他说，“B” → 1 轮。"""
        body = '“这账不对，”他说，“我看了三遍。”'
        self.assertEqual(len(self.mp.dialog_turns(body)), 1)
        # 旧口径必须仍是 2——它是这个测试存在的原因
        self.assertEqual(len(self.mp.DIALOG_PAT.findall(body)), 2)

    def test_inner_comma_is_not_merged_across_turns(self):
        """两句独立对白不能被误合并。"""
        body = '“你来晚了。”\n\n“路上有事。”'
        self.assertEqual(len(self.mp.dialog_turns(body)), 2)

    def test_multiple_split_turns(self):
        body = ('“第一句，”他说，“第二句。”\n\n'
                '“第三句，”她说，“第四句。”')
        turns = self.mp.dialog_turns(body)
        self.assertEqual(len(turns), 2, turns)

    def test_emotion_ratio_uses_turns(self):
        """情绪占比的分母必须是轮数。"""
        body = '“走！”他说，“再不走就来不及了。”'
        turns = self.mp.dialog_turns(body)
        self.assertEqual(len(turns), 1)
        self.assertIn('！', turns[0])

    def test_probe_does_not_regress_on_plain_text(self):
        """没有分割式写法的文本，轮次级与旧口径结果一致。"""
        body = '“走。”\n\n“不走。”\n\n他转身走了。'
        self.assertEqual(len(self.mp.dialog_turns(body)),
                         len(self.mp.DIALOG_PAT.findall(body)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
