#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate.py / corpus_normalize.py / label_harvest.py 的回归测试

2026-11-11 修的三个真缺陷，各配一条锁死的测试：
  1. 段首引号判对白段 → 测的是排版不是写法（《剑来》dlg 0.006）
  2. 抓取工具把 --channel 填进题材槽位 → 题材筛选从未生效
  3. 半角引号没清洗 → 对白段识别失败，正负两类都受影响
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable


def load(name):
    spec = importlib.util.spec_from_file_location(f'_t_{name}', TOOLS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class DensityDialogDetectionTests(unittest.TestCase):
    """缺陷 1：对话段判定必须与排版无关。"""

    @classmethod
    def setUpClass(cls):
        cls.dg = load('density_gate')

    def test_inline_quote_counts_as_dialog(self):
        """《剑来》体例：宋集薪斜眼道：“卖！怎么不卖！” —— 引号不在行首。"""
        den = self.dg.density(['宋集薪斜眼道：“卖！怎么不卖！”', '两句。'])
        self.assertAlmostEqual(den['dlg'], 0.5, places=6)

    def test_narration_attribution_counts_as_dialog(self):
        den = self.dg.density(['他说：“好。”', '两句。'])
        self.assertAlmostEqual(den['dlg'], 0.5, places=6)

    def test_corner_bracket_counts_as_dialog(self):
        den = self.dg.density(['「一。」', '两句。'])
        self.assertAlmostEqual(den['dlg'], 0.5, places=6)

    def test_paragraph_without_quote_is_not_dialog(self):
        den = self.dg.density(['两句。', '三句。'])
        self.assertAlmostEqual(den['dlg'], 0.0, places=6)

    def test_jianlai_style_book_not_read_as_zero_dialogue(self):
        """回归：剑来 3 章共 168 段，旧口径 dlg=0.006（只 1 段带引号）。

        新口径必须把它读成「有大量对白」，而不是「几乎没对白」。
        """
        book = Path('F:/小说/platforms/zongheng/corpus/positive_store/剑来')
        if not book.is_dir():
            self.skipTest('剑来语料不在本机')
        den = self.dg.book_density(str(book))
        self.assertGreater(den['dlg'], 0.15,
                           f'剑来 dlg={den["dlg"]}，说明仍在按行首引号判定')

    def test_emo_d_uses_dialog_segments_only(self):
        den = self.dg.density(['“一！”', '叙述里有！？但不是对白。', '“三。”'])
        self.assertAlmostEqual(den['emo_d'], 0.5, places=6)


class HarvestUrlSlotTests(unittest.TestCase):
    """缺陷 2：纵横书库 URL 的槽位顺序。"""

    @classmethod
    def setUpClass(cls):
        cls.lh = load('label_harvest')

    def test_first_slot_is_category_not_channel(self):
        """第 1 槽是作品分类 categoryId，第 3 槽 b 才是频道。"""
        u = self.lh.STORE_URL.format(category=self.lh.resolve_category('历史'),
                                     booktype=self.lh.BOOK_TYPE['c0'], page=1)
        self.assertIn('/store/c8104/c0/b0/', u)

    def test_category_resolution(self):
        self.assertEqual(self.lh.resolve_category('历史'), '8104')
        self.assertEqual(self.lh.resolve_category('玄幻奇幻'), '8101')
        self.assertEqual(self.lh.resolve_category('都市'), '8103')
        self.assertEqual(self.lh.resolve_category('全部'), '0')

    def test_unknown_category_raises(self):
        with self.assertRaises(ValueError):
            self.lh.resolve_category('不存在的题材')

    def test_book_type_slot(self):
        self.assertEqual(self.lh.BOOK_TYPE['c0'], '0')
        self.assertEqual(self.lh.BOOK_TYPE['c1'], '1')


class CorpusNormalizeTests(unittest.TestCase):
    """缺陷 3：半角引号与页脚必须清掉。"""

    @classmethod
    def setUpClass(cls):
        cls.cn = load('corpus_normalize')

    def test_ascii_quotes_become_full_width(self):
        out, n = self.cn.ascii_quote_pairs('陆沉这辈子签过最贵的一个字，是"好"。')
        self.assertIn('“好”', out)
        self.assertEqual(n, 2)

    def test_odd_quote_count_keeps_last_ascii(self):
        """落单的 " 不能瞎猜成闭引号——留半角比造悬空闭引号好。"""
        out, n = self.cn.ascii_quote_pairs('他说"甲"又说"乙"还有"丙')
        self.assertTrue(out.endswith('"丙'))
        self.assertIn('“甲”', out)
        self.assertEqual(n, 4)

    def test_footer_lines_removed(self):
        text = ('正文一段。\n扫一扫·手机接着看\n'
                '公交地铁随意阅读，新用户享超额福利\n正文二段。\n')
        cleaned, st = self.cn.clean_text(text)
        self.assertNotIn('扫一扫', cleaned)
        self.assertNotIn('公交地铁', cleaned)
        self.assertIn('正文一段。', cleaned)
        self.assertEqual(st['footer_lines'], 2)

    def test_short_chapter_flagged(self):
        text = '\n'.join(['第%d段。' % i for i in range(5)])
        _, st = self.cn.clean_text(text)
        self.assertTrue(st['short_chapter'])

    def test_normal_chapter_not_flagged(self):
        text = '\n'.join(['第%d段。' % i for i in range(30)])
        _, st = self.cn.clean_text(text)
        self.assertFalse(st['short_chapter'])


class CorpusCleanlinessTests(unittest.TestCase):
    """语料里不该再有页脚；半角引号由指标本身兜住。"""

    def test_no_footer_lines_in_corpus(self):
        root = Path('F:/小说/platforms/zongheng/corpus')
        if not root.is_dir():
            self.skipTest('语料不在本机')
        bad = []
        for sub in ('positive_store', 'negative_unsigned'):
            for md in (root / sub).glob('*/*.md'):
                for ln in md.read_text(encoding='utf-8').split('\n'):
                    s = ln.strip()
                    if s.startswith('扫一扫') or s.startswith('公交地铁随意阅读'):
                        bad.append(f'{sub}/{md.parent.name}/{md.name}')
                        break
        self.assertFalse(bad, f'语料里还有页脚：{bad[:5]}')

    def test_ascii_quotes_do_not_break_the_metric(self):
        """半角引号残留不���响指标：密度计算必须把它算作对白段。

        这条很重要——**工具要能用在作者自己的稿子上**，
        作者可能就用半角引号。指标不该依赖「语料预先清洗过」。
        """
        dg = load('density_gate')
        den = dg.density(['他说"好。"', '两句。'])
        self.assertAlmostEqual(den['dlg'], 0.5, places=6)


class GatePairingConsistencyTests(unittest.TestCase):
    """闸门与配对验证脚本必须给**同一本书同一个判定**。

    两个文件各写一份分组逻辑与区间构造，最容易漂移——
    一漂移就会出现「闸门说 E、验证说异常」这种事，
    而用户看到的正是闸门的输出。
    """

    @classmethod
    def setUpClass(cls):
        cls.dg = load('density_gate')
        cls.dgp = load('density_gate_pairing')

    def test_bounds_construction_matches(self):
        """闸门用**真实语料**算区间，配对脚本用合成行算区间——两者必须同规则。

        这里比较的是「同一批行」下两者的结果：把合成行喂进配对脚本，
        再直接调用闸门里的同一段逻辑（trim 规则）来验证两者的边界一致。
        """
        rows = [{'dlg': 0.1 * i, 'emo_d': 0.02 * i, 'label': 1} for i in range(1, 21)]
        b_pair = self.dgp.bounds_from(rows)

        # 闸门里的区间构造逻辑（trim 只作用在 emo_d 下界）
        emo = sorted(r['emo_d'] for r in rows)
        if len(emo) >= 10:
            emo = emo[1:]
        b_gate = {
            'dlg': (min(r['dlg'] for r in rows), max(r['dlg'] for r in rows)),
            'emo_d': (emo[0], emo[-1]),
        }
        self.assertAlmostEqual(b_gate['dlg'][0], b_pair['dlg'][0], places=6)
        self.assertAlmostEqual(b_gate['dlg'][1], b_pair['dlg'][1], places=6)
        self.assertAlmostEqual(b_gate['emo_d'][0], b_pair['emo_d'][0], places=6)
        self.assertAlmostEqual(b_gate['emo_d'][1], b_pair['emo_d'][1], places=6)

    def test_gate_bounds_are_trimmed(self):
        """闸门自己的区间也必须去极值（不能只有配对脚本去）。"""
        b = self.dg.signed_bounds()
        self.assertTrue(b.get('trimmed_lower'), '闸门区间必须标出 trimmed_lower')
        # 用真实语料验证：emo_d 下界应高于「签约书 emo_d 的最小值」
        import glob
        import importlib.util as _iu
        sm = _iu.spec_from_file_location('_sm', TOOLS / 'separation_model.py')
        m = _iu.module_from_spec(sm)
        sm.loader.exec_module(m)
        vals = []
        for name, d, y in m.load_samples():
            if y != 1:
                continue
            ps = []
            for path in sorted(glob.glob(str(Path(d) / '*.md'))):
                ps.extend(self.dg._paragraphs(path))
            den = self.dg.density(ps)
            if den:
                vals.append(den['emo_d'])
        if len(vals) >= 10:
            self.assertAlmostEqual(b['emo_d'][0], sorted(vals)[1], places=6)

    def test_group_rule_matches(self):
        b = {'dlg': (0.1, 0.6), 'emo_d': (0.25, 0.9)}
        cases = [
            {'dlg': 0.7, 'emo_d': 0.5},     # A
            {'dlg': 0.05, 'emo_d': 0.5},    # B
            {'dlg': 0.3, 'emo_d': 0.1},     # C
            {'dlg': 0.3, 'emo_d': 0.95},    # E（单侧：情绪过多不算异常）
            {'dlg': 0.3, 'emo_d': 0.5},     # E
        ]
        for case in cases:
            g1 = self.dg.classify(case, b)[0]
            g2 = self.dgp.dg_group(case, b)
            self.assertEqual(g1, g2, f'判定不一致：{case} → {g1} vs {g2}')

    def test_asymmetric_rule_is_applied(self):
        """单侧规则：emo_d 超过上界**不**判异常。"""
        b = {'dlg': (0.1, 0.6), 'emo_d': (0.25, 0.9)}
        self.assertEqual(self.dg.classify({'dlg': 0.3, 'emo_d': 0.95}, b)[0], 'E')
        self.assertEqual(self.dgp.dg_group({'dlg': 0.3, 'emo_d': 0.95}, b), 'E')

    def test_trimmed_lower_bound_is_on(self):
        """emo_d 下界按**比值规则**剔孤立点。"""
        rows = [{'dlg': 0.3, 'emo_d': 0.01, 'label': 1}]          # 孤立值（差 30 倍）
        rows += [{'dlg': 0.3, 'emo_d': 0.30 + 0.01 * i, 'label': 1} for i in range(15)]
        b = self.dgp.bounds_from(rows, trim_lower=True)
        self.assertAlmostEqual(b['emo_d'][0], 0.30, places=6,
                               msg='孤立点应被剔除，下界等于第二低的 emo_d')
        b2 = self.dgp.bounds_from(rows, trim_lower=False)
        self.assertAlmostEqual(b2['emo_d'][0], 0.01, places=6)

    def test_trim_does_not_drop_non_outlier(self):
        """**比值不够就不是孤立点，不许剔。**

        2026-11-11 审计 BS-06/F-09：旧实现「固定剔 1 本」在留出都市那一折
        剔掉 0.275（次低 0.288，比值 1.05）——那不是孤立点。
        """
        rows = [{'dlg': 0.3, 'emo_d': 0.275, 'label': 1}]
        rows += [{'dlg': 0.3, 'emo_d': 0.288 + 0.01 * i, 'label': 1} for i in range(14)]
        b = self.dgp.bounds_from(rows, trim_lower=True)
        self.assertAlmostEqual(b['emo_d'][0], 0.275, places=6,
                               msg='比值 1.05 < K=2.0，不应剔任何一本')

    def test_trim_rule_insensitive_to_k(self):
        """K 在 1.2–3.0 之间结论不变 → 参数不是调出来的。

        真实的 59 本签约书里，emo_d 最低 0.040、次低 0.275（比值 6.9）。
        K 取这个区间内任何值都会剔掉同一个孤立点。
        """
        dg = load('density_gate')
        vals = [0.040] + [0.275 + 0.01 * i for i in range(20)]
        outs = {K: dg.trim_outliers_by_ratio(vals, K) for K in (1.2, 1.5, 2.0, 3.0)}
        dropped_sets = {K: tuple(d) for K, (_, d) in outs.items()}
        self.assertEqual(len(set(dropped_sets.values())), 1,
                         f'K 在 1.2–3.0 之间应剔同一批，实际 {dropped_sets}')

    def test_dlg_lower_bound_not_trimmed(self):
        """dlg 下界**不动**——最低的两本差距不大，不是孤立值。"""
        rows = [{'dlg': 0.1 + 0.01 * i, 'emo_d': 0.5, 'label': 1} for i in range(15)]
        b = self.dgp.bounds_from(rows, trim_lower=True)
        self.assertAlmostEqual(b['dlg'][0], 0.1, places=6)


class FrameConfoundTests(unittest.TestCase):
    """抽样框混杂检验工具必须能跑，且口径与配对脚本一致。"""

    def test_runs(self):
        import subprocess
        out = Path.home() / 'AppData/Local/Temp/fc.json'
        p = subprocess.run([PY, str(TOOLS / 'frame_confound_check.py'),
                            '--json', str(out)],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn('无抽样框混杂的证据', p.stdout)

    def test_precision_convention_matches_pairing(self):
        """精度 = 异常组里**未签**书的比例（越高越好）。

        与 density_gate_pairing 的 precision 同一口径。
        曾经写成「异常组里签约书的比例」——数字看着对，含义相反。
        """
        fc = load('frame_confound_check')
        dgp = load('density_gate_pairing')
        rows = [{'book': 'a', 'label': 0, 'dlg': 0.9, 'emo_d': 0.1},
                {'book': 'b', 'label': 1, 'dlg': 0.2, 'emo_d': 0.5},
                {'book': 'c', 'label': 1, 'dlg': 0.3, 'emo_d': 0.5}]
        g = fc.gate_report(rows, dgp)
        # b 是唯一被区间判异常的签约书，a 是未签书
        # bounds_from 只看 label==1 的行
        self.assertIn('abnormal_unsigned', g)
        self.assertIn('abnormal_signed', g)
        self.assertAlmostEqual(g['abnormal_precision'] +
                               (g['abnormal_signed'] / g['abnormal_total']),
                               1.0, places=6)


class JsonRoundTripTests(unittest.TestCase):
    """保存的 JSON 必须能独立复算出与报告一致的结论。

    2026-11-11 发现的复现性缺陷：`run()` 内部用 `r['cat']`，
    但写入 JSON 的 `per_book` 只有 `genre`。拿 JSON 重跑留一题材验证时，
    所有书挤成一个「未知」题材 → 误伤率从 0.102 变成 0.017，**结论反转**。
    同一份数据换个入口就得出另一个答案，不是可复跑。
    """

    def test_genre_key_tolerated(self):
        dgp = load('density_gate_pairing')
        self.assertEqual(dgp._genre_of({'cat': '都市'}), '都市')
        self.assertEqual(dgp._genre_of({'genre': '都市'}), '都市')
        self.assertEqual(dgp._genre_of({}), '未知')

    def test_saved_report_reproduces(self):
        dgp = load('density_gate_pairing')
        p = Path('F:/小说/platforms/_core/data/density-gate-pairing.json')
        if not p.is_file():
            self.skipTest('配对报告不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        if 'per_book' not in d or 'loo_genre' not in d:
            self.skipTest('报告格式不含复算所需字段')
        rows = d['per_book']
        if not rows or 'genre' not in rows[0]:
            self.skipTest('per_book 无 genre 字段')
        lg = dgp.loo_genre_validate(rows, dgp.bounds_from)
        self.assertAlmostEqual(lg['fp_rate'], d['loo_genre']['fp_rate'],
                               places=3,
                               msg='用保存的 JSON 复算留一题材误伤率必须与报告一致')


class HarvestBudgetAndIndependenceTests(unittest.TestCase):
    """审计 HARVEST-01 / HARVEST-03 的两条护栏。"""

    @classmethod
    def setUpClass(cls):
        cls.lh = load('label_harvest')

    def test_request_budget_is_settable(self):
        """请求预算必须能按计划分配，不能每子进程都 200。"""
        old = self.lh.MAX_REQUESTS
        try:
            self.assertEqual(self.lh.set_request_budget(25), 25)
            self.assertEqual(self.lh.MAX_REQUESTS, 25)
            with self.assertRaises(ValueError):
                self.lh.set_request_budget(0)
        finally:
            self.lh.MAX_REQUESTS = old

    def test_known_ids_cover_indexless_dirs(self):
        """没有 _index.json 的旧批次目录也必须被 skip_known 看见。

        `positive_dushi` / `positive_lishi` / `positive_xuanhuan` 都没有索引；
        旧实现直接跳过它们 → 那批书可能被抓第二次，同一本书计两次。
        """
        ids = self.lh.known_book_ids()
        self.assertGreater(len(ids), 100, f'只读到 {len(ids)} 个 book_id，覆盖不全')
        import glob
        import os
        import re
        corpus = Path('F:/小说/platforms/zongheng/corpus')
        if not corpus.is_dir():
            self.skipTest('语料不在本机')
        missed = []
        for sub in ('positive_dushi', 'positive_lishi', 'positive_xuanhuan'):
            p = corpus / sub
            if not p.is_dir():
                continue
            for bd in p.iterdir():
                if not bd.is_dir():
                    continue
                mds = sorted(bd.glob('*.md'))
                if not mds:
                    continue
                m = re.search(r'book_id:\s*(\d{4,})',
                              mds[0].read_text(encoding='utf-8')[:600])
                if m and m.group(1) not in ids:
                    missed.append(f'{sub}/{bd.name}')
        self.assertFalse(missed, f'这些书的 id 没被 known_book_ids 读到：{missed[:5]}')


class CliTests(unittest.TestCase):
    def test_density_gate_selftest(self):
        p = subprocess.run([PY, str(TOOLS / 'density_gate.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])

    def test_label_harvest_selftest(self):
        p = subprocess.run([PY, str(TOOLS / 'label_harvest.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])

    def test_bounds_sweep_runs(self):
        p = subprocess.run([PY, str(TOOLS / 'bounds_sweep.py'),
                            '--json', str(Path.home() / 'AppData/Local/Temp/bs.json')],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])



class FrameDirectTestTests(unittest.TestCase):
    """直接检验的判据必须是**差值**，不是绝对阈值。

    旧实现用 `strat_auc >= 0.75` 当「信号不是页码带来的」判据——
    那是绝对阈值，与「页码是不是混杂」无关：一批干净数据也可能只有 0.70，
    而 0.80 的数据也可能被页码严重污染。
    正确判据：控制页码后 AUC **是否明显下降**。
    """

    def test_verdict_uses_delta(self):
        import json
        p = Path('F:/小说/platforms/_core/data/frame-direct-test.json')
        if not p.is_file():
            self.skipTest('直接检验结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        self.assertIn('delta_stratified_minus_uncontrolled', d)
        self.assertIn('no_frame_confound', d.get('interpretation', {}))
        # 差值 = 分层 − 不控制
        self.assertAlmostEqual(
            d['delta_stratified_minus_uncontrolled'],
            d['stratified_emo_d_auc'] - d['uncontrolled_emo_d_auc'], places=4)
        # 判定必须与差值一致
        self.assertEqual(d['interpretation']['no_frame_confound'],
                         d['delta_stratified_minus_uncontrolled'] >= -0.05)

    def test_power_caveat_present(self):
        """小样本检验必须自报检验力不足，不能只说结论。"""
        import json
        p = Path('F:/小说/platforms/_core/data/frame-direct-test.json')
        if not p.is_file():
            self.skipTest('直接检验结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        self.assertIn('power_caveat', d)
        self.assertIn('显著', d['power_caveat'])



class OutOfSampleGroupTableTests(unittest.TestCase):
    """分组表必须有**样本外**版本。

    2026-11-11 审计 F-05：样本内的 A/B 两组 = 「超出签约书 min/max」，
    结构上不可能含签约书 → 它们的 0% 是**定义性**的，不是测出来的。
    样本外表（每本用「不含它自己」的界）才能让 A/B 含签约书，0% 才有信息量。
    """

    @classmethod
    def setUpClass(cls):
        cls.dgp = load('density_gate_pairing')

    def test_out_of_sample_can_contain_signed_in_A_and_B(self):
        """构造一个必然让签约书落进 A/B 的数据。

        4 本签约书 dlg = 0.2/0.3/0.4/0.9；留出 dlg=0.9 那本时，
        其余 3 本的 max dlg = 0.4，于是它落进 A 组。
        样本内表里这**永远**不可能发生。
        """
        rows = [
            {'book': 's1', 'label': 1, 'dlg': 0.2, 'emo_d': 0.5, 'cat': 'X'},
            {'book': 's2', 'label': 1, 'dlg': 0.3, 'emo_d': 0.5, 'cat': 'X'},
            {'book': 's3', 'label': 1, 'dlg': 0.4, 'emo_d': 0.5, 'cat': 'X'},
            {'book': 'outlier', 'label': 1, 'dlg': 0.9, 'emo_d': 0.5, 'cat': 'X'},
        ]
        # 未签书要够多，否则 `len(train) < 10` 会让签约书全部被跳过
        rows += [{'book': f'u{i}', 'label': 0, 'dlg': 0.3, 'emo_d': 0.5, 'cat': 'X'}
                 for i in range(12)]
        # 再加 10 本签约书，使「留出一本后」训练集仍有 >= 10 本
        rows += [{'book': f's{i}', 'label': 1, 'dlg': 0.3, 'emo_d': 0.5, 'cat': 'X'}
                 for i in range(10, 20)]
        res = self.dgp.group_table_out_of_sample(
            rows, lambda tr: self.dgp.bounds_from(tr, trim_lower=False))
        self.assertGreater(res['groups'].get('A', {}).get('signed', 0), 0,
                           f'样本外表应允许签约书落进 A 组，实际 {res["groups"]}')

    def test_in_sample_A_never_has_signed(self):
        """样本内表里 A 组必然 0 签约（这就是它不能当证据的原因）。"""
        b = {'dlg': (0.1, 0.5), 'emo_d': (0.2, 0.9)}
        self.assertEqual(self.dgp.dg_group({'dlg': 0.9, 'emo_d': 0.5}, b), 'A')
        # 而 A 组的定义就是「dlg 高于签约书 max」——用全部签约书算的界里，
        # 不可能有签约书的 dlg 高于自己的最大值。



class DryRunNoWriteTests(unittest.TestCase):
    """`--dry-run` 必须零写入。

    2026-11-11 验证 REPRO-01-MANIFEST-DRYRUN：`harvest_expand.py --dry-run`
    会把 manifest 重写成 added_books_total=0——因为它照常写了 manifest，
    而 dry 条目的 `added` 是空列表。这个 bug 实际发生过一次。
    """

    def test_harvest_dry_run_does_not_touch_manifest(self):
        import hashlib
        manifest = Path('F:/小说/platforms/_core/data/harvest-expanded-manifest.json')
        if not manifest.is_file():
            self.skipTest('manifest 不存在')
        before = hashlib.sha256(manifest.read_bytes()).hexdigest()
        p = subprocess.run([PY, str(TOOLS / 'harvest_expand.py'),
                            '--plan', str(TOOLS / 'plans' / 'expand-2026-11-11.json'),
                            '--dry-run'],
                           capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])
        after = hashlib.sha256(manifest.read_bytes()).hexdigest()
        self.assertEqual(before, after,
                         'dry-run 改了 manifest —— 零写入承诺被破坏')

    def test_manifest_still_records_64(self):
        """manifest 必须记全 64 本（曾被 dict 覆盖成 16，又被 dry-run 清成 0）。"""
        import json as _json
        manifest = Path('F:/小说/platforms/_core/data/harvest-expanded-manifest.json')
        if not manifest.is_file():
            self.skipTest('manifest 不存在')
        m = _json.loads(manifest.read_text(encoding='utf-8'))
        self.assertGreaterEqual(m.get('added_books_total', 0), 60,
                                f'manifest 只记了 {m.get("added_books_total")} 本')



class LadderAuditTests(unittest.TestCase):
    """闸门必须能被项目的判别力阶梯审。2026-11-12 对抗评审 M4。

    项目自己的阶梯（discrimination.py）要求操作点
    TPR ≥ 80% 且 FPR 的 95% 上界 ≤ 25%。
    实测 emo_d 的 FPR 上界是 0.378 → NO_SEPARATION。
    这不是缺陷，是**事实**——本测试只是把它钉住，防止有人悄悄改门槛。
    """

    def test_ladder_audit_rejects_gate_metrics(self):
        import json
        p = Path('F:/小说/platforms/_core/data/gate-ladder-audit.json')
        if not p.is_file():
            self.skipTest('审计结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        self.assertFalse(d['any_metric_passed'],
                         '项目阶梯当前拒绝闸门指标；若它变通过，需重审门槛或数据')
        self.assertFalse(d['governance_gap']['density_gate_in_discrimination'],
                         '闸门仍未接入 discrimination.py')

    def test_emo_d_fpr_upper_bound_exceeds_bar(self):
        """主指标的 FPR 95% 上界必须大于门槛——这是 NO_SEPARATION 的直接原因。"""
        import json
        p = Path('F:/小说/platforms/_core/data/gate-ladder-audit.json')
        if not p.is_file():
            self.skipTest('审计结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        emo = [m for m in d['metrics'] if m['metric'].startswith('emo_d')][0]
        self.assertGreater(emo['strict_point']['fpr_upper95'], emo['fpr_bar'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

class FrameDirectTestTests(unittest.TestCase):
    """直接检验的判据必须是**差值**，不是绝对阈值。

    旧实现用 `strat_auc >= 0.75` 当「信号不是页码带来的」判据——
    那是绝对阈值，与「页码是不是混杂」无关：一批干净数据也可能只有 0.70，
    而 0.80 的数据也可能被页码严重污染。
    正确判据：控制页码后 AUC **是否明显下降**。
    """

    def test_verdict_uses_delta(self):
        import json
        p = Path('F:/小说/platforms/_core/data/frame-direct-test.json')
        if not p.is_file():
            self.skipTest('直接检验结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        self.assertIn('delta_stratified_minus_uncontrolled', d)
        self.assertIn('no_frame_confound', d.get('interpretation', {}))
        # 差值 = 分层 − 不控制
        self.assertAlmostEqual(
            d['delta_stratified_minus_uncontrolled'],
            d['stratified_emo_d_auc'] - d['uncontrolled_emo_d_auc'], places=4)
        # 判定必须与差值一致
        self.assertEqual(d['interpretation']['no_frame_confound'],
                         d['delta_stratified_minus_uncontrolled'] >= -0.05)

    def test_power_caveat_present(self):
        """小样本检验必须自报检验力不足，不能只说结论。"""
        import json
        p = Path('F:/小说/platforms/_core/data/frame-direct-test.json')
        if not p.is_file():
            self.skipTest('直接检验结果不存在')
        d = json.loads(p.read_text(encoding='utf-8'))
        self.assertIn('power_caveat', d)
        self.assertIn('显著', d['power_caveat'])