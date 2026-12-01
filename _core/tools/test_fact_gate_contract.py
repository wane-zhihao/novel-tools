#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fact_gate 的回归测试（2026-11-06 新增）：锁住三个真实缺陷的修复

1. 章节键类型错配：章节键是字符串 '001'，台账 chapters 写整数 1，
   导致 chmap.get(1) 永远取不到 → 每条断言都误报「本章未出现」。
2. F0 措辞失真：显式给了 --config 时仍报「缺少 _fact-assertions.json」。
3. 统计口径：value_judged 按（条目,章）对计数，却与 value_total（条目数）并列，
   出现 judged > total。

用真实子进程跑（CLI 契约：0/1/2 + JSON 结构），不 mock 内部函数。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}


def run(args):
    return subprocess.run([PY] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', cwd=str(TOOLS), env=ENV)


class FactGateContractTests(unittest.TestCase):
    def _make_book(self, d):
        body = d / '正文'
        body.mkdir()
        (body / '第001章_甲.md').write_text(
            '账上写着三百二十亩。\n\n每年应交二百四十石。\n', encoding='utf-8')
        (body / '第002章_乙.md').write_text(
            '实有田一百六十亩。\n\n领粟一百二十石。\n', encoding='utf-8')
        return body

    def test_integer_chapter_keys_are_matched(self):
        """台账 chapters 用整数时，token 必须能在对应章找到。"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            body = self._make_book(d)
            cfg = d / 'cfg.json'
            cfg.write_text(json.dumps({
                'value_assertions': [
                    {'id': 'V1', 'token': '三百二十亩', 'chapters': [1], 'value': 320},
                    {'id': 'V2', 'token': '一百六十亩', 'chapters': [2], 'value': 160},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            p = run(['fact_gate.py', str(body), '--config', str(cfg), '--json'])
            self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-400:])
            data = json.loads(p.stdout)
            f4 = [f for f in data['blocking'] if f['gate'] == 'F4']
            self.assertEqual(f4, [], f'整数章号不应导致误报，实际 {f4}')
            self.assertEqual(data['assertion_stats']['value_judged'], 2,
                             f"应有 2 条判定，实际 {data['assertion_stats']}")

    def test_missing_token_is_reported(self):
        """token 不在章节里时必须报（不能因为修了键类型就漏报）。"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            body = self._make_book(d)
            cfg = d / 'cfg.json'
            cfg.write_text(json.dumps({
                'value_assertions': [
                    {'id': 'V1', 'token': '九百九十亩', 'chapters': [1], 'value': 990},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            p = run(['fact_gate.py', str(body), '--config', str(cfg), '--json'])
            self.assertEqual(p.returncode, 1, p.stdout[-500:])
            data = json.loads(p.stdout)
            f4 = [f for f in data['blocking'] if f['gate'] == 'F4']
            self.assertEqual(len(f4), 1, f'缺 token 必须报一条，实际 {f4}')

    def test_f0_message_distinguishes_missing_ledger_from_missing_base(self):
        """给了 config 但没有 base/offsets 时，F0 不得说「缺少台账」。"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            body = self._make_book(d)
            cfg = d / 'cfg.json'
            cfg.write_text(json.dumps({
                'value_assertions': [
                    {'id': 'V1', 'token': '三百二十亩', 'chapters': [1], 'value': 320},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            p = run(['fact_gate.py', str(body), '--config', str(cfg), '--json'])
            data = json.loads(p.stdout)
            f0 = [f for f in data['advisory'] if f['gate'] == 'F0']
            self.assertTrue(f0, '应有 F0 提示')
            self.assertNotIn('缺少 追踪/_fact-assertions.json', f0[0]['msg'],
                             f'给了 config 时不得说缺台账：{f0[0]["msg"]}')
            self.assertIn('base/chapter_offsets', f0[0]['msg'])

    def test_assertion_stats_are_internally_consistent(self):
        """value_judged 不得大于 value_total（同口径）。"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            body = self._make_book(d)
            cfg = d / 'cfg.json'
            cfg.write_text(json.dumps({
                'value_assertions': [
                    {'id': 'V1', 'token': '三百二十亩', 'chapters': [1], 'value': 320},
                    {'id': 'V2', 'token': '一百六十亩', 'chapters': [2], 'value': 160},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            p = run(['fact_gate.py', str(body), '--config', str(cfg), '--json'])
            data = json.loads(p.stdout)
            st = data['assertion_stats']
            self.assertLessEqual(st['value_judged'], st['value_total'],
                                 f'judged 不得大于 total：{st}')
            self.assertLessEqual(st['date_judged'], st['date_total'],
                                 f'date judged 不得大于 total：{st}')


if __name__ == '__main__':
    unittest.main(verbosity=2)
