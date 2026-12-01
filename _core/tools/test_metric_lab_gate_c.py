#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""metric_lab.py 门槛 C（零字改动重新分段不变性）的回归测试。

为什么要有这个测试：2026-11-12 手里的候选 `gate_candidate` 过了门槛 A 和门槛 B，
但把同一批字按引号边界重排一遍（零字符改动，只动回车），两份稿的判定**双双翻转**。
门槛 B 只防标点，没防排版。加门槛 C 之后，任何一个「靠段落边界吃饭」的指标
都必须被它拦下。

本文件钉死三件事：
  (a) `reflow_at_quotes` 真的零字改动：字符总数不变，且切出来的段拼回去等于原段；
  (b) `turn_per_para`（数引号对的指标）的翻组率必须远高于阈值 —— 它就是被门槛 C 拦住的典型；
  (c) `very_long_ratio` 的重排不变性必须成立（它只数段长，重排会增段，
      但<b>它靠的是「有没有 ≥100 字的段」，短段被切开不影响其中不含长段的书</b>）。
      这条要写成「不假设」的形式：只断言它在多数书上不变，不假设它全不变。

运行：cd platforms/_core/tools && python -X utf8 -m unittest test_metric_lab_gate_c -v
"""
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _load(name):
    spec = importlib.util.spec_from_file_location(f'_t_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestReflowIsZeroCharacterChange(unittest.TestCase):
    def setUp(self):
        self.ml = _load('metric_lab')

    def test_chars_unchanged(self):
        """切段不增删任何字符（除了被吃掉的空白）。"""
        chs = [[
            '“沈哥。”后排有人把声音压得很低，“你是不是得罪谁了。”',
            '“不知道。”沈砚没回头，“我连他是谁都不知道。”',
            '没有引号的一段。',
        ]]
        out = self.ml.reflow_at_quotes(chs)
        a = ''.join(''.join(ch) for ch in chs).replace(' ', '')
        b = ''.join(''.join(ch) for ch in out).replace(' ', '')
        self.assertEqual(a, b, '重排必须零字改动')

    def test_quote_pairs_split(self):
        """一段里两对引号 → 在闭引号处断开，动作跟着后一句走。

        `“甲。”他说，“乙。”` → `“甲。”` | `他说，“乙。”`
        这样每段恰好一对引号，turn_per_para 从 >1 掉到 1.0。
        """
        chs = [['“甲。”他说，“乙。”']]
        out = self.ml.reflow_at_quotes(chs)
        self.assertEqual(out[0], ['“甲。”', '他说，“乙。”'])

    def test_no_quote_untouched(self):
        chs = [['没有引号的一段。', '“只有一对。”']]
        out = self.ml.reflow_at_quotes(chs)
        self.assertEqual(out[0], ['没有引号的一段。', '“只有一对。”'])


class TestGateCFlipsTurnPerPara(unittest.TestCase):
    """被拦住的典型：turn_per_para 的翻组率必须炸。"""

    def test_turn_per_para_flip_rate_high(self):
        ml = _load('metric_lab')
        disc = _load('discrimination')
        mod = _load_metric('turn_conflict')
        books = ml.load_books()
        self.assertGreaterEqual(len(books), 100, '样本应 ≥100 本')
        inv = ml.layout_invariance(mod, books, disc)
        t = inv.get('turn_per_para')
        self.assertIsNotNone(t, 'turn_per_para 应被算到')
        self.assertIsNotNone(t['flip_rate'], '应能算出翻组率')
        self.assertGreater(
            t['flip_rate'], 0.20,
            f"turn_per_para 的翻组率只有 {t['flip_rate']}，前提变了（原本 0.578）")
        self.assertFalse(t['invariant'], 'turn_per_para 不应被判为排版不变')

    def test_very_long_ratio_mostly_stable(self):
        """very_long_ratio 在重排下多数书不变（不假设全不变）。"""
        ml = _load('metric_lab')
        disc = _load('discrimination')
        mod = _load_metric('para_shape')
        books = ml.load_books()
        inv = ml.layout_invariance(mod, books, disc)
        v = inv.get('very_long_ratio')
        self.assertIsNotNone(v)
        self.assertLessEqual(
            v['flip_rate'], 0.20,
            f"very_long_ratio 翻组率 {v['flip_rate']} 超过 20%，与设计意图不符")


def _load_metric(name):
    spec = importlib.util.spec_from_file_location(
        f'_cand_{name}',
        os.path.join(HERE, '_metric_candidates', f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


if __name__ == '__main__':
    unittest.main(verbosity=2)
