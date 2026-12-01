#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""goal_guard / agent_calibration / recalibrate 的回归测试（进 unittest discover）。

goal_guard 是「未验证指标不得进入改稿目标」的机器强制端——这个测试锁两件事：
  1. fixture 行为：违规必抓、豁免不误报、corpus 不扫（等价于 --selftest，但进 discover）；
  2. 仓库现实：当前扫描不得出现新违规（基线一致）；且 goal_guard-report 的受管名称
     数量必须等于注册表非 hard 条目名数——防止注册表加了条目而守卫没跟上。
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
CORE = TOOLS_DIR.parent
DATA = CORE / 'data'
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}


def run(args, cwd=TOOLS_DIR):
    return subprocess.run([PY] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', cwd=str(cwd), env=ENV)


class GoalGuardTests(unittest.TestCase):
    def test_guard_selftest_passes(self):
        p = run(['goal_guard.py', '--selftest'])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_repo_scan_has_no_new_violations(self):
        p = run(['goal_guard.py'])
        self.assertEqual(p.returncode, 0,
                         f'仓库出现未豁免的「未验证指标当目标」措辞：\n{p.stdout}')

    def test_managed_names_cover_all_registry_entries(self):
        sys.path.insert(0, str(TOOLS_DIR))
        import goal_guard
        reg = json.load(io.open(DATA / 'goals-registry.json', encoding='utf-8'))
        expect = set()
        for e in reg['entries']:
            if e['class'] in ('gate', 'probe'):
                expect.add(e['name'])
            elif e['class'] == 'criterion':
                expect.add(e['name'].split('-')[0])
                expect.add(e['name'])
            else:
                expect.add(e['name'])
        got = goal_guard.managed_names(str(DATA / 'goals-registry.json'))
        self.assertEqual(got, {n for n in expect if n})


class AgentCalibrationTests(unittest.TestCase):
    def test_agent_calibration_selftest_passes(self):
        p = run(['agent_calibration.py', '--selftest'])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_pipeline_provenance_never_eligible_in_registry(self):
        reg = json.load(io.open(DATA / 'goals-registry.json', encoding='utf-8'))
        agents = [e for e in reg['entries'] if e['class'] == 'agent_review']
        for e in agents:
            if 'pipeline' in e['name']:
                self.assertFalse(e['eligible'])
                self.assertTrue(any('verdict=' in b for b in e['blockers']),
                                f"pipeline 层必须被 verdict 挡下：{e['blockers']}")

    def test_platform_agent_review_blocked_by_books_and_human(self):
        reg = json.load(io.open(DATA / 'goals-registry.json', encoding='utf-8'))
        e = next((x for x in reg['entries']
                  if x['class'] == 'agent_review' and 'pipeline' not in x['name']), None)
        self.assertIsNotNone(e, '注册表应含现行 agent 复核条目')
        self.assertFalse(e['eligible'])
        joined = ' '.join(e['blockers'])
        self.assertIn('verdict=UNVERIFIED', joined)
        self.assertIn('PENDING_HUMAN_ALIGNMENT', joined)


class RecalibrateTests(unittest.TestCase):
    def test_validate_inputs_clean(self):
        # 只在进程内验证输入 schema；不在套件里再 spawn dry-run
        # （dry-run 的 unittest 步骤会重进本套件，避免自嵌套）。
        sys.path.insert(0, str(TOOLS_DIR))
        import recalibrate
        self.assertEqual(recalibrate.validate_inputs(), [])

    def test_integrity_snapshot_covers_protected_roots(self):
        sys.path.insert(0, str(TOOLS_DIR))
        import recalibrate
        snap = recalibrate.integrity_snapshot()
        self.assertTrue(any(k.startswith('works/') for k in snap))
        self.assertTrue(any(k.endswith('gates.json') for k in snap))


if __name__ == '__main__':
    unittest.main(verbosity=2)
