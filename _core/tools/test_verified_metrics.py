#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verified_metrics.py 的回归测试

锁住的行为：
  1. 阈值只能来自报告里的 strict_point，代码里不得另写常量
     （改了阈值而工具没跟着变，是这个工具的典型坏法）。
  2. 有同框子集时必须用同框的阈值，不能用全样本的——两者可能不同。
  3. 只认 verdict == SAMPLES_PASSED_PENDING_LEDGER 的条目；
     未通过的指标不得出现在输出里。
  4. 有效性威胁必须来自 data/metric-validity-threats.json 并在报告重算后存活。
  5. 测量工具永远 rc=0（它不是闸门）。
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
PLATFORMS = CORE.parent
DATA = CORE / 'data'
WORKS = (PLATFORMS.parent / 'works') if (PLATFORMS.parent / 'works').is_dir() else Path(r'F:\小说\works')
PY = sys.executable
ENV = {'PYTHONPATH': str(TOOLS), 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}


def load(name):
    spec = importlib.util.spec_from_file_location(f'_t_{name}', TOOLS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class VerifiedMetricsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vm = load('verified_metrics')
        cls.reg = json.load(open(DATA / 'goals-registry.json', encoding='utf-8'))

    def test_only_passed_metrics_are_exposed(self):
        """只有 SAMPLES_PASSED 的条目能被取出来；未通过的一个都不能有。"""
        specs = self.vm.passed_metrics()
        passed_ids = {e['id'] for e in self.reg['entries']
                      if e.get('verdict') == 'SAMPLES_PASSED_PENDING_LEDGER'}
        got_ids = {s['id'] for s in specs}
        self.assertEqual(got_ids, passed_ids,
                         f'取出的指标集与注册表不一致：{got_ids} vs {passed_ids}')

    def test_threshold_comes_from_report_not_code(self):
        """阈值必须能在报告的 strict_point 里找到逐字相同的值。"""
        for s in self.vm.passed_metrics():
            rep = json.load(open(PLATFORMS / s['platform'] / 'harness' /
                                 'discrimination-report.json', encoding='utf-8'))
            m = next(x for x in rep['metrics'] if x['metric'] == s['name'])
            eff = m.get('same_frame_subset') or m
            want = eff['threshold_candidates']['strict_point']['threshold']
            self.assertEqual(s['threshold'], want,
                             f"{s['id']} 阈值与报告不一致：{s['threshold']} vs {want}")

    def test_no_passed_metric_is_not_an_error(self):
        """当前没有已通过指标时，取出的集合就是空集，工具不得伪造条目。"""
        specs = self.vm.passed_metrics()
        self.assertIsInstance(specs, list)
        self.assertEqual(len(specs),
                         sum(1 for e in self.reg['entries']
                             if e.get('verdict') == 'SAMPLES_PASSED_PENDING_LEDGER'))

    def test_same_frame_takes_precedence(self):
        """有同框子集时，取出的阈值必须等于同框的阈值。

        用合成注册表/报告夹具，不依赖当前真实数据是否恰好有 passed 指标；
        真实语料变化不应让这条规则消失或被跳过。
        """
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'demo' / 'harness').mkdir(parents=True)
            report = {
                'metrics': [{
                    'metric': 'demo_metric',
                    'threshold_candidates': {
                        'direction': 'neg_lower',
                        'strict_point': {'threshold': 9.0, 'tpr': 0.9, 'fpr': 0.05},
                    },
                    'same_frame_subset': {
                        'frame': 'demo_frame',
                        'threshold_candidates': {
                            'direction': 'neg_lower',
                            'strict_point': {'threshold': 3.5, 'tpr': 0.85, 'fpr': 0.1},
                        },
                    },
                    'validity_threats': ['synthetic'],
                }],
            }
            (root / 'demo' / 'harness' / 'discrimination-report.json').write_text(
                json.dumps(report, ensure_ascii=False), encoding='utf-8')
            (root / 'goals-registry.json').write_text(json.dumps({
                'entries': [{
                    'id': 'demo:probe:demo_metric', 'platform': 'demo',
                    'name': 'demo_metric', 'class': 'probe',
                    'verdict': 'SAMPLES_PASSED_PENDING_LEDGER', 'same_frame': 'demo_frame',
                    'blockers': [],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            old_registry, old_root = self.vm.REGISTRY, self.vm.PLATFORMS_ROOT
            self.vm.REGISTRY = str(root / 'goals-registry.json')
            self.vm.PLATFORMS_ROOT = str(root)
            try:
                specs = {s['name']: s for s in self.vm.passed_metrics('demo')}
            finally:
                self.vm.REGISTRY, self.vm.PLATFORMS_ROOT = old_registry, old_root

        self.assertEqual(specs['demo_metric']['threshold'], 3.5)
        self.assertEqual(specs['demo_metric']['same_frame'], 'demo_frame')
        self.assertEqual(specs['demo_metric']['validity_threats'], ['synthetic'])

    def test_validity_threats_survive_report_regeneration(self):
        """threats 由 data/metric-validity-threats.json 注入，重算后必须仍在报告里。"""
        threats_file = json.load(open(DATA / 'metric-validity-threats.json', encoding='utf-8'))
        rep = json.load(open(PLATFORMS / 'zongheng' / 'harness' /
                             'discrimination-report.json', encoding='utf-8'))
        for name, items in threats_file['metrics'].items():
            m = next((x for x in rep['metrics'] if x['metric'] == name), None)
            if not m:
                continue
            self.assertEqual(m.get('validity_threats'), items,
                             f'{name} 的有效性威胁没有从人工文件注入报告')

    def test_exit_code_is_always_zero(self):
        """测量工具不是闸门：即使读数全部低于门槛，也必须 rc=0。"""
        p = subprocess.run([PY, str(TOOLS / 'verified_metrics.py'),
                            '--book', str(WORKS / '边镇小吏')],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env={**__import__('os').environ, **ENV})
        self.assertEqual(p.returncode, 0, p.stderr[-800:])

    def test_output_never_claims_signing(self):
        """输出里不得出现「会签约」「保证」这类断言。"""
        p = subprocess.run([PY, str(TOOLS / 'verified_metrics.py'),
                            '--book', str(WORKS / '边镇小吏')],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env={**__import__('os').environ, **ENV})
        for bad in ('保证签约', '一定会签', '将会签约', '合格线'):
            self.assertNotIn(bad, p.stdout, f'输出含越界断言：{bad}')


if __name__ == '__main__':
    unittest.main(verbosity=2)
