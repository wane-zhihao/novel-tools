#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""revision_priorities.py 的回归测试"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable


def load():
    spec = importlib.util.spec_from_file_location('_t_rp', TOOLS / 'revision_priorities.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class RevisionPrioritiesCliTests(unittest.TestCase):
    def test_missing_model_report_exits_nonzero(self):
        """缺少模型报告必须报错退出，不能静默给出一份空清单。"""
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', temp,
                 '--model-report', str(Path(temp) / 'nope.json')],
                capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('缺少模型报告', result.stderr)

    def test_model_report_without_counterfactual_exits_nonzero(self):
        """旧版模型报告没有反事实效应，必须报错而不是当成空优先级。"""
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / 'model.json'
            report.write_text(json.dumps({'n_books': 10}), encoding='utf-8')
            result = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', temp, '--model-report', str(report)],
                capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('counterfactual_effects', result.stderr)

    def test_model_report_without_scale_exits_nonzero(self):
        """反事实效应缺 scale 时无法归一化，必须报错而不是静默给出空清单。

        实测缺陷：旧版 separation_model 的报告没有 scale 字段，
        revision_priorities 把它当 0 跳过，结果输出「本稿没有可比数据」——
        看起来像稿件缺指标，实际是报告格式过期。
        """
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'book'
            book.mkdir()
            (book / 'ch001_x.md').write_text('他说：“这账不对。”\n', encoding='utf-8')
            report = Path(temp) / 'model.json'
            report.write_text(json.dumps({
                'n_books': 49, 'n_features': 69, 'lobo_auc': 0.967,
                'permutation_p': 0.0099,
                'counterfactual_effects': [{
                    'feature': 'para_len_cv', 'mean_abs_prob_shift': 0.07,
                    'signed_median': 0.56, 'unsigned_median': 0.74,
                    'direction': 'lower_is_signed', 'feature_index': 0, 'folds': 49,
                }],
            }, ensure_ascii=False), encoding='utf-8')
            result = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', str(book), '--model-report', str(report)],
                capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('scale', result.stderr)

    def test_output_labels_priorities_as_clues_not_thresholds(self):
        """输出必须声明这是定位线索而不是达标线。"""
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'book'
            book.mkdir()
            (book / 'ch001_x.md').write_text('他说：“这账不对。”\n', encoding='utf-8')
            report = Path(temp) / 'model.json'
            report.write_text(json.dumps({
                'n_books': 49, 'n_features': 69, 'lobo_auc': 0.967,
                'permutation_p': 0.0099,
                'counterfactual_effects': [{
                    'feature': 'para_len_cv', 'mean_abs_prob_shift': 0.07,
                    'signed_median': 0.56, 'unsigned_median': 0.74,
                    'scale': 0.2, 'direction': 'lower_is_signed',
                    'feature_index': 0, 'folds': 49,
                }],
            }, ensure_ascii=False), encoding='utf-8')
            result = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', str(book), '--model-report', str(report)],
                capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertIn('不是达标线', result.stdout)
        self.assertIn('定位线索', result.stdout)

    def test_cross_platform_warns_and_strict_blocks(self):
        """目标书与模型平台不一致时默认出跨平台提示（exit 0），加 --strict 则 exit 2。"""
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'qimao_book'
            (book / '_pipeline').mkdir(parents=True)
            (book / '_pipeline' / 'state.json').write_text(
                json.dumps({'platform': 'qimao'}), encoding='utf-8')
            (book / '第001章_测试.md').write_text('他说：“这账不对。”\n', encoding='utf-8')
            report = Path(temp) / 'separation-model-zongheng.json'
            out_json = Path(temp) / 'rp.json'
            report.write_text(json.dumps({
                'n_books': 49, 'n_features': 69, 'lobo_auc': 0.967,
                'permutation_p': 0.0099,
                'counterfactual_effects': [{
                    'feature': 'para_len_cv', 'mean_abs_prob_shift': 0.07,
                    'signed_median': 0.56, 'unsigned_median': 0.74,
                    'scale': 0.2, 'direction': 'lower_is_signed',
                    'feature_index': 0, 'folds': 49,
                }],
            }, ensure_ascii=False), encoding='utf-8')
            r_warn = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', str(book), '--model-report', str(report),
                 '--json', str(out_json)],
                capture_output=True, text=True, encoding='utf-8', check=False)
            self.assertEqual(r_warn.returncode, 0, r_warn.stderr)
            self.assertIn('跨平台提示', r_warn.stdout)
            payload = json.loads(out_json.read_text(encoding='utf-8'))
            self.assertEqual(payload.get('book_platform'), 'qimao')
            self.assertEqual(payload.get('model_platform'), 'zongheng')
            self.assertIn('跨平台提示', payload.get('cross_platform_warning', ''))

            r_strict = subprocess.run(
                [PY, str(TOOLS / 'revision_priorities.py'),
                 '--book', str(book), '--model-report', str(report), '--strict'],
                capture_output=True, text=True, encoding='utf-8', check=False)
            self.assertEqual(r_strict.returncode, 2, r_strict.stdout + r_strict.stderr)
            self.assertIn('跨平台提示', r_strict.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
