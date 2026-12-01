#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""goals_registry.py 的回归测试（进 unittest discover）。"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import goals_registry  # noqa: E402


class GoalsRegistryTests(unittest.TestCase):
    def test_registry_is_pure_function_of_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            o1 = os.path.join(d, 'r1.json')
            o2 = os.path.join(d, 'r2.json')
            self.assertEqual(goals_registry.build(out_path=o1), 0)
            self.assertEqual(goals_registry.build(out_path=o2), 0)
            with open(o1, 'rb') as f:
                b1 = f.read()
            with open(o2, 'rb') as f:
                b2 = f.read()
            self.assertEqual(b1, b2, '注册表重跑逐字节不一致（纯函数承诺被破坏）')

    def test_current_reality_no_eligible_and_no_clock(self):
        with tempfile.TemporaryDirectory() as d:
            o = os.path.join(d, 'r.json')
            self.assertEqual(goals_registry.build(out_path=o), 0)
            reg = json.load(io.open(o, encoding='utf-8'))
            self.assertGreater(len(reg['entries']), 0)
            self.assertEqual(reg['contract_adjacent_definition']['eligible_count'], 0)
            self.assertFalse(any(e['eligible'] for e in reg['entries']))
            self.assertNotIn('generated_at', json.dumps(reg))
            for p in ('qimao', 'fanqie', 'zongheng'):
                self.assertIsNotNone(reg['based_on'][p]['discrimination']['inputs_fingerprint'],
                                     f'{p} 缺 based_on 指纹')

    def test_ledger_uses_same_frame_operating_point(self):
        """判定用同框结果时，账本一致性必须也用同框阈值，不能混用全样本。"""
        rep = {
            'metrics': [{
                'metric': 'm',
                'threshold_candidates': {
                    'direction': 'neg_lower',
                    'strict_point': {'threshold': 99.0, 'fpr': 0.0, 'fpr_upper95': 0.1},
                },
                'same_frame_subset': {
                    'frame': 'zongheng_store_c0',
                    'threshold_candidates': {
                        'direction': 'neg_lower',
                        'strict_point': {'threshold': 1.0, 'fpr': 0.0, 'fpr_upper95': 0.1},
                    },
                },
            }],
            'chapter_values': [
                {'role': 'negative', 'label': 'REJECTED_LEDGER', 'book': 'B',
                 'values': {'m': 0.5}},
                {'role': 'negative', 'label': 'REJECTED_LEDGER', 'book': 'B',
                 'values': {'m': 0.6}},
            ],
        }

        got = goals_registry.metric_consistency(rep, 'zongheng', {'B': 'o1'})

        # 同框阈值 1.0 下两章都命中 → CONSISTENT；若误用全样本 99.0 则判 INCONSISTENT。
        self.assertEqual(got['m']['status'], 'CONSISTENT')
        self.assertEqual(got['m']['strict_point']['threshold'], 1.0)

    def test_ladder_entry_counts(self):
        with tempfile.TemporaryDirectory() as d:
            o = os.path.join(d, 'r.json')
            goals_registry.build(out_path=o)
            reg = json.load(io.open(o, encoding='utf-8'))
            counts = {}
            for e in reg['entries']:
                if e['class'] == 'agent_review':
                    continue  # agent 层随校准报告出现/消失，不锁它
                key = (e['platform'], e['class'] in ('gate', 'probe', 'criterion'))
                counts[key] = counts.get(key, 0) + 1
            # qimao：9 gate + 29 probe + 6 criterion（C1 属 hard_format 被排除）= 44
            self.assertEqual(counts[('qimao', True)], 44)
            # fanqie：5 gate + 29 probe + 1 criterion（C4；C2 为 hard_format）= 35
            self.assertEqual(counts[('fanqie', True)], 35)
            # zongheng：5 gate + 29 probe + 0 criteria + 2 闸门指标 = 36
            # 2026-11-12 对抗评审 M4：emo_d / dlg 补登记进受管名称，
            # 否则 goal_guard 的「新违规 0」是定义性的（它不认识这两个名字）。
            self.assertEqual(counts[('zongheng', True)], 36)


if __name__ == '__main__':
    unittest.main(verbosity=2)
