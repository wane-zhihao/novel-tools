#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判别力验证器 discrimination.py 的回归测试。

测的是「这台机器交出来的东西可不可信」，不是实现的镜像：
  (a) 可复算：同一份样本登记跑两次 build_report('qimao', ...)，落盘 JSON 数据必须完全相等；
  (b) 覆盖闸门：qimao 报告 metrics[] 的 gate_id 集合 == qimao/harness/gates.json 的 gates[].id
      集合，每个 verdict 落在四档判定阶梯上，且报告里确实带着逐章行、逐章原始值与书数；
  (c) 数字可手工复算：current_behavior 的 pos_false_kill_rate / neg_hit_rate 由本文件
      直接用 chapter_values[].gate_status 重新数一遍，必须和 metrics[] 报出来的一致；
  (d) 阶梯不越级：书数不够（拒稿书<3 或签约书<6）时，任何指标都不许出现
      SAMPLES_PASSED_PENDING_LEDGER。
zongheng / fanqie 不重跑全量（一次 qimao gather 实测约 3 秒，本文件最多跑两次），
只断言已落盘的 harness/discrimination-report.json：存在、可解析、fanqie 全部
NOT_COMPUTABLE_NO_SAMPLES。

刻意不用 discrimination.py 的模块常量当期望（门槛写死为对外承诺的 3/6，探针清单写死
为六项）：实现里悄悄调门槛或删探针时，本测试要响，而不是跟着改口径。

运行（工作目录 = 仓库根）：python platforms/_core/tools/test_discrimination.py
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent          # platforms/_core/tools
CORE_DIR = TOOLS_DIR.parent                           # platforms/_core
PLATFORMS_DIR = CORE_DIR.parent                       # platforms/
SAMPLES_JSON = CORE_DIR / 'data' / 'samples.json'

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import discrimination  # noqa: E402  （import 时把 stdout/stderr 重配成 UTF-8）

# 判定阶梯，按从严到宽的顺序。写死在这里是有意的：这是对外承诺的四档，
# 工具哪天自己加档或改名，测试就该响。
VERDICT_LADDER = (
    'NOT_COMPUTABLE_NO_SAMPLES',
    'UNVERIFIED_INSUFFICIENT_INDEPENDENCE',
    'NO_SEPARATION',
    'SAMPLES_PASSED_PENDING_LEDGER',
)
PASSED = 'SAMPLES_PASSED_PENDING_LEDGER'
JUDGED = ('pass', 'fail')


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def qimao_gates():
    return read_json(PLATFORMS_DIR / 'qimao' / 'harness' / 'gates.json')['gates']


def gate_ids_in_report(report):
    return {m['gate_id'] for m in report['metrics']
            if m.get('kind') == 'gate' and 'gate_id' in m}


def metric_by_gate(report, gate_id):
    return next((m for m in report['metrics'] if m.get('gate_id') == gate_id), None)


def recompute_behavior(report, gate_id):
    """只数 chapter_values 的 gate_status，独立得出误杀率/命中率（不看 metrics[]）。

    分母只算「真判过的行」（pass/fail）：insufficient_sample、skipped、missing_metric
    既不算被误杀也不算命中，与现行口径一致。
    """
    out = {}
    for role, label in (('positive', 'pos_false_kill_rate'), ('negative', 'neg_hit_rate')):
        rows = [cv for cv in report['chapter_values'] if cv['role'] == role]
        judged = [cv for cv in rows
                  if cv.get('gate_status', {}).get(gate_id) in JUDGED]
        failed = [cv for cv in judged if cv['gate_status'][gate_id] == 'fail']
        out[label] = round(len(failed) / len(judged), 3) if judged else None
        out[role + '_rows'] = len(rows)
        out[role + '_judged'] = len(judged)
        out[role + '_failed'] = len(failed)
    return out


