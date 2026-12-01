#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_review_drill.py 的回归测试（2026-11-06）

锁住三件事：
  1. 主角名识别的两个真实缺陷：
     - 写死名字 → 在签约/未签约语料上全部检出 0（信号静默失效）
     - 门槛过高（≥3 次）→ 短稿识别不出（夹具长度不足）
  2. 结构信号能区分「平坦样本」与「有爽点样本」（否则信号无意义）
  3. 报告必须声明「不判定好坏、未校准」，防止被当成评分工具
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
sys.path.insert(0, str(TOOLS))
import qimao_review_drill as R  # noqa: E402


def make_book(d, text):
    body = Path(d) / '正文'
    body.mkdir(parents=True, exist_ok=True)
    (body / '第001章_甲.md').write_text(text, encoding='utf-8')
    return d


class ProtagonistIdentificationTests(unittest.TestCase):
    def test_identifies_name_from_short_fixture(self):
        """短稿也必须识别出名字（门槛 3 次会漏掉，故降到 2 次）。"""
        text = '沈括把册子摊开。\n\n沈括说要查。\n\n崔明的脸色变了。\n'
        names = R.identify_protagonist(text)
        self.assertIn('沈括', names, f'应识别出主角名，实际 {names}')

    def test_generic_words_are_not_names(self):
        text = '这时候把门关上。\n\n那些人说要走。\n\n什么时候把账给我。\n'
        names = R.identify_protagonist(text)
        for bad in ('时候', '他们', '什么'):
            self.assertNotIn(bad, names, f'停用词被当成名字：{names}')


class StructuralSignalTests(unittest.TestCase):
    def test_flat_sample_has_no_opponent_change(self):
        with tempfile.TemporaryDirectory() as d:
            make_book(d, '沈括被带走，关进后院小屋。\n\n崔明威胁他。\n\n他没有说话。\n')
            rep = R.drill(d)
        self.assertEqual(rep['structural_signals']['opponent_loses'], 0,
                         f"平坦样本不应检出对手变化：{rep['structural_signals']}")
        self.assertGreater(rep['structural_signals']['pressure'], 0,
                           '平坦样本应检出被压')

    def test_rich_sample_has_opponent_change_and_witness(self):
        with tempfile.TemporaryDirectory() as d:
            make_book(d, '沈括把册子摊在堂上，七个人都在场。\n\n'
                         '崔明的脸色变了，说不出话。\n\n众人看着他后退半步。\n')
            rep = R.drill(d)
        s = rep['structural_signals']
        self.assertGreater(s['opponent_loses'], 0, f'应检出对手变化：{s}')
        self.assertGreater(s['witness_present'], 0, f'应检出旁观者：{s}')
        self.assertGreater(s['protagonist_acts'], 0, f'应检出主角出手：{s}')

    def test_signed_corpus_signals_are_nonzero(self):
        """关键回归：拿真实签约语料跑，主角出手信号不得恒为 0。
        初版写死「沈括」时，14 本签约语料全部检出 0——信号失效但看起来正常。"""
        corpus = Path(TOOLS).parent.parent / 'qimao' / 'corpus' / 'positive'
        books = [d for d in corpus.iterdir() if d.is_dir()]
        self.assertTrue(books, '缺少签约语料')
        nonzero = 0
        for b in books[:5]:
            rep = R.drill(str(b))
            if rep['structural_signals']['protagonist_acts'] > 0:
                nonzero += 1
        self.assertGreater(nonzero, 0,
                           '签约语料上主角出手信号全为 0，识别逻辑已失效')


class ScopeDeclarationTests(unittest.TestCase):
    def test_scope_note_declares_not_judging_and_uncalibrated(self):
        with tempfile.TemporaryDirectory() as d:
            make_book(d, '沈括把册子摊开。\n\n他看着窗外。\n')
            rep = R.drill(d)
        self.assertIn('不判定', rep['scope_note'])
        self.assertIn('未校准', rep['scope_note'])

    def test_denoised_keywords_avoid_generic_false_positives(self):
        """常见词「等等/标题/简介/医用体温心跳」不应误命中 D09/D10/D12 证据句。"""
        with tempfile.TemporaryDirectory() as d:
            make_book(d, '沈括拿出一份表头标题和工作简介，低声说等一下再看。\n\n急诊仪上的心跳数值平稳了下来。\n')
            rep = R.drill(d)
        de = rep['dimension_evidence']
        for did in ('D04-pacing', 'D09-packaging', 'D10-expectation', 'D12-romance'):
            self.assertEqual(de[did]['candidates'], [], f'{did} 误命中了日常词：{de[did]["candidates"]}')

    def test_selftest_passes(self):
        p = subprocess.run([PY, str(TOOLS / 'qimao_review_drill.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=ENV, cwd=str(TOOLS))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
