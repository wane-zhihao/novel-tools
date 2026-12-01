
import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract checks for candidate pattern signal field names."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from check_payoff import scan_chapter


TOOLS_DIR = Path(__file__).resolve().parent


class CheckPayoffContractTests(unittest.TestCase):
    def test_json_marks_legacy_semantic_names_as_pattern_matches(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / '第001章_候选.md'
            path.write_text('他撤回了消息。', encoding='utf-8')
            result = scan_chapter(temp)

            chapter = result['results'][0]
            totals = result['totals']
            self.assertTrue(chapter['has_strong_pattern_match'])
            self.assertEqual(chapter['strong_pattern_match_count'], chapter['third_beat_count'])
            self.assertEqual(chapter['has_third_beat'], chapter['has_strong_pattern_match'])
            self.assertNotIn('兑现', chapter['signals'][0])
            self.assertEqual(chapter['has_any_reaction'], chapter['has_weak_signal_match'])
            self.assertEqual(totals['strong_pattern_match_rate'], 100.0)
            self.assertEqual(totals['payoff_realized_rate'], totals['strong_pattern_match_rate'])
            self.assertEqual(totals['weak_signal_chapter_coverage_rate'],
                             totals['third_beat_present_rate'])
            self.assertEqual(totals['avg_weak_signals_per_chap'],
                             totals['avg_third_beats_per_chap'])
            self.assertIn('has_weak_signal_match', chapter)

            env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            payload_result = subprocess.run(
                [sys.executable, str(TOOLS_DIR / 'check_payoff.py'), '--json', temp],
                capture_output=True, text=True, encoding='utf-8', errors='replace', env=env,
            )
            self.assertEqual(payload_result.returncode, 0, payload_result.stderr)
            payload = json.loads(payload_result.stdout)

            # CLI 负载形状：results[] 是目录层（dir/results/totals/undetermined），
            # 章节条目在 results[].results[]；field_semantics 的每条路径都必须能解析。
            self.assertEqual(set(payload['results'][0].keys()),
                             {'dir', 'results', 'totals', 'undetermined'})
            for path, semantic in payload['field_semantics'].items():
                resolved = self.resolve(payload, path)
                self.assertIsNotNone(resolved, f'{path} 解析到 None')
                self.assertTrue(semantic, f'{path} 缺语义说明')
                if path.endswith('has_third_beat') or path.endswith('third_beat_count'):
                    self.assertIn('兼容旧字段', semantic)

            cli_chapter = payload['results'][0]['results'][0]
            self.assertEqual(cli_chapter['has_third_beat'], cli_chapter['has_strong_pattern_match'])
            self.assertEqual(cli_chapter['has_any_reaction'], cli_chapter['has_weak_signal_match'])
            self.assertEqual(payload['totals']['payoff_realized_rate'],
                             payload['totals']['strong_pattern_match_rate'])

    @staticmethod
    def resolve(payload, path):
        cur = payload
        for part in path.split('.'):
            if part.endswith('[]'):
                cur = cur[part[:-2]]
                if not isinstance(cur, list) or not cur:
                    raise AssertionError(f'{path}: {part} 处不是非空列表')
                cur = cur[0]
            else:
                if not isinstance(cur, dict) or part not in cur:
                    raise AssertionError(f'{path}: 缺键 {part}')
                cur = cur[part]
        return cur


if __name__ == '__main__':
    unittest.main()