class QimaoReportTests(unittest.TestCase):
    """跑一次全量 gather 建报告，其余用例共用；可复算用例再跑第二次做比对。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.cfg = read_json(SAMPLES_JSON)
        cls.run1_path = os.path.join(cls.tmp.name, 'qimao-run1.json')
        rc = discrimination.build_report('qimao', cls.cfg, cls.run1_path)
        assert rc == 0, f'build_report(qimao) 退出码应为 0，实际 {rc}'
        assert os.path.isfile(cls.run1_path), 'build_report 没有落盘报告'
        cls.report = read_json(cls.run1_path)

    # (a) 确定性 / 可复算
    def test_rerun_on_same_samples_yields_identical_report(self):
        run2 = os.path.join(self.tmp.name, 'qimao-run2.json')
        self.assertEqual(discrimination.build_report('qimao', self.cfg, run2), 0)
        with open(self.run1_path, 'rb') as f:
            b1 = f.read()
        with open(run2, 'rb') as f:
            b2 = f.read()
        self.assertEqual(b1, b2, '同一份 samples.json 两次 build_report 落盘不是逐字节一致')
        first, second = json.loads(b1.decode('utf-8')), json.loads(b2.decode('utf-8'))
        # (a2) 版本指纹：64 hex，重跑一致，不含时钟
        fp1, fp2 = first.get('inputs_fingerprint'), second.get('inputs_fingerprint')
        self.assertIsNotNone(fp1, '报告缺 inputs_fingerprint 顶层字段')
        self.assertRegex(fp1, r'^[0-9a-f]{64}$')
        self.assertEqual(fp1, fp2, 'inputs_fingerprint 重跑不一致')
        self.assertEqual(len(first['chapter_values']), len(second['chapter_values']))

    # (b) 报告覆盖 gates.json 全部闸门，每项都在阶梯上，且带着真实行与真实值
    def test_report_covers_every_gate_configured_for_qimao(self):
        gates = qimao_gates()
        configured = {g['id'] for g in gates}
        self.assertTrue(configured, 'qimao/harness/gates.json 里没有闸门，测试前提不成立')
        self.assertEqual(gate_ids_in_report(self.report), configured,
                         '报告 metrics[] 的 gate_id 集合与 gates.json 的 gates[].id 集合不一致')

        names = [m['metric'] for m in self.report['metrics']]
        self.assertEqual(len(names), len(set(names)), '同一指标在 metrics[] 里出现了两条')
        # 探针清单写死为对外承诺的二十九项：
        #   6 既有 + 6 开篇钩子（2026-11-06）+ 8 工法维度（craft_probe）
        #   + 9 AI 味规则（ai_tell_probe，2026-11-09）。
        # 新增探针必须同步改这里——这是有意的摩擦。
        # 实现里删探针会在这里响；新增探针必须同步改这里——这是有意的摩擦。
        expected_probes = {
            'emotion_intensity_percent', 'tail_burst', 'rhetorical_questions',
            'short_ratio_at_chapter_end', 'strong_pattern_match_count', 'weak_signal_count',
            'opening_char_to_name', 'opening_char_to_event', 'first_conflict_sent_idx',
            'first_sentence_action', 'opening_dialog_ratio', 'setup_only_run',
            'psych_tell_per_1000', 'speech_tag_ratio', 'bare_speech_tag_ratio',
            'action_beat_per_1000', 'simile_per_1000', 'abstract_per_1000',
            'para_len_cv', 'sent_len_cv',
            'dash_per_10k', 'de_very_adj_per_10k', 'body_part_per_10k',
            'vague_simile_per_10k', 'sensory_inward_per_10k', 'slop_adverb_per_10k',
            'sound_rhetoric_per_10k', 'ai_default_name_per_10k', 'sentence_len_sd',
        }
        got_probes = {m['metric'] for m in self.report['metrics'] if m.get('kind') == 'probe'}
        self.assertEqual(got_probes, expected_probes, '探针指标条目与对外承诺的二十九项不符')

        for m in self.report['metrics']:
            self.assertIn(m['verdict'], VERDICT_LADDER,
                          f"{m['metric']} 的 verdict 不在四档阶梯上：{m['verdict']}")
            self.assertGreater(m['pos_books'], 0, f"{m['metric']} 正例书数为 0")
            self.assertGreater(m['neg_books'], 0, f"{m['metric']} 反例书数为 0")

        counts = self.report['counts']
        self.assertGreater(counts['positive_books'], 0)
        self.assertGreater(counts['negative_books'], 0)
        self.assertGreater(len(self.report['chapter_values']), 0)
        self.assertEqual(counts['positive_chapters'],
                         sum(1 for cv in self.report['chapter_values'] if cv['role'] == 'positive'))
        self.assertEqual(counts['negative_chapters'],
                         sum(1 for cv in self.report['chapter_values'] if cv['role'] == 'negative'))
        # 逐章行确实带着可核对的原始值与逐闸门判定
        for cv in self.report['chapter_values'][:5]:
            self.assertIn(cv['role'], ('positive', 'negative'))
            self.assertTrue(cv['values'], f"{cv['file']} 没有逐章原始值")
            self.assertEqual(set(cv['gate_status']), configured,
                             f"{cv['file']} 的 gate_status 没覆盖全部闸门")

    # (c) 现算的命中/误杀能从 chapter_values 手工复算（覆盖 qimao 全部 9 道闸门，≥3）
    def test_hit_and_false_kill_rates_are_recomputable_from_chapter_values(self):
        configured = sorted(g['id'] for g in qimao_gates())
        self.assertGreaterEqual(len(configured), 3, '闸门数少于 3，本用例没有覆盖意义')

        any_false_kill = False
        for gate_id in configured:
            m = metric_by_gate(self.report, gate_id)
            self.assertIsNotNone(m, f'{gate_id} 在报告 metrics[] 中没有对应条目')
            cb = m.get('current_behavior')
            self.assertIsNotNone(cb, f'{gate_id} 缺 current_behavior（现行区间行为没算出来）')
            rec = recompute_behavior(self.report, gate_id)
            self.assertEqual(cb.get('pos_false_kill_rate'), rec['pos_false_kill_rate'],
                             f'{gate_id} 误杀率与逐章 gate_status 手工复算不一致：'
                             f"报告 {cb.get('pos_false_kill_rate')} vs 复算 "
                             f"{rec['positive_failed']}/{rec['positive_judged']}")
            self.assertEqual(cb.get('neg_hit_rate'), rec['neg_hit_rate'],
                             f'{gate_id} 命中率与逐章 gate_status 手工复算不一致：'
                             f"报告 {cb.get('neg_hit_rate')} vs 复算 "
                             f"{rec['negative_failed']}/{rec['negative_judged']}")
            # 没判过的行数也要对得上（报告把 0 写成 null），否则分母可能被悄悄缩小
            unjudged = rec['positive_rows'] - rec['positive_judged']
            self.assertEqual(cb.get('pos_not_judged'), unjudged or None,
                             f'{gate_id} pos_not_judged 与复算的未判行数 {unjudged} 不符')
            # 分母 + 未判 = 全部正例行，没有行从统计里消失
            self.assertEqual(rec['positive_judged'] + (cb.get('pos_not_judged') or 0),
                             rec['positive_rows'], f'{gate_id} 正例分母漂移')
            if rec['pos_false_kill_rate']:
                any_false_kill = True

        # 复算机制不是空转：现行区间在签约样本上确实存在误杀，否则 0 == 0 恒成立
        self.assertTrue(any_false_kill,
                        '所有闸门误杀率复算都是 0，本用例退化成空比对；'
                        '要么样本变了，要么 gate_status 没写进报告')

    # (c2) AUC 从 chapter_values 手工复算（朴素嵌套循环，不借实现里的函数）
    def test_auc_is_recomputable_from_chapter_values(self):
        for key, gate in (('emotion_intensity_percent', None), ('dialog_ratio', None)):
            pos = [cv['values'][key] for cv in self.report['chapter_values']
                   if cv['role'] == 'positive' and cv['values'].get(key) is not None]
            neg = [cv['values'][key] for cv in self.report['chapter_values']
                   if cv['role'] == 'negative' and cv['values'].get(key) is not None]
            self.assertTrue(pos and neg)
            gt = sum(1 for a in pos for b in neg if b > a)
            eq = sum(1 for a in pos for b in neg if b == a)
            auc = (gt + 0.5 * eq) / (len(pos) * len(neg))
            m = next(x for x in self.report['metrics'] if x['metric'] == key)
            self.assertIsNotNone(m.get('auc_neg_gt_pos'), f'{key} 报告缺 auc 字段')
            self.assertAlmostEqual(auc, m['auc_neg_gt_pos'], places=3,
                                   msg=f'{key} 报告 AUC={m["auc_neg_gt_pos"]} vs 复算 {auc:.4f}')

    # (d) 判定阶梯：书数不足时不得出现 SAMPLES_PASSED
    def test_ladder_does_not_promote_above_independence_floor(self):
        counts = self.report['counts']
        pc = self.report.get('promotion_criteria', {})
        # 门槛以报告里对外承诺的为准，并锁死承诺值本身（实现改常量→这里先响）
        self.assertEqual(pc.get('min_neg_books'), 3, '报告承诺的拒稿书门槛不再是 3')
        self.assertEqual(pc.get('min_pos_books'), 6, '报告承诺的签约书门槛不再是 6')
        short_of = []
        if counts['negative_books'] < pc['min_neg_books']:
            short_of.append(f"拒稿书 {counts['negative_books']} 本 < {pc['min_neg_books']}")
        if counts['positive_books'] < pc['min_pos_books']:
            short_of.append(f"签约书 {counts['positive_books']} 本 < {pc['min_pos_books']}")
        short = bool(short_of)
        for m in self.report['metrics']:
            blocks = [(m['metric'], m)]
            if m.get('opening_matched_subset'):
                blocks.append((f"{m['metric']}.opening_matched_subset", m['opening_matched_subset']))
            for name, blk in blocks:
                self.assertIn(blk['verdict'], VERDICT_LADDER, f'{name} verdict 不在阶梯上')
                if short and blk['verdict'] == PASSED:
                    # 独立单元（书）不够时，命中率/误杀率只是观察值，不许越级下判别力结论
                    self.fail(f'{name} 独立单元不足（{"；".join(short_of)}），'
                              f'却判成 {PASSED}')
        if short:
            self.assertEqual({m['verdict'] for m in self.report['metrics']},
                             {'UNVERIFIED_INSUFFICIENT_INDEPENDENCE'},
                             f'独立单元不足（{"；".join(short_of)}）时，'
                             '全部指标应停在 UNVERIFIED_INSUFFICIENT_INDEPENDENCE')


class AlreadyComputedPlatformReportsTests(unittest.TestCase):
    """zongheng / fanqie 不重跑全量，只核已落盘报告。"""

    def test_zongheng_report_exists_on_disk_and_is_parseable(self):
        path = PLATFORMS_DIR / 'zongheng' / 'harness' / 'discrimination-report.json'
        self.assertTrue(path.is_file(), f'缺少已落盘报告：{path}')
        report = read_json(path)
        self.assertEqual(report['platform'], 'zongheng')
        self.assertEqual(report['independence_unit'], 'book')
        self.assertTrue(report['metrics'], 'zongheng 报告 metrics[] 为空')
        for m in report['metrics']:
            self.assertIn(m['verdict'], VERDICT_LADDER,
                          f"zongheng {m['metric']} verdict 不在阶梯上：{m['verdict']}")

    def test_same_frame_subset_is_labelled_and_not_mixed_with_full_sample(self):
        """同框子集若存在，必须自带 frame 标签，且不得因全样本过关而掩盖同框掉落。
        2026-11-09：正例来自榜单（签约+热门）、负例来自书库（多为冷门），
        跨框分离可能是「热度」而非「签约」——同框重算是消除该混杂的唯一手段。"""
        path = PLATFORMS_DIR / 'zongheng' / 'harness' / 'discrimination-report.json'
        report = read_json(path)
        frames = {cv.get('sample_frame') for cv in report['chapter_values']}
        self.assertNotIn(None, frames, 'chapter_values 必须带 sample_frame')
        for m in report['metrics']:
            sf = m.get('same_frame_subset')
            if not sf:
                continue
            self.assertEqual(sf.get('frame'), 'zongheng_store_c0', sf)
            self.assertIn(sf['verdict'], VERDICT_LADDER)
            self.assertGreaterEqual(sf['pos_books'], 6, '同框正例书数不足，结论不可用')
            self.assertGreaterEqual(sf['neg_books'], 3, '同框负例书数不足，结论不可用')

    def test_registry_uses_same_frame_verdict_when_present(self):
        """注册表必须按同框结果判，不得用全样本结果覆盖同框失败。"""
        reg = read_json(CORE_DIR / 'data' / 'goals-registry.json')
        for e in reg['entries']:
            if e['platform'] != 'zongheng':
                continue
            if e.get('same_frame_applied'):
                self.assertTrue(e.get('same_frame'), e['id'])
                self.assertNotIn('verdict=SAMPLES_PASSED_PENDING_LEDGER', ' '.join(e['blockers']))


    def test_fanqie_report_reports_every_metric_not_computable(self):
        path = PLATFORMS_DIR / 'fanqie' / 'harness' / 'discrimination-report.json'
        self.assertTrue(path.is_file(), f'缺少已落盘报告：{path}')
        report = read_json(path)
        self.assertEqual(report['platform'], 'fanqie')
        self.assertTrue(report['metrics'], 'fanqie 报告 metrics[] 为空')
        offenders = [m['metric'] for m in report['metrics']
                     if m['verdict'] != 'NOT_COMPUTABLE_NO_SAMPLES']
        self.assertEqual(offenders, [],
                         f'fanqie 没有配对样本，以下指标不该给出别的结论：{offenders}')
        self.assertEqual(sum(report['counts'].values()), 0,
                         f"fanqie 样本计数应全为 0，实际 {report['counts']}")
        self.assertEqual(report['chapter_values'], [],
                         'fanqie 没有样本却写进了逐章行')


if __name__ == '__main__':
    unittest.main(verbosity=2)
