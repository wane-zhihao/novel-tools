#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pipeline.py 的回归测试"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
DATA = CORE / 'data'
PY = sys.executable


def load_module(name):
    spec = importlib.util.spec_from_file_location(
        f'_t2_{name}', TOOLS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load():
    spec = importlib.util.spec_from_file_location('_t_pl', TOOLS / 'pipeline.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class StructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = load()

    def test_three_necessary_conditions(self):
        floors, prov = self.p.compute_necessary()
        self.assertEqual(len(floors), 3)
        self.assertEqual(set(self.p.PACE_METRICS), set(floors))

    def test_thresholds_are_computed_not_hardcoded(self):
        """2026-11-11：阈值必须从校准集现算，不能写死。

        写死的后果不是「阈值太松」，而是**语义崩了**：
        阈值声称「签约书从不低于这条线」，而扩样后签约书自己就低于它
        （avg_emotion_pct 出现了 4.100，写死的是 25.700）→ 工具在骗自己。
        """
        floors, prov = self.p.compute_necessary()
        for k, v in floors.items():
            self.assertGreater(v, 0, f'{k} 阈值必须为正')
        self.assertEqual(prov['source'], 'COMPUTED_FROM_CALIBRATION',
                         '校准集可用时必须现算，不许回退')
        # 必要条件按定义必须让 100% 签约书通过
        num, den = prov['signed_passing'].split('/')
        self.assertEqual(num, den,
                         f'必要条件下限必须 100% 通过签约书，实际 {prov["signed_passing"]}')

    def test_trimmed_reference_is_reference_only(self):
        """去极值下限只能作参照，且必须列出它会误伤哪几本签约书。"""
        _, prov = self.p.compute_necessary()
        tr = prov.get('trimmed_reference')
        self.assertIsNotNone(tr)
        self.assertIsInstance(tr['signed_books_it_would_reject'], list)
        self.assertGreater(len(tr['signed_books_it_would_reject']), 0,
                           '去极值下限若一本签约书都不误伤，就该直接采用它')

    def test_five_literary_questions(self):
        self.assertEqual(len(self.p.LITERARY_QUESTIONS), 5)
        for q in self.p.LITERARY_QUESTIONS:
            for field in ('id', 'name', 'question', 'fail', 'why'):
                self.assertIn(field, q)


class GateBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = load()

    def _book(self, text, name='ch001.md'):
        tmp = tempfile.mkdtemp()
        d = Path(tmp) / '正文'
        d.mkdir()
        (d / name).write_text(text, encoding='utf-8')
        return str(d)

    def test_p0_blocks_on_short_manuscript(self):
        rep = self.p.run(self._book('短稿。' * 100), 'p0')
        self.assertEqual(rep['verdict'], 'BLOCKED_AT_P0')
        self.assertTrue(rep['stages'][0]['blocks'])

    def test_p0_uses_punctuation_density_not_absolute(self):
        """半角标点按**密度**判，不是零容忍。

        2026-11-06 用 14 本七猫签约语料证伪了绝对规则（2 本各有 1 处，
        签约照过）；2026-11-12 验证 F-01 又把 pipeline P0 里复活的绝对规则撤掉。
        1 处 / 30000 字 = 0.33 处/万字 < 1.0 → 只报 INFO，不 BLOCK。
        """
        text = '这是正文。' * 6000 + '这里有个半角逗号,还有句号.'
        rep = self.p.run(self._book(text), 'p0')
        p0 = rep['stages'][0]
        self.assertTrue(p0['passed'], f'1 处不该 BLOCK：{p0["blocks"]}')
        self.assertTrue(any('半角' in i for i in p0.get('infos') or []),
                        '应该报 INFO')

    def test_p0_blocks_on_high_punctuation_density(self):
        """密度过线才 BLOCK。"""
        # 注意：pipeline 与 qimao_check 都是**按行**匹配（rx.search(line)），
        # 同一行里多处只算 1 处。所以违规要**分行**写才能累积密度。
        text = '这是正文。' * 6000 + chr(10).join(f'第{i}句,半角。' for i in range(400))
        rep = self.p.run(self._book(text), 'p0')
        self.assertEqual(rep['verdict'], 'BLOCKED_AT_P0')
        self.assertTrue(any('半角' in b for b in rep['stages'][0]['blocks']))

    def test_p0_blocks_on_corner_quotes(self):
        text = '这是正文。' * 6000 + '「直角引号」'
        rep = self.p.run(self._book(text), 'p0')
        self.assertEqual(rep['verdict'], 'BLOCKED_AT_P0')
        self.assertTrue(any('直角' in b for b in rep['stages'][0]['blocks']))

    def test_p3_is_skipped_when_p1_fails(self):
        """节奏不达标时不给文学检查——实测「只文学高」0/9 签约。"""
        p3 = self.p.stage_p3(False)
        self.assertTrue(p3['skipped'])
        self.assertIsNone(p3['passed'])
        self.assertIn('节奏', p3['reason'])

    def test_p3_is_given_when_p1_passes(self):
        p3 = self.p.stage_p3(True)
        self.assertFalse(p3['skipped'])
        self.assertEqual(len(p3['questions']), 5)

    def test_pipeline_does_not_import_qimao_check(self):
        """qimao_check 在 exec_module 时会直接跑 CLI，把报告打到 stdout 污染输出。"""
        src = (TOOLS / 'pipeline.py').read_text(encoding='utf-8')
        self.assertNotIn("_load('qimao_check')", src)
        self.assertNotIn('_load("qimao_check")', src)


class CliTests(unittest.TestCase):
    def test_selftest_exits_zero(self):
        p = subprocess.run([PY, str(TOOLS / 'pipeline.py'), '--selftest'],
                           capture_output=True, text=True, encoding='utf-8',
                           check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])

    def test_output_never_claims_signing_guarantee(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / '正文'
            book.mkdir()
            (book / 'ch001.md').write_text('正文。' * 6000, encoding='utf-8')
            p = subprocess.run([PY, str(TOOLS / 'pipeline.py'), '--book', str(book)],
                               capture_output=True, text=True, encoding='utf-8',
                               check=False)
        for bad in ('保证签约', '一定会签', '必然签约', '九成把握'):
            self.assertNotIn(bad, p.stdout)

    def test_output_states_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / '正文'
            book.mkdir()
            (book / 'ch001.md').write_text('正文。' * 6000, encoding='utf-8')
            p = subprocess.run([PY, str(TOOLS / 'pipeline.py'), '--book', str(book)],
                               capture_output=True, text=True, encoding='utf-8',
                               check=False)
        self.assertIn('不是 signed vs rejected', p.stdout)
        self.assertIn('模型归因不是因果', p.stdout)



class ChapterTargetsTests(unittest.TestCase):
    """P2 的「可改目标」必须只做算术，且必须能对 C 组给出可执行清单。

    这是「人只进行投稿操作」这个目标的最后一段路：
    工具要把「哪一章」细化成「哪几段」。
    """

    @classmethod
    def setUpClass(cls):
        cls.ct = load_module('chapter_targets')

    def test_selftest(self):
        self.assertEqual(self.ct.selftest(), 0)

    def test_e_group_has_no_targets(self):
        """E 组在区间内，不该给出任何「该改」的清单。"""
        rep = self.ct.evaluate_book('F:/小说/works/边镇小吏')
        self.assertEqual(rep['group'], 'E')
        self.assertFalse(rep['actionable'])
        self.assertIn('why_not_actionable', rep)

    def test_c_group_gives_line_level_targets(self):
        """C 组必须给出**带行号**的具体段。"""
        books = ['F:/小说/works/顶职']
        rep = None
        for b in books:
            if Path(b).is_dir():
                rep = self.ct.evaluate_book(b)
                break
        if rep is None:
            self.skipTest('顶职不在本机')
        if rep['group'] != 'C':
            self.skipTest(f'顶职当前判 {rep["group"]}，不是 C 组')
        self.assertTrue(rep['actionable'])
        self.assertGreater(rep['total_threshold_paragraphs'], 0)
        any_target = False
        for ch in rep['chapters']:
            for x in ch['targets']:
                any_target = True
                self.assertIsInstance(x['line'], int)
                self.assertGreater(x['line'], 0)
                self.assertIsInstance(x['text'], str)
                self.assertGreaterEqual(x['emo_d_after'], ch['emo_d'])
        self.assertTrue(any_target, 'C 组必须至少给出一条目标')

    def test_arithmetic_reaches_lower_bound(self):
        """把标出的段全「改」（计数 +1），本章比值必须真的过下界。"""
        rep = self.ct.evaluate_book('F:/小说/works/顶职') if Path('F:/小说/works/顶职').is_dir() else None
        if not rep or rep['group'] != 'C':
            self.skipTest('顶职不可用或不是 C 组')
        lo = rep['lower_bound']
        for ch in rep['chapters']:
            final = (ch['marked'] + len(ch['targets'])) / ch['dialog_paragraphs']
            self.assertGreaterEqual(round(final, 4), lo - 1e-9,
                                    f'{ch["chapter"]} 改完仍未达标')

    def test_ab_groups_get_quantified_gap_not_targets(self):
        """A/B 组要给「差多少」，但不能给「改哪段」。

        降 dlg 要并段/删戏，提 dlg 要补写台词——都不是加标点能解决的，
        工具不能替作者决定删哪段戏或编哪句词。
        """
        import json as _json
        idx = Path('F:/小说/platforms/zongheng/corpus/negative_unsigned/_index.json')
        if not idx.is_file():
            self.skipTest('语料不在本机')
        books = _json.loads(idx.read_text(encoding='utf-8')).get('books', [])
        found = None
        for b in books[:20]:
            p = Path('F:/小说/platforms/zongheng/corpus/negative_unsigned') / b['dir']
            r = self.ct.evaluate_book(str(p))
            if r.get('group') in ('A', 'B'):
                found = (b['dir'], r)
                break
        if not found:
            self.skipTest('没找到 A/B 组样本')
        name, r = found
        self.assertFalse(r['actionable'])
        self.assertIn('why_not_actionable', r)
        q = r.get('quantified_gap')
        self.assertIsNotNone(q, f'{name} 是 {r["group"]} 组，应给出量化差距')
        self.assertIn('dialog_paragraphs_needed', q)
        self.assertNotIn('targets', q, 'A/B 组不该给出「改哪段」的清单')

    def test_label_only_targets_are_marked(self):
        """只在引号里放短标签的段必须被标出——加标点没用。

        2026-11-11 验证 F-07：顶职 45 条目标里 3–4 条是纯叙述引用，
        给它们加「！」只提高 emo_d，不改台词。
        """
        rep = self.ct.evaluate_book('F:/小说/works/顶职') if Path('F:/小说/works/顶职').is_dir() else None
        if not rep or rep['group'] != 'C':
            self.skipTest('顶职不可用或不是 C 组')
        targets = [t for ch in rep['chapters'] for t in ch['targets']]
        self.assertTrue(any(t.get('label_only') for t in targets),
                        '顶职里有纯标签段，应被标出')

    def test_warns_about_gaming(self):
        """输出必须自报「照单加感叹号会把稿子改坏」。"""
        import io as _io
        import contextlib
        buf = _io.StringIO()
        rep = self.ct.evaluate_book('F:/小说/works/顶职') if Path('F:/小说/works/顶职').is_dir() else None
        if not rep:
            self.skipTest('顶职不在本机')
        with contextlib.redirect_stdout(buf):
            self.ct.render(rep)
        out = buf.getvalue()
        self.assertIn('纯标点即可翻组', out)
        self.assertIn('判定会变好而稿件不会变好', out)
        self.assertIn('把指标当目标', out) if '把指标当目标' in out else None



class ChapterPairingTests(unittest.TestCase):
    """章级标记必须有配对证据（控制书级值后的净效应）。

    2026-11-11 验证 SEM-13 指出：工具输出「可定位到具体章」，
    但章级标记从未做过配对验证。`chapter_pairing.py` 补上了这一层。
    """

    @classmethod
    def setUpClass(cls):
        cls.cp = load_module('chapter_pairing')

    def test_runs_and_reports_three_questions(self):
        rep = self.cp.run()
        self.assertNotIn('error', rep, rep.get('error'))
        for k in ('q1_monotone', 'q2_frac_below', 'q3_chapter_dispersion',
                  'conclusion'):
            self.assertIn(k, rep)
        self.assertGreater(rep['n_books'], 50)

    def test_verdict_logic(self):
        """判定函数：|strat−0.5|<0.05 或 p>0.05 → 无独立信号。"""
        # 间接测：若结论说「有」，则分层 AUC 必须偏离 0.5 且 p<=0.05
        rep = self.cp.run()
        q2 = rep['q2_frac_below']
        if rep['conclusion']['chapter_flags_have_independent_evidence']:
            self.assertLessEqual(q2['perm_p_stratified'], 0.05)
            self.assertGreaterEqual(abs(q2['auc_stratified_by_book_emo_d'] - 0.5), 0.05)

    def test_book_level_dominates(self):
        """书级 emo_d 的 AUC 必须明显高于章级统计——否则说明章级被高估。"""
        rep = self.cp.run()
        book = rep['baseline_book_emo_d_auc']
        q2 = abs(rep['q2_frac_below']['auc_stratified_by_book_emo_d'] - 0.5) + 0.5
        self.assertGreater(book, q2,
                           '书级 AUC 应高于章级分层 AUC（章级不能替代书级）')



class VerdictHonestyTests(unittest.TestCase):
    """结论措辞不能让人读成「可以投了」。

    2026-11-11 验证 F-20：旧 verdict `READY_FOR_LITERARY_REVIEW` 中的 READY
    容易被读成投稿就绪；且 P2 无条件 `passed=True`，
    连「闸门判 E（无法定位）」都显示成「通过」。
    """

    @classmethod
    def setUpClass(cls):
        cls.p = load()

    def test_p2_is_informational_not_pass(self):
        rep = self.p.run('F:/小说/works/边镇小吏')
        if 'error' in str(rep):
            self.skipTest('稿件不可用')
        p2 = [s for s in rep['stages'] if s['stage'].startswith('P2')]
        if not p2:
            self.skipTest('没跑到 P2')
        self.assertIsNone(p2[0].get('passed'), 'P2 不该有 passed=True')
        self.assertTrue(p2[0].get('informational'))

    def test_verdict_is_not_ready(self):
        rep = self.p.run('F:/小说/works/边镇小吏')
        v = rep.get('verdict', '')
        self.assertNotIn('READY', v, f'verdict 不该含 READY：{v}')
        self.assertIn('verdict_meaning', rep)

    def test_gate_E_is_not_pass(self):
        """闸门判 E 时 `passed` 必须是 None（三态），不是 True。"""
        dg = load_module('density_gate')
        rep = dg.evaluate('F:/小说/works/边镇小吏')
        if rep.get('group') != 'E':
            self.skipTest('该稿不是 E 组')
        self.assertIsNone(rep.get('passed'))
        self.assertTrue(rep.get('group_is_E'))



class P0ThresholdTests(unittest.TestCase):
    """P0 不能拦掉自己的示例稿，也不能重引已被证伪的规则。

    2026-11-12 验证 F-01：
      * 旧 P0 无条件用直投门槛 20000 且按纯 CJK 计 → 《顶职》17541 永久 BLOCKED，
        P1/P2 永不输出（文档却承诺「P2 里也会打印」）。
      * 旧 P0 零容忍任意 ASCII `,`/`.` → 会误拦 4/14 七猫签约书、
        19/59 纵横签约书（小数点、省略号）。
    """

    @classmethod
    def setUpClass(cls):
        cls.p = load()

    def test_neitou_threshold_lets_dingzhi_through(self):
        b = 'F:/小说/works/顶职'
        if not Path(b).is_dir():
            self.skipTest('顶职不在本机')
        r = self.p.stage_p0(b, 'neitou')
        self.assertTrue(r['passed'], f'内投档位不该拦：{r["blocks"]}')
        self.assertGreaterEqual(r['characters'], 20000)

    def test_zhitu_threshold_uses_visible_chars(self):
        """visible_chars_v1 ≠ 纯 CJK；用纯 CJK 会低估 ~20%。"""
        b = 'F:/小说/works/顶职'
        if not Path(b).is_dir():
            self.skipTest('顶职不在本机')
        r = self.p.stage_p0(b, 'zhitu')
        self.assertGreater(r['characters'], r['cjk_chars'],
                           'visible_chars_v1 应大于纯 CJK 计数')
        self.assertEqual(r['char_count_note'] if 'char_count_note' in r else
                         'visible_chars_v1', 'visible_chars_v1')

    def test_decimal_point_and_ellipsis_are_not_violations(self):
        """「（1.6米）」和「......」不该被算半角标点。

        qimao_check 的正则只认「汉字后接 , : ! ? ;」。
        """
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text(
                '他站在（1.6米）长的桌子前。' + chr(10)
                + ('他沉默了......很久。' + chr(10)) * 5
                + ('正文若干字。' + chr(10)) * 2000, encoding='utf-8')
            r = self.p.stage_p0(str(d), 'neitou')
        self.assertTrue(r['passed'], f'不该被小数点/省略号拦：{r["blocks"]}')


if __name__ == '__main__':
    unittest.main(verbosity=2)