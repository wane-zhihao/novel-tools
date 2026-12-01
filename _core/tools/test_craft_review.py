#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_review.py 的回归测试

锁住的行为（都是曾经出过错的）：
  1. 判据表结构：17 条、每条有 source 与 mechanizable、淘汰清单非空。
  2. 句级切分**不切引号内部**——切成两半会让「这句是台词还是叙述」判断失真。
  3. 台词里的评价性形容词不算叙述者偷懒（只判引号外）。
  4. 同章重复检测按阈值走，阈值调高就不命中。
  5. 整句对折重复的复制粘贴残留必须被单独标出（TEXT_CORRUPTION），
     不得混进判据命中。
  6. 未被探测器覆盖的判据必须在输出里显式列出，不许静默漏掉。
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
CRITERIA = CORE / 'data' / 'craft-criteria.json'
PY = sys.executable


def load():
    spec = importlib.util.spec_from_file_location('_t_cr', TOOLS / 'craft_review.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class CriteriaFileTests(unittest.TestCase):
    def test_criteria_file_is_well_formed(self):
        doc = json.loads(CRITERIA.read_text(encoding='utf-8'))
        crits = doc['criteria']
        self.assertEqual(len(crits), 17)
        self.assertEqual(len({c['id'] for c in crits}), 17)
        for c in crits:
            self.assertTrue(c.get('source'), f"{c['id']} 缺来源")
            self.assertIn(c['mechanizable'], ('yes', 'partial', 'no'))
            self.assertTrue(c.get('test_question'), f"{c['id']} 缺五秒判法")

    def test_mechanizable_counts_are_honest(self):
        """机器能全判的只有 2 条；报告里的计数必须与实际一致。"""
        doc = json.loads(CRITERIA.read_text(encoding='utf-8'))
        crits = doc['criteria']
        self.assertEqual(sum(1 for c in crits if c['mechanizable'] == 'yes'), 2)
        self.assertEqual(sum(1 for c in crits if c['mechanizable'] == 'no'), 11)
        self.assertEqual(doc['notes']['counts']['mechanizable_no'], 11)

    def test_retired_list_is_substantial(self):
        """淘汰清单必须够长，否则说明这一轮没真淘汰。"""
        doc = json.loads(CRITERIA.read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(doc['retired']), 10)
        for r in doc['retired']:
            self.assertTrue(r.get('reason'))


class SentenceSplitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = load()

    def test_does_not_split_inside_quotes(self):
        """引号内的句号不能切开引号——切开后「这句是谁说的」就判不出来了。"""
        got = self.cr.split_sentences('“你脸色很难看。”他说。')
        # 允许把台词与后面的叙述分开；不允许把引号切成两半
        joined = ''.join(got)
        self.assertEqual(joined, '“你脸色很难看。”他说。')
        for s in got:
            self.assertEqual(s.count('“'), s.count('”'),
                             f'引号配对被破坏：{s!r}')

    def test_splits_outside_quotes(self):
        got = self.cr.split_sentences('第一句。他说：“第二句。”第三句。')
        self.assertEqual(len(got), 3)

    def test_handles_corner_quotes(self):
        got = self.cr.split_sentences('「走。」他站起来。')
        self.assertEqual(len(got), 2)


class DetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = load()
        cls.doc = cls.cr.load_criteria()
        cls.ids = cls.cr.criteria_by_id(cls.doc)

    def test_narrative_adjective_hits(self):
        chapters = [('c.md', ['他脸色很难看。'])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['marker'], '难看')

    def test_dialogue_adjective_does_not_hit(self):
        chapters = [('c.md', ['“你脸色很难看。”他说。'])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertEqual(hits, [])

    def test_mixed_line_judges_only_narration(self):
        """引号内是台词，引号外是叙述——只判叙述那半。"""
        chapters = [('c.md', ['“别怕。”他说这句话时，脸色十分难看。'])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertTrue(hits, '引号外的「十分」应命中')
        self.assertTrue(all('十分' in h['sentence'] or '难看' in h['sentence']
                            for h in hits))

    def test_repeat_threshold_is_respected(self):
        chapters = [('c.md', [
            '灯焰晃了一下。',
            '灯焰又晃了一下。',
            '灯焰还在晃。',
        ])]
        hits = self.cr.scan_repeats(chapters, self.ids['recurrence-changes-meaning'])
        self.assertTrue(any(h['marker'] == '灯焰' for h in hits))
        none = self.cr.scan_repeats(chapters,
                                    self.ids['recurrence-changes-meaning'],
                                    min_count=9)
        self.assertEqual(none, [])

    def test_emotion_label_needs_human_flag(self):
        chapters = [('c.md', ['院子里弥漫着说不出的气氛。'])]
        hits = self.cr.scan_emotion_labels(chapters, self.ids['emotion-has-owner'])
        self.assertTrue(hits)
        self.assertTrue(hits[0]['needs_human'])

    def test_body_parts_are_not_treated_as_repeated_objects(self):
        """「手指」是人物的身体，不是被复现的物件。

        实测：旧词表把「手指」当物件，全稿 4 处「手指」全被报成复现，
        全是误报——手指在每个人身上都有，它出现三次不构成「节拍器」。
        """
        chapters = [('c.md', [
            '沈括的手指停在纸面上。',
            '老周的手指在册子上点了点。',
            '崔明的手指在案上敲了一下。',
        ])]
        hits = self.cr.scan_repeats(chapters, self.ids['recurrence-changes-meaning'])
        self.assertEqual([h for h in hits if h['marker'] == '手指'], [])

    def test_objects_still_detected_after_excluding_body_parts(self):
        """排除身体部位后，真正的物件复现仍要被抓到。"""
        chapters = [('c.md', [
            '他把茶碗推过来。',
            '茶碗盖碰上碗沿。',
            '他放下茶碗。',
        ])]
        hits = self.cr.scan_repeats(chapters, self.ids['recurrence-changes-meaning'])
        self.assertTrue(any('茶碗' in h['marker'] for h in hits))

    def test_degree_adverb_inside_number_is_not_a_hit(self):
        """「四十分钟」里的「十分」不是程度副词。

        实测缺陷：在《顶职》上跑，5 条形容词命中里有 2 条是
        「四十分钟 / 延后四十分钟」被当成「十分」+「钟」。
        子串匹配会把数量词里的字误判成修饰语。
        """
        chapters = [('c.md', [
            '他还有四十分钟，够把三行念顺。',
            '一家延后四十分钟，备注里写了四个字。',
        ])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertEqual([h for h in hits if h['marker'] == '十分'], [])

    def test_degree_adverb_still_hits_when_standalone(self):
        """排除数字误判后，真正的「十分」仍要被抓到。"""
        chapters = [('c.md', ['他脸色十分难看。'])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertTrue(any(h['marker'] == '十分' for h in hits))

    def test_decor_adverb_still_works(self):
        """「慢慢」这类装饰副词不受数字修复影响。"""
        chapters = [('c.md', ['他慢慢打了一行字。'])]
        hits = self.cr.scan_adjectives(chapters, self.ids['adjective-to-object'])
        self.assertTrue(any(h['marker'] == '慢慢' for h in hits))

    def test_text_corruption_detected_separately(self):
        """复制粘贴残留必须单独报，不能混进判据命中。"""
        chapters = [('c.md', ['“沈粮曹，”吴账房抬起头，“沈粮曹，”吴账房抬起头，'])]
        bad = self.cr.scan_text_corruption(chapters)
        self.assertTrue(bad)
        self.assertIn('reason', bad[0])

    def test_manual_criteria_are_listed(self):
        """未覆盖的判据必须出现在 manual_criteria 里。"""
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'book'
            book.mkdir()
            (book / 'ch001.md').write_text('他脸色很难看。\n', encoding='utf-8')
            rep = self.cr.review(str(book), self.doc)
        names = {c['id'] for c in rep['manual_criteria']}
        self.assertIn('turn-pays', names)
        self.assertIn('question-has-teeth', names)
        self.assertNotIn('adjective-to-object', names)


class CliTests(unittest.TestCase):
    def test_exit_code_is_always_zero(self):
        """阅读辅助不是闸门：即使一行都没命中，也必须 rc=0。"""
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'book'
            book.mkdir()
            (book / 'ch001.md').write_text('他站起来，走了。\n', encoding='utf-8')
            p = subprocess.run([PY, str(TOOLS / 'craft_review.py'), '--book', str(book)],
                               capture_output=True, text=True, encoding='utf-8',
                               check=False)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])

    def test_output_never_claims_signing(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / 'book'
            book.mkdir()
            (book / 'ch001.md').write_text('他脸色很难看。\n', encoding='utf-8')
            p = subprocess.run([PY, str(TOOLS / 'craft_review.py'), '--book', str(book)],
                               capture_output=True, text=True, encoding='utf-8',
                               check=False)
        # 只禁「正向断言」；「不判合格线」这种否定式免责声明是必须保留的
        for bad in ('保证签约', '一定会签', '合格标准：', '通过率是', '得分为'):
            self.assertNotIn(bad, p.stdout)
        self.assertNotIn('本稿得分', p.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
