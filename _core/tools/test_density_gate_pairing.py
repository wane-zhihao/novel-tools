#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate_pairing.py 的回归测试"""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable


def load():
    spec = importlib.util.spec_from_file_location(
        '_t_dgp', TOOLS / 'density_gate_pairing.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FisherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load()

    def test_identical_tables_give_p_one(self):
        """两个完全相同的表，p 必须为 1。

        2026-11-11 修正前的实现把 x 从 0 累加到上限（等于算整个分布），
        p 恒为 1，连「完全分离」这种情况也会误报为 1。
        """
        self.assertAlmostEqual(self.m.fisher_exact(10, 10, 10, 10), 1.0)

    def test_fully_separated_tables_give_tiny_p(self):
        self.assertLess(self.m.fisher_exact(20, 0, 0, 20), 1e-6)

    def test_partial_difference_gives_middle_p(self):
        p = self.m.fisher_exact(15, 5, 10, 20)
        self.assertGreater(p, 0.001)
        self.assertLess(p, 0.05)

    def test_p_never_exceeds_one(self):
        for a, b, c, d in ((0, 0, 0, 0), (5, 0, 0, 5), (3, 4, 5, 6)):
            p = self.m.fisher_exact(a, b, c, d)
            self.assertGreaterEqual(p, 0.0)
            self.assertLessEqual(p, 1.0)


class PermutationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load()

    def test_same_distribution_gives_high_p(self):
        rows = [{'book': f'b{i}', 'label': i % 2, 'dlg': 0.2, 'emo_d': 0.5}
                for i in range(40)]
        _, p = self.m.permutation_test(rows, 'dlg', n_perm=200)
        self.assertGreater(p, 0.5)

    def test_separated_distribution_gives_low_p(self):
        rows = [{'book': f'b{i}', 'label': i % 2,
                 'dlg': 0.1 if i % 2 else 0.9, 'emo_d': 0.5}
                for i in range(40)]
        _, p = self.m.permutation_test(rows, 'dlg', n_perm=200)
        self.assertLess(p, 0.05)


class CliTests(unittest.TestCase):
    def test_selftest_exits_zero(self):
        p = subprocess.run([PY, str(TOOLS / 'density_gate_pairing.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])


if __name__ == '__main__':
    unittest.main(verbosity=2)
