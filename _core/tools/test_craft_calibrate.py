#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_calibrate.py 的回归测试"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
CRITERIA = CORE / 'data' / 'craft-criteria.json'


def load():
    spec = importlib.util.spec_from_file_location('_t_cc', TOOLS / 'craft_calibrate.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class NormalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = load()

    def test_chapter_forms_are_equivalent(self):
        """「第008章_少一只耳朵.md」与「第008章」必须视为同一章。"""
        self.assertEqual(self.cc.norm_chapter('第008章_少一只耳朵.md'), '第008章')
        self.assertEqual(self.cc.norm_chapter('第008章'), '第008章')
        self.assertEqual(self.cc.norm_chapter('第008章_少一只耳朵'), '第008章')

    def test_quote_normalization_ignores_punctuation(self):
        """引文比对忽略标点差异，否则同一句只因引号写法不同就算两处。"""
        a = self.cc.norm_quote('“沈粮曹，”吴账房抬起头，')
        b = self.cc.norm_quote('沈粮曹 吴账房抬起头')
        self.assertEqual(a, b)


class JaccardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = load()

    def test_identical_runs_score_one(self):
        keys = [('a', '第001章', '句子')]
        self.assertEqual(self.cc.jaccard(keys, keys), 1.0)

    def test_disjoint_runs_score_zero(self):
        self.assertEqual(self.cc.jaccard([('a', '第001章', 'x')],
                                          [('a', '第002章', 'y')]), 0.0)

    def test_partial_overlap(self):
        a = [('c', '第001章', 'x'), ('c', '第001章', 'y')]
        b = [('c', '第001章', 'y'), ('c', '第001章', 'z')]
        self.assertAlmostEqual(self.cc.jaccard(a, b), 1 / 3)

    def test_both_empty_is_perfect_agreement(self):
        """两次都没命中，是「一致地说没问题」，不是「无法判断」。"""
        self.assertEqual(self.cc.jaccard([], []), 1.0)


class StatusThresholdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = load()

    def test_manual_thresholds(self):
        self.assertEqual(self.cc.manual_status(0.6), 'USABLE')
        self.assertEqual(self.cc.manual_status(0.59), 'PARTIAL')
        self.assertEqual(self.cc.manual_status(0.3), 'PARTIAL')
        self.assertEqual(self.cc.manual_status(0.29), 'RETIRED')
        self.assertEqual(self.cc.manual_status(None), 'UNRUN')

    def test_mechanical_thresholds(self):
        self.assertEqual(self.cc.mechanical_status(0.7), 'USABLE')
        self.assertEqual(self.cc.mechanical_status(0.69), 'PARTIAL')
        self.assertEqual(self.cc.mechanical_status(0.49), 'RETIRED')
        self.assertEqual(self.cc.mechanical_status(None), 'UNRUN')


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = load()

    def test_mechanical_precision_from_verdicts(self):
        """机械判据的 precision 只能来自逐条仲裁，不能来自命中数。"""
        criteria = {
            'criteria': [
                {'id': 'adj', 'name': '形容词换物', 'layer': 'literary',
                 'mechanizable': 'yes'},
                {'id': 'manual', 'name': '回合付账', 'layer': 'court',
                 'mechanizable': 'no'},
            ]
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'criteria.json').write_text(json.dumps(criteria, ensure_ascii=False),
                                                encoding='utf-8')
            (root / 'mech.json').write_text(json.dumps({
                'findings': [
                    {'criterion': 'adj', 'chapter': '第001章_x.md', 'line': 1,
                     'sentence': '他脸色很难看。'},
                    {'criterion': 'adj', 'chapter': '第001章_x.md', 'line': 2,
                     'sentence': '他眼神慢慢沉下去。'},
                    {'criterion': 'adj', 'chapter': '第001章_x.md', 'line': 3,
                     'sentence': '他慢慢走。'},
                ]
            }, ensure_ascii=False), encoding='utf-8')
            (root / 'verd.json').write_text(json.dumps({
                'verdicts': [
                    {'criterion_id': 'adj', 'chapter': '第001章',
                     'quote': '他脸色很难看。', 'verdict': 'true_hit'},
                    {'criterion_id': 'adj', 'chapter': '第001章',
                     'quote': '他眼神慢慢沉下去。', 'verdict': 'false_positive'},
                    {'criterion_id': 'adj', 'chapter': '第001章',
                     'quote': '他慢慢走。', 'verdict': 'false_positive'},
                ]
            }, ensure_ascii=False), encoding='utf-8')

            rep = self.cc.build(str(root / 'criteria.json'),
                                mechanical=str(root / 'mech.json'),
                                verdicts=str(root / 'verd.json'))

        adj = next(c for c in rep['criteria'] if c['id'] == 'adj')
        self.assertAlmostEqual(adj['precision'], 1 / 3, places=4)
        self.assertEqual(adj['status'], 'RETIRED')

    def test_manual_jaccard_from_two_blind_runs(self):
        criteria = {
            'criteria': [
                {'id': 'turn', 'name': '回合付账', 'layer': 'court',
                 'mechanizable': 'no'},
            ]
        }
        run_a = [{'lane': 'A', 'findings': [
            {'criterion_id': 'turn', 'chapter': '第009章_都尉回来了.md', 'line': 10,
             'quote': '你还去过周家！', 'severity': 'important', 'diagnosis': 'x'},
            {'criterion_id': 'turn', 'chapter': '第009章_都尉回来了.md', 'line': 11,
             'quote': '是。', 'severity': 'important', 'diagnosis': 'y'},
        ]}]
        run_b = [{'lane': 'B', 'findings': [
            {'criterion_id': 'turn', 'chapter': '第009章', 'line': 10,
             'quote': '你还去过周家', 'severity': 'important', 'diagnosis': 'z'},
        ]}]

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'criteria.json').write_text(json.dumps(criteria, ensure_ascii=False),
                                                encoding='utf-8')
            (root / 'a.json').write_text(json.dumps(run_a, ensure_ascii=False),
                                         encoding='utf-8')
            (root / 'b.json').write_text(json.dumps(run_b, ensure_ascii=False),
                                         encoding='utf-8')
            rep = self.cc.build(str(root / 'criteria.json'),
                                blind_runs=[str(root / 'a.json'), str(root / 'b.json')])

        turn = next(c for c in rep['criteria'] if c['id'] == 'turn')
        # A 有 2 处、B 有 1 处，其中 1 处重合（引号差异已被归一）→ |∩|/|∪| = 1/2
        self.assertAlmostEqual(turn['jaccard'], 0.5, places=4)
        self.assertEqual(turn['status'], 'PARTIAL')
        self.assertEqual(turn['blind_hits'], [2, 1])

    def test_unrun_criteria_are_not_silently_passed(self):
        """没跑过的判据必须标 UNRUN，不能默认可用。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'criteria.json').write_text(
                (CRITERIA).read_text(encoding='utf-8'), encoding='utf-8')
            rep = self.cc.build(str(root / 'criteria.json'))
        statuses = {c['status'] for c in rep['criteria']}
        self.assertEqual(statuses, {'UNRUN'})
        self.assertEqual(len(rep['summary']['unrun']), 17)


if __name__ == '__main__':
    unittest.main(verbosity=2)
