#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_cli_contracts.py — CLI 退出码契约表（真实子进程，不 mock）。

依据：CLI 契约测试应以「调用 → exit code / stdout / stderr」为表，用真实子进程
断言 returncode（而不是只测函数返回值），并断言用法错误时 stdout 为空、
stderr 无 Traceback。argparse 的约定是：用法错误 = 2（stderr 输出 usage）。

本文件钉住本仓所有工具**正常入口**的退出码，专门用来抓「--selftest 绿但正常 CLI
是坏的」这类缺陷（2026-11-06 审计发现 gate_forensics 正常入口恒非 0 就是这类）。
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8',
       'PYTHONDONTWRITEBYTECODE': '1'}


def run(args):
    return subprocess.run([PY] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace',
                          cwd=str(TOOLS), env=ENV)


class ExitCodeContractTests(unittest.TestCase):
    """契约：0 = 成功；1 = 领域失败；2 = 用法/输入错误。"""

    def assert_usage_error(self, p, label):
        self.assertEqual(p.returncode, 2, f'{label}: 用法错误应为 rc=2，实际 rc={p.returncode}\n'
                                          f'stdout={p.stdout[:300]}\nstderr={p.stderr[:500]}')
        self.assertNotIn('Traceback', p.stderr, f'{label}: 用法错误不得抛 traceback')

    def test_gate_forensics_normal_cli_succeeds(self):
        """gate_forensics 正常入口必须 rc=0（2026-11-06 缺陷：返回 dict → rc=-1/1）。"""
        p = run(['gate_forensics.py', '--platform', 'qimao'])
        self.assertEqual(p.returncode, 0,
                         f'gate_forensics 正常入口应 rc=0，实际 {p.returncode}\n'
                         f'stderr={p.stderr[:500]}')
        self.assertNotIn('Traceback', p.stderr)

    def test_gate_forensics_missing_platform_is_usage_error(self):
        p = run(['gate_forensics.py'])
        self.assert_usage_error(p, 'gate_forensics 缺 --platform')

    def test_chapter_check_missing_platform_is_usage_error(self):
        """chapter_check 缺 --platform 必须 rc=2 且无 traceback（2026-11-06 缺陷：TypeError）。"""
        p = run(['chapter_check.py', '--project', 'Z:/nonexistent', '--chapter', '1'])
        self.assert_usage_error(p, 'chapter_check 缺 --platform')

    def test_chapter_check_missing_project_is_usage_error(self):
        p = run(['chapter_check.py', '--platform', '.'])
        self.assert_usage_error(p, 'chapter_check 缺 --project')

    def test_discrimination_missing_platform_is_usage_error(self):
        p = run(['discrimination.py'])
        self.assert_usage_error(p, 'discrimination 缺 --platform')

    def test_goal_guard_clean_repo_exits_zero(self):
        p = run(['goal_guard.py'])
        self.assertEqual(p.returncode, 0, f'goal_guard 应 rc=0\n{p.stdout[-800:]}')

    def test_recalibrate_dry_run_exits_zero(self):
        p = run(['recalibrate.py', '--dry-run'])
        self.assertEqual(p.returncode, 0, f'recalibrate --dry-run 应 rc=0\n{p.stdout[-1500:]}')

    def test_all_tools_selftest_exit_zero(self):
        for t in ('discrimination', 'criteria_check', 'opening_probe', 'gate_forensics',
                  'agent_calibration', 'goal_guard', 'goals_registry', 'chapter_check',
                  'fact_gate', 'mood_probe', 'check_payoff', 'isolation_guard'):
            with self.subTest(tool=t):
                p = run([f'{t}.py', '--selftest'])
                self.assertEqual(p.returncode, 0, f'{t} --selftest 应 rc=0\n{p.stdout[-500:]}')


class CalibrateLogicTests(unittest.TestCase):
    """历史 calibrate.py 的 GOOD 判定方向（2026-11-06 审计：漏掉反例才 GOOD，反了）。"""

    def test_good_when_positives_pass_and_all_negatives_caught(self):
        sys.path.insert(0, str(TOOLS))
        import calibrate
        gates = [{'id': 'G1', 'metric': 'm', 'range': [0, 10]}]
        pos = [{'m': 5}, {'m': 6}]
        neg = [{'m': 99}]            # 全部落在区间外 = 被抓到
        verdict = calibrate.judge_gate_verdict(gates[0], pos, neg)
        self.assertEqual(verdict, 'GOOD', '正例全通过且反例全抓到必须 GOOD')

    def test_no_discrimination_when_negatives_slip_inside(self):
        sys.path.insert(0, str(TOOLS))
        import calibrate
        gate = {'id': 'G1', 'metric': 'm', 'range': [0, 10]}
        pos = [{'m': 5}]
        neg = [{'m': 5}]             # 反例落在区间内 = 漏掉
        verdict = calibrate.judge_gate_verdict(gate, pos, neg)
        self.assertEqual(verdict, 'NO_DISCRIMINATION', '反例漏掉不得判 GOOD')


class StalenessTests(unittest.TestCase):
    """报告过期检测：fingerprint 必须真的被用来判断 stale（2026-11-06 审计：无人读取）。"""

    def test_discrimination_exposes_staleness_api(self):
        sys.path.insert(0, str(TOOLS))
        import discrimination
        self.assertTrue(hasattr(discrimination, 'report_is_stale'),
                        'discrimination 必须提供 report_is_stale()')
        stale, fp = discrimination.report_is_stale('qimao')
        self.assertIsInstance(stale, bool, 'report_is_stale 应返回 bool 与指纹')
        self.assertRegex(fp, r'^[0-9a-f]{64}$')


if __name__ == '__main__':
    unittest.main(verbosity=2)
