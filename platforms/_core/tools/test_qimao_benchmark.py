#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_check_benchmark.py 的回归测试（2026-11-06）

锁住两件事：
  1. 检出率基准本身可信：干净夹具零误报、四类缺陷各被抓到。
  2. 输出解析不把汇总行当明细（曾把「BLOCK 0 项」解析成规则 id "0"）。
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent.parent.parent
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}


class BenchmarkTests(unittest.TestCase):
    def test_selftest_passes(self):
        p = subprocess.run([PY, str(TOOLS / 'qimao_check_benchmark.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=ENV, cwd=str(TOOLS))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_full_benchmark_has_100pct_recall_and_no_fp(self):
        p = subprocess.run([PY, str(TOOLS / 'qimao_check_benchmark.py'), '--json'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=ENV, cwd=str(TOOLS))
        self.assertEqual(p.returncode, 0, p.stdout[-800:])
        rep = json.loads(p.stdout)
        self.assertEqual(rep['recall'], 1.0, f"检出率不足：{rep['recall']}")
        self.assertEqual(rep['false_positive_rules'], [], '干净夹具出现误报')
        self.assertGreaterEqual(rep['rules_tested'], 4)
        # 每条都必须明确记录——防止规则被删后基准静默缩水
        ids = {r['rule'] for r in rep['rows']}
        self.assertEqual(ids, {'Q01-wordcount', 'Q05-format-paragraph',
                               'Q06-format-punctuation', 'Q06b-corner-quote'})

    def test_scope_note_does_not_claim_signing_improvement(self):
        """报告必须显式声明不验证签约率，防止文件被当成签约率证据。"""
        p = subprocess.run([PY, str(TOOLS / 'qimao_check_benchmark.py'), '--json'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=ENV, cwd=str(TOOLS))
        rep = json.loads(p.stdout)
        self.assertIn('不验证', rep['scope_note'])
        self.assertIn('签约', rep['scope_note'])

    def test_no_false_kill_on_signed_corpus(self):
        """检查器不得误杀已签约作品（除字数门槛，因语料只有前 3 章）。"""
        p = subprocess.run([PY, str(TOOLS / 'qimao_check_benchmark.py'), '--json'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=ENV, cwd=str(TOOLS))
        rep = json.loads(p.stdout)
        v = rep['signed_corpus_validity']
        self.assertGreaterEqual(v['books_tested'], 10,
                                '签约语料样本过少，效度检验无意义')
        self.assertEqual(v['false_killed'], [],
                         f"误杀签约作品：{v['false_killed']}")


if __name__ == '__main__':
    unittest.main(verbosity=2)
