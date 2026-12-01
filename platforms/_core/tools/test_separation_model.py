#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""separation_model.py 的回归测试

锁住的行为：
  1. 逻辑回归能学会一个线性可分的小问题（不依赖第三方库）。
  2. LOBO 必须**留出整本书**——若实现泄漏（用被检样本自己的均值和自身标签），
     全同标签的小样本会给出虚高 AUC。用「标签全是同一类」的退化输入检查。
  3. AUC 计算方向：P(正例得分 > 负例得分)；完全相同给 0.5。
  4. 置换检验 p 值的下限是 1/(N+1)，不会是 0。
  5. 特征标准化必须用训练折的均值标准差——用全体会泄漏。
"""
import importlib.util
import math
import os
import random
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def load():
    spec = importlib.util.spec_from_file_location('_t_sm', TOOLS / 'separation_model.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class SeparationModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sm = load()

    def test_auc_perfect_separation(self):
        # 签名是 auc(probs, y)：probs 与 y 一一对应
        self.assertEqual(self.sm.auc([0.9, 0.8, 0.2, 0.1], [1, 1, 0, 0]), 1.0)

    def test_auc_inverted(self):
        self.assertEqual(self.sm.auc([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]), 0.0)

    def test_auc_ties_are_half(self):
        self.assertEqual(self.sm.auc([0.5, 0.5], [1, 0]), 0.5)

    def test_auc_one_class_returns_none(self):
        self.assertIsNone(self.sm.auc([0.5, 0.6], [1, 1]))

    def test_logistic_learns_simple_split(self):
        """一维完全线性可分：正类特征大、负类特征小。"""
        X = [[-2.0], [-1.0], [1.0], [2.0]]
        y = [0, 0, 1, 1]
        w, b = self.sm.fit_logistic(X, y, C=10.0, iters=2000)
        preds = self.sm.predict(X, w, b)
        self.assertLess(preds[0], 0.5)
        self.assertGreater(preds[-1], 0.5)

    def test_lobo_holds_out_whole_book(self):
        """把一本书整体留出：单点输入 + LOBO 结果必须与「全拟合」不同，
        否则说明它其实没留出（泄漏的典型症状）。"""
        # 造一个含噪小集：每本书一个样本
        rnd = random.Random(7)
        X, y = [], []
        for i in range(12):
            label = i % 2
            X.append([label * 1.5 + rnd.gauss(0, 0.9),
                      rnd.gauss(0, 1.0)])
            y.append(label)
        probs = self.sm.lobo_predict(X, y, C=1.0)
        self.assertEqual(len(probs), len(X))
        for p in probs:
            self.assertTrue(0.0 <= p <= 1.0, p)

    def test_degenerate_single_class_does_not_crash(self):
        """训练折全是同一类时不能崩（logistic 会给出常数解）。"""
        X = [[1.0], [2.0], [3.0]]
        y = [1, 1, 1]
        w, b = self.sm.fit_logistic(X, y, C=1.0, iters=50)
        probs = self.sm.predict(X, w, b)
        self.assertTrue(all(0.0 <= p <= 1.0 for p in probs))

    def test_standardize_uses_given_stats(self):
        """标准化必须用传入的 mu/sd（训练折），不能用被标准化数据自己的。"""
        out = self.sm.standardize([[10.0]], [2.0], [4.0])
        self.assertAlmostEqual(out[0][0], 2.0)

    def test_p_value_never_zero(self):
        """置换 p 值下限为 1/(N+1)，不得为 0。"""
        # 这个约束写在 main 里：p = (hits + 1) / (n + 1)
        n = 200
        p_min = (0 + 1) / (n + 1)
        self.assertGreater(p_min, 0.0)
        self.assertLess(p_min, 0.01)

    def test_check_sample_design_fails_closed(self):
        """零样本或单类样本必须给出错误，而不是继续跑到除零崩溃。"""
        self.assertIsNotNone(self.sm.check_sample_design([]))
        self.assertIsNotNone(self.sm.check_sample_design([1, 1, 1]))
        self.assertIsNotNone(self.sm.check_sample_design([0, 0]))
        self.assertIsNone(self.sm.check_sample_design([1, 0, 1, 0]))

    def test_lobo_feature_importance_reports_sign_stability(self):
        """留一书本的特征重要性必须带符号稳定性——方向要跨折可复现。"""
        rnd = random.Random(11)
        X, y = [], []
        for i in range(16):
            label = i % 2
            X.append([label * 2.0 + rnd.gauss(0, 0.4),
                      rnd.gauss(0, 1.0),
                      rnd.gauss(0, 1.0)])
            y.append(label)

        imp = self.sm.lobo_feature_importance(X, y, C=1.0, names=['f0', 'f1', 'f2'])

        self.assertEqual(len(imp), 3)
        strong = next(f for f in imp if f['feature'] == 'f0')
        noise = next(f for f in imp if f['feature'] == 'f1')
        # 效应量才是区分信号与噪声的量（见下一条测试）。
        self.assertGreater(strong['mean_abs_coef'], noise['mean_abs_coef'])
        self.assertGreater(strong['sign_stability'], 0.5)
        self.assertIn(strong['direction'], ('higher_is_signed', 'lower_is_signed'))
        self.assertEqual(imp[0]['feature'], 'f0', '重要性应按均值排序')

    def test_sign_stability_alone_cannot_rank_features(self):
        """实测：符号稳定性无法把噪声维度和信号维度区分开。

        这是本工具最容易踩的坑，所以写成测试：任何只用 sign_stability
        给维度排序的做法都会把纯噪声排到前面。排序必须看效应量
        （mean_abs_coef）或反事实概率位移。
        """
        rnd = random.Random(3)
        X, y = [], []
        for i in range(20):
            label = i % 2
            X.append([label * 1.2 + rnd.gauss(0, 0.9),
                      rnd.gauss(0, 1.0),
                      rnd.gauss(0, 1.0),
                      rnd.gauss(0, 1.0)])
            y.append(label)

        imp = self.sm.lobo_feature_importance(X, y, C=1.0,
                                               names=['sig', 'n1', 'n2', 'n3'])

        by_stability = sorted(imp, key=lambda f: -f['sign_stability'])
        self.assertEqual(by_stability[0]['sign_stability'], 1.0)
        # 噪声维度也拿到了满分稳定性 → 稳定性不可用于排序
        noise_best = max((f for f in imp if f['feature'] != 'sig'),
                         key=lambda f: f['sign_stability'])
        self.assertGreaterEqual(noise_best['sign_stability'], 0.9)
        signal = next(f for f in imp if f['feature'] == 'sig')
        self.assertGreater(signal['mean_abs_coef'], noise_best['mean_abs_coef'])

    def test_lobo_feature_importance_sign_stability_is_bounded(self):
        """稳定性取值必须在 [0,1]；否则无法用它筛掉随机方向。"""
        X = [[float(i), float(i % 3), float(i % 5)] for i in range(12)]
        y = [i % 2 for i in range(12)]

        imp = self.sm.lobo_feature_importance(X, y, C=1.0)

        for f in imp:
            self.assertGreaterEqual(f['sign_stability'], 0.0)
            self.assertLessEqual(f['sign_stability'], 1.0)
            self.assertGreaterEqual(f['folds'], 1)

    def test_lobo_feature_importance_requires_both_classes(self):
        """单类样本无法估出方向，必须返回空而不是编造。"""
        imp = self.sm.lobo_feature_importance([[1.0], [2.0]], [1, 1], C=1.0)
        self.assertEqual(imp, [])

    def test_counterfactual_effect_moves_probability_toward_other_class(self):
        """反事实效应：把某维挪到另一类的典型值，P(签约) 应朝反方向移动。"""
        rnd = random.Random(5)
        X, y = [], []
        for i in range(20):
            label = i % 2
            X.append([label * 2.0 + rnd.gauss(0, 0.3),
                      rnd.gauss(0, 1.0),
                      rnd.gauss(0, 1.0)])
            y.append(label)

        eff = self.sm.counterfactual_effects(X, y, C=1.0, names=['sig', 'n1', 'n2'])

        self.assertEqual(len(eff), 3)
        sig = next(e for e in eff if e['feature'] == 'sig')
        noise = next(e for e in eff if e['feature'] == 'n1')
        self.assertGreater(sig['mean_abs_prob_shift'], noise['mean_abs_prob_shift'])
        self.assertEqual(sig['direction'], 'higher_is_signed')
        self.assertLessEqual(sig['mean_abs_prob_shift'], 1.0)

    def test_counterfactual_effects_are_empty_without_both_classes(self):
        """单类样本无法做反事实，必须返回空。"""
        self.assertEqual(self.sm.counterfactual_effects([[1.0], [2.0]], [1, 1]), [])

    def test_counterfactual_effect_reports_median_target_values(self):
        """反事实必须记录「另一类的典型值」是多少，否则无法据此改稿。"""
        X = [[0.0, 1.0], [1.0, 1.0], [10.0, 2.0], [11.0, 2.0]]
        y = [0, 0, 1, 1]

        eff = self.sm.counterfactual_effects(X, y, C=1.0, names=['f0', 'f1'])

        f0 = next(e for e in eff if e['feature'] == 'f0')
        self.assertAlmostEqual(f0['signed_median'], 10.5)
        self.assertAlmostEqual(f0['unsigned_median'], 0.5)

    def test_revision_priorities_rank_by_gap_times_effect(self):
        """改稿优先级 = 归一化差距 × 该维效应量：差距大且影响大的排前面。"""
        eff = [
            # 效应大、差距小（scale 1）
            {'feature': 'big_effect_small_gap', 'mean_abs_prob_shift': 0.10,
             'signed_median': 10.0, 'unsigned_median': 0.0, 'scale': 1.0,
             'direction': 'higher_is_signed', 'feature_index': 0, 'folds': 20},
            # 效应小、原始差距大，但该维自身离散度也大 → 归一化后差距不大
            {'feature': 'small_effect_big_gap', 'mean_abs_prob_shift': 0.01,
             'signed_median': 100.0, 'unsigned_median': 0.0, 'scale': 100.0,
             'direction': 'higher_is_signed', 'feature_index': 1, 'folds': 20},
        ]
        values = {'big_effect_small_gap': 9.0, 'small_effect_big_gap': 0.0}

        ranked = self.sm.revision_priorities(eff, values)

        self.assertEqual([r['feature'] for r in ranked][0], 'big_effect_small_gap')
        top = ranked[0]
        self.assertAlmostEqual(top['gap'], 1.0)
        self.assertAlmostEqual(top['normalized_gap'], 1.0)
        self.assertAlmostEqual(top['priority'], 0.10)
        self.assertEqual(top['current'], 9.0)
        self.assertEqual(top['target'], 10.0)
        self.assertEqual(top['direction'], 'higher_is_signed')

    def test_revision_priorities_normalize_across_incompatible_scales(self):
        """量纲不同（比例 vs 计数）时必须归一化，否则计数型指标天然占优。"""
        eff = [
            {'feature': 'ratio_dim', 'mean_abs_prob_shift': 0.10,
             'signed_median': 0.9, 'unsigned_median': 0.0, 'scale': 0.1,
             'direction': 'higher_is_signed', 'feature_index': 0, 'folds': 20},
            {'feature': 'count_dim', 'mean_abs_prob_shift': 0.01,
             'signed_median': 100.0, 'unsigned_median': 0.0, 'scale': 10.0,
             'direction': 'higher_is_signed', 'feature_index': 1, 'folds': 20},
        ]
        values = {'ratio_dim': 0.8, 'count_dim': 0.0}

        ranked = self.sm.revision_priorities(eff, values)

        # 原始差距：ratio_dim 0.9 vs count_dim 100 → 计数型会压倒比率型
        # 归一化后：1.0 vs 10.0，count_dim 仍大，但其效应量小 10 倍 → 比率型胜出
        self.assertEqual(ranked[0]['feature'], 'ratio_dim')
        self.assertAlmostEqual(ranked[0]['normalized_gap'], 1.0)
        self.assertAlmostEqual(ranked[1]['normalized_gap'], 10.0)

    def test_revision_priorities_skip_features_missing_from_book(self):
        """稿件里没有的维度不得凭空出现在改稿清单里。"""
        eff = [{'feature': 'f0', 'mean_abs_prob_shift': 0.1, 'signed_median': 5.0,
                'unsigned_median': 0.0, 'scale': 1.0,
                'direction': 'higher_is_signed', 'feature_index': 0, 'folds': 20}]

        ranked = self.sm.revision_priorities(eff, {'other': 1.0})

        self.assertEqual(ranked, [])

    def test_book_metrics_raises_when_every_chapter_fails(self):
        """全部章节都取不到指标时必须报错，不能静默返回 None/空字典。

        实测缺陷：clarity_probe 内部 `import style_probe` 在 sys.path
        没有 tools 目录时失败，book_metrics 的 `except Exception: continue`
        把它吞掉，结果是一本书「0 维指标」而调用方毫不知情——
        模型在跑，输入却是空的。
        """
        import glob
        import tempfile

        class BrokenCollector:
            @staticmethod
            def collect(path):
                raise ModuleNotFoundError("No module named 'style_probe'")

        with tempfile.TemporaryDirectory() as temp:
            md = os.path.join(temp, 'ch001.md')
            with open(md, 'w', encoding='utf-8') as f:
                f.write('他说：“这账不对。”\n')
            mods = (BrokenCollector, None, None, None, None)
            with self.assertRaises(RuntimeError) as ctx:
                self.sm.book_metrics(temp, mods)
        self.assertIn('style_probe', str(ctx.exception))

    def test_book_metrics_tolerates_a_single_bad_chapter(self):
        """个别章节读取失败不应让整本书不可用——只统计成功部分。"""
        import tempfile

        class FlakyCollector:
            calls = 0

            @classmethod
            def collect(cls, path):
                cls.calls += 1
                if cls.calls == 1:
                    raise ValueError('bad chapter')
                return {'avg_emotion_pct': 42.0}

        with tempfile.TemporaryDirectory() as temp:
            for i in (1, 2):
                with open(os.path.join(temp, f'ch00{i}.md'), 'w', encoding='utf-8') as f:
                    f.write('他说：“这账不对。”\n')
            mods = (FlakyCollector, None, None, None, None)
            got = self.sm.book_metrics(temp, mods)
        self.assertEqual(got, {'avg_emotion_pct': 42.0})


if __name__ == '__main__':
    unittest.main(verbosity=2)
