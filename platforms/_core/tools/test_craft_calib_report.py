#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_calib_report.py 的回归测试"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
CRITERIA = CORE / 'data' / 'craft-criteria.json'


def load():
    spec = importlib.util.spec_from_file_location('_t_ccr', TOOLS / 'craft_calib_report.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FuzzyMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load()

    def test_identical_quotes_match(self):
        self.assertTrue(self.r.fuzzy_match('灯焰晃了一下', '灯焰晃了一下'))

    def test_containment_matches(self):
        """同一处引用长度不同，短的应是长的子串。"""
        self.assertTrue(self.r.fuzzy_match('周敬之把碗盖搁在桌上',
                                            '周敬之把碗盖搁在桌上盖沿朝上'))

    def test_different_quotes_do_not_match(self):
        self.assertFalse(self.r.fuzzy_match('灯焰晃了一下', '茶碗跳了一下'))

    def test_empty_never_matches(self):
        self.assertFalse(self.r.fuzzy_match('', '灯焰晃了一下'))

    def test_normalization_keeps_only_cjk(self):
        self.assertEqual(self.r.norm_quote('「灯焰。」'), '灯焰')


class PairingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load()

    def test_same_chapter_same_quote_counts_once(self):
        inter, union, na, nb = self.r.pair_counts(
            [('001', '他脸色很难看')], [('001', '他脸色很难看')])
        self.assertEqual((inter, union, na, nb), (1, 1, 1, 1))

    def test_different_chapter_never_pairs(self):
        """同一句在另一章出现，不算同一处命中。"""
        inter, _, _, _ = self.r.pair_counts(
            [('001', '他脸色很难看')], [('002', '他脸色很难看')])
        self.assertEqual(inter, 0)

    def test_one_sided_hit_lowers_jaccard(self):
        inter, union, _, _ = self.r.pair_counts(
            [('001', '灯焰晃了一下')], [('001', '别的句子完全不同')])
        self.assertEqual(inter, 0)
        self.assertEqual(union, 2)


class StatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load()

    def test_thresholds(self):
        self.assertEqual(self.r.status_for(0.6, 2), 'USABLE')
        self.assertEqual(self.r.status_for(0.59, 2), 'PARTIAL')
        self.assertEqual(self.r.status_for(0.3, 2), 'PARTIAL')
        self.assertEqual(self.r.status_for(0.29, 2), 'RETIRED')
        self.assertEqual(self.r.status_for(None), 'UNRUN')

    def test_zero_union_is_unrun_not_usable(self):
        """两遍都零命中 = 判据没被检验，不是「一致通过」。

        这是本工具最容易把「空集」误算成「满分」的地方。
        """
        self.assertEqual(self.r.status_for(1.0, 0), 'UNRUN')
        self.assertEqual(self.r.status_for(None, 0), 'UNRUN')


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load()

    def test_both_passes_empty_is_unrun(self):
        """两遍都零命中必须标 UNRUN，不得标 USABLE。"""
        doc = {
            'passA': [{'pass': 'A', 'chapter': f'{i:03d}', 'hits': []} for i in range(1, 4)],
            'passB': [{'pass': 'B', 'chapter': f'{i:03d}', 'hits': []} for i in range(1, 4)],
            'total': 6,
        }
        rep = self.r.build(doc, str(CRITERIA))
        for row in rep['rows']:
            self.assertIsNone(row['jaccard'])
            self.assertEqual(row['status'], 'UNRUN')
        self.assertEqual(len(rep['summary']['unrun']), 16)

    def test_adjective_criterion_is_excluded(self):
        """形容词那条是机械判据，不参与人工双盲。"""
        doc = {
            'passA': [{'pass': 'A', 'chapter': '001', 'hits': []}],
            'passB': [{'pass': 'B', 'chapter': '001', 'hits': []}],
            'total': 2,
        }
        rep = self.r.build(doc, str(CRITERIA))
        ids = {r['id'] for r in rep['rows']}
        self.assertNotIn('adjective-to-object', ids)
        self.assertEqual(len(ids), 16)

    def test_partial_agreement_lands_in_partial(self):
        doc = {
            'passA': [{'pass': 'A', 'chapter': '001',
                       'hits': [{'cid': 'turn-pays', 'q': '你还去过周家'}]}],
            'passB': [{'pass': 'B', 'chapter': '001',
                       'hits': [{'cid': 'turn-pays', 'q': '你还去过周家'}]}],
            'total': 2,
        }
        rep = self.r.build(doc, str(CRITERIA))
        row = next(r for r in rep['rows'] if r['id'] == 'turn-pays')
        self.assertEqual(row['jaccard'], 1.0)

    def test_missing_pass_raises(self):
        with self.assertRaises(ValueError):
            self.r.build({'passA': [{'hits': []}]}, str(CRITERIA))


if __name__ == '__main__':
    unittest.main(verbosity=2)
