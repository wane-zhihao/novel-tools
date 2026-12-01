#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_tell_probe.py 的回归测试

锁住的行为：
  1. 8 条规则各自能命中它该命中、不命中不该命中的。
  2. 「V 得很 A」只认中文句式，不把「他的」之类误判。
  3. 句长标准差对等长句为 0。
  4. 空文本返回 None 而不是除零。
  5. 规则表 METRIC_KEYS 必须与 discrimination 的 PROBE_METRICS 登记一致——
     漏登记会让指标静默不出现在报告里（曾经发生过）。
"""
import importlib.util
import json
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PLATFORMS = TOOLS.parent.parent


def load():
    spec = importlib.util.spec_from_file_location('_t_aitell', TOOLS / 'ai_tell_probe.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class AiTellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = load()

    def test_dash_rule(self):
        self.assertEqual(self.p.metrics('这账不对。')['dash_per_10k'], 0)
        self.assertGreater(self.p.metrics('他说——这账不对。')['dash_per_10k'], 0)

    def test_de_very_adj_rule(self):
        m = self.p.metrics('他的影子拉得很长。')
        self.assertGreater(m['de_very_adj_per_10k'], 0, m)
        # 不含「得很」的句子不能命中
        self.assertEqual(self.p.metrics('他的影子很长。')['de_very_adj_per_10k'], 0)

    def test_body_part_rule(self):
        self.assertGreater(self.p.metrics('他的指尖在抖。')['body_part_per_10k'], 0)
        self.assertEqual(self.p.metrics('他的手在抖。')['body_part_per_10k'], 0)

    def test_vague_simile_rule(self):
        self.assertGreater(
            self.p.metrics('像是有什么东西在暗处看他。')['vague_simile_per_10k'], 0)
        # 具体比喻不算模糊比喻
        self.assertEqual(self.p.metrics('像一块石头。')['vague_simile_per_10k'], 0)

    def test_sensory_inward_rule(self):
        self.assertGreater(
            self.p.metrics('他能听见自己的心跳。')['sensory_inward_per_10k'], 0)

    def test_slop_adverb_rule(self):
        self.assertGreater(self.p.metrics('他缓缓转过身。')['slop_adverb_per_10k'], 0)
        self.assertEqual(self.p.metrics('他转过身。')['slop_adverb_per_10k'], 0)

    def test_sound_rhetoric_rule(self):
        self.assertGreater(
            self.p.metrics('石门发出一声沉闷的响。')['sound_rhetoric_per_10k'], 0)

    def test_default_name_rule(self):
        self.assertGreater(self.p.metrics('沈砚走进来。')['ai_default_name_per_10k'], 0)
        self.assertEqual(self.p.metrics('沈括走进来。')['ai_default_name_per_10k'], 0)

    def test_sentence_len_sd(self):
        self.assertEqual(self.p.metrics('他走了。他来了。他坐着。')['sentence_len_sd'], 0.0)
        self.assertGreater(
            self.p.metrics('他走了。他忽然停下来，回头看了一眼那条长长的街。')['sentence_len_sd'], 0)

    def test_empty_returns_none(self):
        self.assertIsNone(self.p.metrics('  \n\n'))

    def test_metric_keys_registered_in_discrimination(self):
        """ai_tell 的每个指标都必须在 discrimination.PROBE_METRICS 里登记。"""
        spec = importlib.util.spec_from_file_location('_t_disc', TOOLS / 'discrimination.py')
        disc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(disc)
        registered = {k for k, _ in disc.PROBE_METRICS}
        for k in self.p.METRIC_KEYS:
            self.assertIn(k, registered, f'{k} 未在 discrimination.PROBE_METRICS 登记')


if __name__ == '__main__':
    unittest.main(verbosity=2)
