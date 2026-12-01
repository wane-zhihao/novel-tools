#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate.py 的回归测试"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable
BOUNDS = {'dlg': (0.035, 0.377), 'emo_d': (0.229, 1.0), 'n_signed': 20}


def load():
    spec = importlib.util.spec_from_file_location('_t_dg', TOOLS / 'density_gate.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class ClassificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dg = load()

    def test_abnormal_groups(self):
        c = self.dg.classify
        self.assertEqual(c({'dlg': 0.50, 'emo_d': 0.50}, BOUNDS)[0], 'A')
        self.assertEqual(c({'dlg': 0.01, 'emo_d': 0.50}, BOUNDS)[0], 'B')
        self.assertEqual(c({'dlg': 0.20, 'emo_d': 0.10}, BOUNDS)[0], 'C')
        self.assertEqual(c({'dlg': 0.20, 'emo_d': 0.50}, BOUNDS)[0], 'E')

    def test_emo_d_over_upper_bound_is_not_abnormal(self):
        """2026-11-11 单侧规则：情绪过多**不算异常**。

        理由：签约书 emo_d 上界 0.963 是被几本「吵架流」网文撑起来的，
        拿它当合格线会专杀写得激烈的稿子。
        实测（114 本，留一题材）：单侧规则把误伤率从 0.186 降到 0.085，
        检出力不变。
        """
        self.assertEqual(
            self.dg.classify({'dlg': 0.20, 'emo_d': 1.50}, BOUNDS)[0], 'E')

    def test_range_is_closed_at_upper_bound(self):
        """签约书的最大值必须算在区间内，否则会误杀边界样本。"""
        self.assertEqual(
            self.dg.classify({'dlg': 0.377, 'emo_d': 0.5}, BOUNDS)[0], 'E')
        self.assertEqual(
            self.dg.classify({'dlg': 0.035, 'emo_d': 0.5}, BOUNDS)[0], 'E')

    def test_dlg_check_precedes_emo_check(self):
        """两项都异常时，优先报 dlg（对话密度是第一层）。"""
        self.assertEqual(
            self.dg.classify({'dlg': 0.50, 'emo_d': 0.10}, BOUNDS)[0], 'A')


class DensityComputationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dg = load()

    def test_dlg_counts_dialog_paragraphs(self):
        den = self.dg.density(['“一。”', '两句。', '“三。”'])
        self.assertAlmostEqual(den['dlg'], 2 / 3, places=3)
        self.assertEqual(den['paragraphs'], 3)
        self.assertEqual(den['dialog_paragraphs'], 2)

    def test_emo_d_is_within_dialogue_only(self):
        """情绪比例的分母是对话段，不是全部段。"""
        den = self.dg.density(['“一！”', '两句。', '“三！”'])
        self.assertAlmostEqual(den['emo_d'], 1.0)
        den2 = self.dg.density(['平静的一段。', '另一段。'])
        self.assertEqual(den2['emo_d'], 0.0)

    def test_corner_quotes_count_as_dialogue(self):
        den = self.dg.density(['「一。」', '两句。'])
        self.assertAlmostEqual(den['dlg'], 0.5, places=3)


class CliTests(unittest.TestCase):
    def test_selftest_exits_zero(self):
        p = subprocess.run([PY, str(TOOLS / 'density_gate.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])

    def test_output_states_evidence_boundary(self):
        """输出必须声明「不表示合格」与「不预测签约」。"""
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text('“一。”\n两句。\n', encoding='utf-8')
            p = subprocess.run([PY, str(TOOLS / 'density_gate.py'), '--book', str(d)],
                               capture_output=True, text=True, encoding='utf-8',
                               check=False)
        self.assertIn('不表示合格', p.stdout)
        self.assertIn('不预测签约', p.stdout)
        for bad in ('保证签约', '一定会签'):
            self.assertNotIn(bad, p.stdout)



class HonestyMetadataTests(unittest.TestCase):
    """闸门必须自报三个会误导人的地方（2026-11-12 对抗评审实测）。"""

    @classmethod
    def setUpClass(cls):
        cls.dg = load()

    def _rep(self):
        b = 'F:/小说/works/顶职'
        if not Path(b).is_dir():
            self.skipTest('顶职不在本机')
        return self.dg.evaluate(b)

    def test_discloses_punctuation_flip(self):
        """纯标点即可翻组——必须在输出里说。"""
        r = self._rep()
        txt = r.get('punctuation_only_flip_risk') or ''
        self.assertIn('零字改动', txt)
        self.assertIn('不是「对白有没有冲突」', txt)

    def test_discloses_window_mismatch(self):
        """校准集每本 3 章，工具对整本求均值——窗口不一致。"""
        w = self._rep().get('evaluation_window') or {}
        self.assertTrue(w.get('mismatch'))
        self.assertIn('3 章', w.get('calibration_window', ''))
        self.assertIn('翻组', w.get('measured_flip', ''))

    def test_reports_within_e_auc(self):
        """E 组内部仍有排序信息，不能当成「都一样」。"""
        r = self._rep()
        self.assertIn('e_group_within_auc', r)

    def test_punctuation_flip_is_reproducible(self):
        """真复现一次：插 40 个「！」零字改动，C → E。"""
        import os
        import re
        import shutil
        import tempfile
        src = 'F:/小说/works/顶职'
        if not Path(src).is_dir():
            self.skipTest('顶职不在本机')
        bounds = self.dg.signed_bounds()
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / '正文'
            shutil.copytree(Path(self.dg._book_root(src)), dst)
            before = self.dg.book_density(str(dst))
            n = 0
            for f in sorted(dst.glob('*.md')):
                lines = f.read_text(encoding='utf-8').split(chr(10))
                out = []
                for ln in lines:
                    if n < 40 and any(q in ln for q in ('“', '「', '"'))                             and not re.search('[！？]', ln):
                        i = max(ln.rfind('”'), ln.rfind('」'), ln.rfind('"'))
                        if i > 0:
                            ln = ln[:i] + '！' + ln[i:]
                            n += 1
                    out.append(ln)
                f.write_text(chr(10).join(out), encoding='utf-8')
            after = self.dg.book_density(str(dst))
        self.assertGreater(n, 20, '应能插入足够多的感叹号')
        self.assertEqual(self.dg.classify(before, bounds)[0], 'C')
        self.assertEqual(self.dg.classify(after, bounds)[0], 'E',
                         '纯标点应能把 C 翻成 E——这正是要被披露的风险')


if __name__ == '__main__':
    unittest.main(verbosity=2)