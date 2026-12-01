#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""submission_snapshot.py / submission_ledger.py 的回归测试

这两条是 G4（真实投稿校准）的唯一通路。它们的硬约束必须被测试锁死：
  * 快照不可变（稿件变了不许覆盖）
  * 样本量 < 10 的组不报率
  * 没有签约结果时判定 NO_POSITIVE_OUTCOMES，不许假装有校准曲线
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PY = sys.executable


def load(name):
    spec = importlib.util.spec_from_file_location(f'_t_{name}', TOOLS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FingerprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ss = load('submission_snapshot')

    def test_fingerprint_changes_with_content(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text('第一段。\n第二段。\n', encoding='utf-8')
            fp1 = self.ss.fingerprint(str(d))
            (d / 'ch001.md').write_text('第一段。\n第二段改了。\n', encoding='utf-8')
            fp2 = self.ss.fingerprint(str(d))
            self.assertNotEqual(fp1['book_sha256'], fp2['book_sha256'])

    def test_fingerprint_stable_for_same_content(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text('一样的内容。\n', encoding='utf-8')
            a = self.ss.fingerprint(str(d))
            b = self.ss.fingerprint(str(d))
            self.assertEqual(a['book_sha256'], b['book_sha256'])


class SnapshotImmutabilityTests(unittest.TestCase):
    """快照是证据，绝不能被覆盖。"""

    def test_same_content_same_snapshot_ok(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text('\n'.join(['第%d段。' % i for i in range(40)]),
                                        encoding='utf-8')
            snapdir = Path(t) / 'snaps'
            cmd = [PY, str(TOOLS / 'submission_snapshot.py'),
                   '--book', str(d), '--platform', 'qimao',
                   '--snapshot-id', 'test-snap', '--dir', str(snapdir)]
            p1 = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', check=False)
            self.assertEqual(p1.returncode, 0, p1.stderr[-500:])
            p2 = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', check=False)
            self.assertEqual(p2.returncode, 0)
            self.assertIn('稿件未变', p2.stdout)

    def test_changed_content_refuses_overwrite(self):
        """稿件改了却用同一个 snapshot-id → **必须拒绝**。"""
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / '正文'
            d.mkdir()
            ch = d / 'ch001.md'
            ch.write_text('\n'.join(['甲%d。' % i for i in range(40)]), encoding='utf-8')
            snapdir = Path(t) / 'snaps'
            cmd = [PY, str(TOOLS / 'submission_snapshot.py'),
                   '--book', str(d), '--platform', 'qimao',
                   '--snapshot-id', 'test-snap', '--dir', str(snapdir)]
            subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', check=False)
            before = (snapdir / 'test-snap.json').read_text(encoding='utf-8')
            ch.write_text('\n'.join(['乙%d。' % i for i in range(40)]), encoding='utf-8')
            p2 = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', check=False)
            self.assertEqual(p2.returncode, 2, '稿件变了必须 rc=2，不许静默覆盖')
            self.assertIn('不覆盖', p2.stdout)
            after = (snapdir / 'test-snap.json').read_text(encoding='utf-8')
            self.assertEqual(before, after, '快照文件内容必须原封不动')

    def test_snapshot_records_gate_semantics(self):
        """快照必须逐字写清「不是签约预测」，防止日后被当成 90% 的证据。"""
        ss = load('submission_snapshot')
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / '正文'
            d.mkdir()
            (d / 'ch001.md').write_text('\n'.join(['第%d段。' % i for i in range(40)]),
                                        encoding='utf-8')
            rec = ss.build(str(d), 'qimao', title='测试书', sid='x')
        self.assertIn('不是签约预测', rec['gate_semantics'])
        self.assertIn('signed vs unsigned', rec['gate_semantics'])
        self.assertIn('未签约 ≠ 被拒', rec['gate_semantics'])


class LedgerCalibrationTests(unittest.TestCase):
    """账本的硬约束：样本不足不报率；没有签约结果不许算校准曲线。"""

    @classmethod
    def setUpClass(cls):
        cls.sl = load('submission_ledger')

    def test_no_signed_outcomes_yields_no_positive_outcomes(self):
        pairs = [{'work': 'A', 'result': 'rejected', 'tool_group': 'C'}]
        cal = self.sl.calibration(pairs)
        self.assertIsNone(cal['C']['signed_rate'])
        self.assertIn('样本不足', cal['C']['signed_rate_note'])

    def test_below_min_n_never_reports_rate(self):
        pairs = [{'work': f'w{i}', 'result': 'signed', 'tool_group': 'E'}
                 for i in range(self.sl.MIN_N_FOR_RATE - 1)]
        cal = self.sl.calibration(pairs)
        self.assertIsNone(cal['E']['signed_rate'],
                          'n < MIN_N_FOR_RATE 时不许报率')

    def test_at_min_n_reports_rate(self):
        pairs = [{'work': f'w{i}', 'result': 'signed', 'tool_group': 'E'}
                 for i in range(self.sl.MIN_N_FOR_RATE)]
        cal = self.sl.calibration(pairs)
        self.assertAlmostEqual(cal['E']['signed_rate'], 1.0)

    def test_run_status_without_positives(self):
        """真实账本里 0 条签约 → 必须判 NO_POSITIVE_OUTCOMES。"""
        rep = self.sl.run()
        if rep['n_signed_outcomes'] == 0:
            self.assertEqual(rep['verdict']['status'], 'NO_POSITIVE_OUTCOMES')
            self.assertIn('无法算校准曲线', rep['verdict']['note'])

    def test_hard_limits_present(self):
        rep = self.sl.run()
        self.assertTrue(any('样本不足' in h or '样本量' in h
                            for h in rep['hard_limits']))
        self.assertTrue(any('signed vs rejected' in h for h in rep['hard_limits']))


class MatchTests(unittest.TestCase):
    """配对：书名匹配要报出依据，没有快照的结果要显式标出。"""

    @classmethod
    def setUpClass(cls):
        cls.sl = load('submission_ledger')

    def test_missing_snapshot_is_explicit(self):
        snaps = []
        outs = [{'id': 'o1', 'work': '某书', 'result': 'rejected',
                 'platform': 'qimao'}]
        pairs, unmatched = self.sl.match(snaps, outs)
        self.assertEqual(len(pairs), 1)
        self.assertIsNone(pairs[0]['snapshot_id'])
        self.assertEqual(pairs[0]['match_basis'], 'NONE')

    def test_title_match_reports_basis(self):
        snaps = [{'snapshot_id': 's1', 'title': '某书',
                  'book_path': '/x/某书', 'tool_output': {'density_gate': {'group': 'C'}},
                  '_file': 's1.json'}]
        outs = [{'id': 'o1', 'work': '某书', 'result': 'rejected',
                 'platform': 'qimao'}]
        pairs, _ = self.sl.match(snaps, outs)
        self.assertEqual(pairs[0]['match_basis'], 'TITLE')
        self.assertEqual(pairs[0]['tool_group'], 'C')

    def test_corpus_batches_are_skipped(self):
        """语料批次（书名以「（」开头）不是单本投稿，不参与配对。"""
        outs = [{'id': 'c1', 'work': '（语料 14 本）', 'result': 'signed',
                 'platform': 'qimao'}]
        pairs, _ = self.sl.match([], outs)
        self.assertEqual(len(pairs), 0)



class LedgerGuardTests(unittest.TestCase):
    """2026-11-11 验证抓到的三条账本缺陷。"""

    @classmethod
    def setUpClass(cls):
        cls.sl = load('submission_ledger')

    def test_zero_positives_forces_rate_none(self):
        """全局 0 条签约 → 所有组强制 signed_rate=None，不许打印 0%。

        SEM-03 实测：12 条拒稿的组会打印 `→ 0%`——
        那个 0% 不是「实测签约率」，是「这批里没有签约样本」。
        """
        pairs = [{'work': f'w{i}', 'result': 'rejected', 'tool_group': 'C'}
                 for i in range(15)]
        cal = self.sl.calibration(pairs, n_signed_global=0)
        self.assertIsNone(cal['C']['signed_rate'])
        self.assertIn('全局无签约结果', cal['C']['signed_rate_note'])

    def test_zero_matched_pairs_is_not_computable(self):
        """有结果但 0 条匹配 → 必须 NO_MATCHED_PAIRS，不许 COMPUTABLE。"""
        rep = self.sl.run()
        if rep['n_matched_pairs'] == 0 and rep['n_outcomes'] > 0:
            self.assertEqual(rep['verdict']['status'], 'NO_MATCHED_PAIRS')

    def test_snapshot_after_outcome_is_flagged(self):
        """快照晚于结果日期必须被标出（事后回填 ≠ 预测）。"""
        snaps = [{'snapshot_id': 's1', 'title': '书A', 'book_path': '/x/书A',
                  '_file': 's1.json', 'created_at': '2026-11-11T06:00:00',
                  'tool_output': {'density_gate': {'group': 'C'}}}]
        outs = [{'id': 'o1', 'work': '书A', 'result': 'rejected',
                 'platform': 'qimao', 'date': '2026-10-28'}]
        pairs, _ = self.sl.match(snaps, outs)
        self.assertTrue(pairs[0]['snapshot_created_after_outcome'],
                        '快照 11-11 晚于结果 10-28，必须标记')



class PlatformMismatchTests(unittest.TestCase):
    """跨平台时闸门必须自报「组别不可移植」。

    2026-11-12 实测：七猫 14 本签约书 dlg 全 ≤ 0.417，纵横到 0.594。
    同一稿子用两组界给出**不同组别**：
      《顶职》纵横判 C、七猫界判 A
      《边镇小吏》纵横判 E、七猫界判 A
    所以对非纵横稿，组别不能当结论。
    """

    @classmethod
    def setUpClass(cls):
        cls.dg = load('density_gate')

    def test_zongheng_has_no_warning(self):
        r = self.dg.evaluate('F:/小说/works/顶职', platform='zongheng')
        self.assertIsNone(r.get('platform_warning'))

    def test_qimao_is_refused_not_warned(self):
        """跨平台从「警告」改为「拒绝」——2026-11-12 对抗评审（两位评委同判）。

        旧实现打印警告但照样给组别 + 组签约占比。
        实测组别会翻转（《顶职》纵横 C / 七猫 A），而七猫侧无任何负类。
        **给一个带百分比的组别比不给更糟。**
        """
        r = self.dg.evaluate('F:/小说/works/顶职', platform='qimao')
        self.assertEqual(r.get('verdict'), 'NOT_CALIBRATED_FOR_PLATFORM')
        self.assertIsNone(r.get('group'), '不得给出组别')
        self.assertIsNone(r.get('group_signing_rate'), '不得给出组签约占比')
        w = r.get('platform_warning') or ''
        self.assertIn('拒绝', w)
        self.assertIn('七猫', w)

    def test_group_can_flip_across_platforms(self):
        """把这条实测写进测试：跨平台组别会翻转。"""
        import glob
        import os
        qm = []
        root = 'F:/小说/platforms/qimao/corpus'
        if not Path(root).is_dir():
            self.skipTest('七猫语料不在本机')
        for sub in ('positive', 'positive_niandai'):
            for d in glob.glob(os.path.join(root, sub, '*')):
                if not os.path.isdir(d):
                    continue
                ps = []
                for p in sorted(glob.glob(os.path.join(d, '*.md'))):
                    ps.extend(self.dg._paragraphs(p))
                den = self.dg.density(ps)
                if den:
                    qm.append(den)
        if len(qm) < 10:
            self.skipTest('七猫语料不足')
        qb = {'dlg': (min(x['dlg'] for x in qm), max(x['dlg'] for x in qm)),
              'emo_d': (min(x['emo_d'] for x in qm), max(x['emo_d'] for x in qm))}
        zb = self.dg.signed_bounds()
        den = self.dg.book_density('F:/小说/works/边镇小吏')
        if not den:
            self.skipTest('稿件不可用')
        gz = self.dg.classify(den, zb)[0]
        gq = self.dg.classify(den, qb)[0]
        self.assertNotEqual(gz, gq,
                            f'预期两平台组别不同，实际都是 {gz}')


if __name__ == '__main__':
    unittest.main(verbosity=2)