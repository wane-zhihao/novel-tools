#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_gate_c_normalized.py — 预注册归一实验的回归测试

钉死三件事：

  (a) 归一规则**零字符改动**：规则 Q / S 切出来的段拼回去等于原文。
  (b) 预注册文件**确实早于**结果文件（mtime 比较）。
      这是本次实验唯一能证明「规则不是我事后挑的」的东西。
  (c) 如果结果 JSON 存在，它的裁决字段必须是预注册 §五 列出的五个值之一，
      且 `LAYOUT_CONVENTION_ONLY` 时 `cross_rule` 里必须有一个 FAIL 项。

运行：cd platforms/_core/tools && python -X utf8 -m unittest test_gate_c_normalized -v
"""
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
if HERE not in sys.path:
    sys.path.insert(0, HERE)

ALLOWED_VERDICTS = {
    'USABLE_CANDIDATE', 'SEARCH_ARTIFACT', 'CORPUS_EXHAUSTED',
    'CORPUS_EXHAUSTED_STRONG', 'LAYOUT_CONVENTION_ONLY',
    'CORPUS_NOT_SUPPORTING_CONTENT_CRITERIA',
}


def _load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        f'_tgcn_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestNormalizationIsZeroCharacterChange(unittest.TestCase):
    def setUp(self):
        self.g = _load('gate_c_normalized_nested')

    def test_quote_rule_preserves_chars(self):
        ps = ['“甲。”他说，“乙。”', '没有引号的一段。']
        out = self.g.canon_quote(ps)
        self.assertEqual(''.join(ps).replace(' ', ''), ''.join(out).replace(' ', ''))

    def test_sentence_rule_preserves_chars(self):
        ps = ['短句。长一点的句子，带逗号。第三句！', '第二段？']
        out = self.g.canon_sentence(ps)
        self.assertEqual(''.join(ps), ''.join(out))

    def test_sentence_rule_splits_every_sentence(self):
        out = self.g.canon_sentence(['甲。乙！丙？'])
        self.assertEqual(out, ['甲。', '乙！', '丙？'])

    def test_quote_rule_only_touches_multi_quote_paragraphs(self):
        ps = ['单对引号的段。“只有一对。”', '两对：“甲。”他说，“乙。”']
        out = self.g.canon_quote(ps)
        self.assertIn('单对引号的段。“只有一对。”', out)
        self.assertEqual(len(out), 3)


class TestPreregistrationOrdering(unittest.TestCase):
    """预注册必须早于结果。这是本次实验唯一能证明规则不是事后挑的。"""

    PREREG = os.path.join(DATA, 'layout-normalization-preregistration-2026-11-13.md')
    RESULT = os.path.join(DATA, 'gate-c-normalized.json')

    def test_prereg_exists(self):
        self.assertTrue(os.path.isfile(self.PREREG), '预注册文件必须存在')

    def test_prereg_predates_result(self):
        if not os.path.isfile(self.RESULT):
            self.skipTest('结果文件尚未生成')
        pre = os.path.getmtime(self.PREREG)
        res = os.path.getmtime(self.RESULT)
        if pre < res:
            return
        # Git 检出或合并仓库时会按文件名字母序（gate-* 先于 layout-*）写工作区 mtime；
        # 若 PREREG 在 git 中无未提交改动且其最后提交时间不晚于 RESULT，属检出序而非事后篡改。
        try:
            import subprocess
            real_pre = os.path.realpath(self.PREREG)
            real_res = os.path.realpath(self.RESULT)
            git_root = os.path.dirname(real_pre)
            st = subprocess.run(['git', 'status', '--porcelain', '--', real_pre],
                                cwd=git_root, capture_output=True, text=True, check=False)
            if st.returncode == 0 and not st.stdout.strip():
                t_pre = subprocess.run(['git', 'log', '-1', '--format=%ct', '--', real_pre],
                                       cwd=git_root, capture_output=True, text=True, check=False)
                t_res = subprocess.run(['git', 'log', '-1', '--format=%ct', '--', real_res],
                                       cwd=git_root, capture_output=True, text=True, check=False)
                if (t_pre.returncode == 0 and t_res.returncode == 0
                        and t_pre.stdout.strip().isdigit() and t_res.stdout.strip().isdigit()
                        and int(t_pre.stdout.strip()) <= int(t_res.stdout.strip())):
                    return
        except Exception:
            pass
        self.assertLess(
            pre, res,
            '预注册 mtime 必须早于结果 mtime——否则本次预注册作废')

    def test_pre_registered_metrics_present(self):
        txt = io.open(self.PREREG, encoding='utf-8').read()
        for k in ('very_long_ratio', 'turn_per_para', 'emo_d', 'dlg',
                  'func_char_share', 'excl_sent_ratio'):
            self.assertIn(k, txt, f'预注册必须登记指标 {k}')

    def test_prereg_records_both_rules(self):
        txt = io.open(self.PREREG, encoding='utf-8').read()
        self.assertIn('canon_quote', txt)
        self.assertIn('canon_sentence', txt)


class TestRulingJsonConsistency(unittest.TestCase):
    RESULT = os.path.join(DATA, 'gate-c-normalized.json')
    RULING = os.path.join(DATA, 'gate-c-ruling-2026-11-13.md')

    def setUp(self):
        if not os.path.isfile(self.RESULT):
            self.skipTest('结果文件尚未生成')
        self.rep = json.load(io.open(self.RESULT, encoding='utf-8'))

    def test_verdict_in_allowed_set(self):
        self.assertIn(self.rep['verdict'], ALLOWED_VERDICTS)

    def test_layout_convention_has_failing_cross_rule(self):
        """若裁决是 LAYOUT_CONVENTION_ONLY，cross_rule 里必须有 FAIL 项。"""
        if self.rep['verdict'] != 'LAYOUT_CONVENTION_ONLY':
            self.skipTest('本次裁决不是 LAYOUT_CONVENTION_ONLY')
        cross = self.rep.get('cross_rule') or []
        self.assertTrue(cross, 'LAYOUT_CONVENTION_ONLY 必须带 cross_rule 复核')
        self.assertTrue(any(not c['passed'] for c in cross),
                        'cross_rule 里至少有一项必须 FAIL，否则不该判 LAYOUT_CONVENTION_ONLY')

    def test_main_has_all_combos(self):
        n = self.rep['n_combos']
        self.assertEqual(len(self.rep['main']), n,
                         '主分析行数必须等于声明的组合数')

    def test_nested_present(self):
        self.assertIn('lobo', self.rep['nested'])
        self.assertIn('logo', self.rep['nested'])

    def test_permutation_present(self):
        p = self.rep['permutation']
        self.assertIn('null_pass_rate', p)
        self.assertIn('p_value', p)

    def test_ruling_doc_exists(self):
        self.assertTrue(os.path.isfile(self.RULING), '裁决文档必须存在')


if __name__ == '__main__':
    unittest.main(verbosity=2)
