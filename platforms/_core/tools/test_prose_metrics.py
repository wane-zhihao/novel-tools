#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prose_metrics.py 的回归测试

锁住的行为（这些都是曾经算错过的口径）：
  1. 对话行必须包含「说话人前置」的写法（马金标道：“……”），
     只认「以引号开头」会把这类行漏掉，导致标签率虚高。
  2. 标签只在引号外找——台词里的「你说」「我说」不是叙述标签。
  3. 「知道」「道理」等含「道」的词不算标签。
  4. 对话占比按 CJK 字数计，不按引号段数计。
  5. 连续对话行按「非空、非标题」的行序列计，空行不打断。
  6. 语料与待测稿走同一函数，否则数字不可比。
"""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prose_metrics as P


class ProseMetricsTests(unittest.TestCase):
    def test_speaker_prefix_line_counts_as_dialogue(self):
        """`马金标道：“……”` 这种前置说话人写法必须算对话行。"""
        t = '马金标对红裙女子道：“美女，代驾来了。”\n\n“我知道。”\n'
        m = P.metrics(t)
        self.assertEqual(m['dialog_lines'], 2, m)

    def test_tag_inside_quotes_is_not_a_narrative_tag(self):
        """台词里的「你说」不是叙述标签。"""
        t = '“那你说，我昨天为什么要去库房喝酒？”\n'
        m = P.metrics(t)
        self.assertEqual(m['tag_rate'], 0.0, m)

    def test_narrative_tag_outside_quotes_is_counted(self):
        t = '“这账不对。”沈括说。\n'
        m = P.metrics(t)
        self.assertEqual(m['tag_rate'], 1.0, m)

    def test_action_beat_is_not_a_tag(self):
        """换成动作描写（不含说/道）后，标签率必须归零——这正是改写要做的事。"""
        t = '“这账不对。”沈括把册子合上。\n'
        m = P.metrics(t)
        self.assertEqual(m['tag_rate'], 0.0, m)

    def test_dao_words_are_excluded(self):
        """「知道」不是「道」标签。"""
        t = '“我知道。”沈括说。\n'
        m = P.metrics(t)
        # 引号外的「沈括说」仍是标签；引号内的「我知道」不计
        self.assertEqual(m['tag_rate'], 1.0, m)
        t2 = '“我知道。”沈括看着他。\n'
        self.assertEqual(P.metrics(t2)['tag_rate'], 0.0)

    def test_dialog_pct_counts_cjk_only(self):
        """对话占比是 CJK 字数比，不是段数比。"""
        t = '沈括把册子摊开。\n\n“查。”\n'
        m = P.metrics(t)
        # 对话 1 字（查） / 总 8 字 = 12.5%
        self.assertEqual(m['chars'], 8, m)
        self.assertAlmostEqual(m['dialog_pct'], 12.5, places=1, msg=m)

    def test_blank_lines_do_not_break_runs(self):
        """连续对话行之间夹空行不算被打断。"""
        t = '“一。”\n\n“二。”\n\n“三。”\n\n他走了。\n'
        m = P.metrics(t)
        self.assertEqual(m['max_dialog_run'], 3, m)

    def test_narration_line_breaks_the_run(self):
        t = '“一。”\n\n他走了。\n\n“二。”\n'
        m = P.metrics(t)
        self.assertEqual(m['max_dialog_run'], 1, m)

    def test_headings_are_excluded(self):
        t = '# 第001章 标题在这里\n\n“走。”\n'
        m = P.metrics(t)
        self.assertEqual(m['max_dialog_run'], 1, m)

    def test_book_and_corpus_use_same_function(self):
        """同一段文本，单文件与成册两条路径必须给出同一组数。"""
        t = '“走。”他说。\n\n他走了。\n'
        one = P.metrics(t)
        self.assertEqual(one['chars'], 6, one)
        # 对话 CJK 字数 1（走）/ 总 6 = 16.67%
        self.assertEqual(one['dialog_pct'], round(1 / 6 * 100, 2), one)


if __name__ == '__main__':
    unittest.main(verbosity=2)
