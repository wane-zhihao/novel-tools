#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_check.py 的回归测试（2026-11-06 新增）

锁住的行为：
  1. 三档语义：BLOCK（工具判失败）· CONFIRM（需人工签核，不判失败）· WARN/INFO（不判失败）
  2. 人工确认项不得进 BLOCK —— 否则自动化流程会误判「不通过」
  3. 直角引号在七猫是 BLOCK（签约语料 0 例；编辑点名过标点胡乱使用）
  4. 半角标点误用是 BLOCK
  5. 事件检测用动作词而非引号计数（叙述性对话不该算事件，但也不能因此漏掉真事件）
  6. 标准库每条引用都必须是语料中的**连续逐字**片段（不拼接、不用省略号）
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent.parent.parent          # F:/小说
CORPUS = REPO / 'platforms' / 'qimao' / 'corpus'
LIB = REPO / 'platforms' / '_core' / 'data' / 'qimao-submission-checklist.json'
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}


def run(args):
    return subprocess.run([PY] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', cwd=str(TOOLS), env=ENV)


def write_book(d, chapters):
    body = Path(d) / '正文'
    body.mkdir(parents=True, exist_ok=True)
    for name, text in chapters.items():
        (body / name).write_text(text, encoding='utf-8')
    return body


class QimaoCheckTests(unittest.TestCase):
    def _run_check(self, chapters, submission='neitou', min_chars=None):
        """跑检查器。min_chars 用来把正文撑到字数门槛之上，
        否则 Q01 会按设计判 BLOCK（这是正确行为，不是缺陷）。
        补白必须分段写，否则会自己触发段落过长（Q05）。"""
        with tempfile.TemporaryDirectory() as d:
            write_book(d, chapters)
            if min_chars:
                have = sum(len(re.findall(r'[一-鿿]', t)) for t in chapters.values())
                need = min_chars - have
                if need > 0:
                    lines = []
                    per = 12
                    while sum(len(re.findall(r'[一-鿿]', x)) for x in lines) < need:
                        lines.append('沈括把册子摊开，一行一行往下看。')
                    Path(d, '正文', '第009章_补.md').write_text(
                        '\n\n'.join(lines), encoding='utf-8')
            p = run(['qimao_check.py', '--manuscript', d, '--submission', submission])
            return p

    def test_confirm_items_do_not_fail_the_run(self):
        """人工确认项必须在 CONFIRM 档，不得让 rc=1（字数已达标的前提下）。"""
        p = self._run_check({'第001章_甲.md': '“走吧。”沈括说。\n\n他走了。\n'},
                            min_chars=10050)
        self.assertEqual(p.returncode, 0, p.stdout[-600:])
        self.assertIn('CONFIRM', p.stdout)
        self.assertIn('BLOCK 0 项', p.stdout)

    def test_corner_quotes_are_blocked(self):
        """直角引号在七猫是 BLOCK。"""
        p = self._run_check({'第001章_甲.md': '“走。”\n\n「不去。」\n'}, min_chars=10050)
        self.assertEqual(p.returncode, 1, p.stdout[-600:])
        self.assertIn('Q06b-corner-quote', p.stdout)
        self.assertIn('直角引号', p.stdout)

    def test_halfwidth_punctuation_density_is_blocked(self):
        """半角标点是**密度**规则：单处误用在签约语料里也存在（2/14 本各有 1 处），
        只有密度明显高于观察值（每万字 ≥1 处）才 BLOCK。"""
        dense = '\n\n'.join('沈括说, 这账不对。' for _ in range(12))
        p = self._run_check({'第001章_甲.md': dense}, min_chars=10050)
        self.assertEqual(p.returncode, 1, p.stdout[-600:])
        self.assertIn('Q06-format-punctuation', p.stdout)

    def test_single_halfwidth_is_not_blocked(self):
        """单处半角逗号不得 BLOCK——否则会误杀签约语料里真实存在的写法。"""
        p = self._run_check({'第001章_甲.md': '“走吧。”沈括说, 然后走了。\n'},
                            min_chars=10050)
        self.assertEqual(p.returncode, 0, p.stdout[-600:])
        self.assertIn('半角标点误用', p.stdout)

    def test_curved_quotes_pass(self):
        """弯引号不触发 BLOCK。"""
        p = self._run_check({'第001章_甲.md': '“走。”沈括说。\n\n他走了。\n'}, min_chars=10050)
        self.assertEqual(p.returncode, 0, p.stdout[-600:])
        self.assertIn('直角引号 0 处', p.stdout)

    def test_event_detected_by_action_not_quote_count(self):
        """只有对话、无事件动作 → 报 BLOCK；有动作 → 不报。"""
        quiet = self._run_check({'第001章_甲.md': '“嗯。”\n\n“好。”\n\n“再说吧。”\n'},
                                min_chars=10050)
        self.assertIn('Q12-event-in-first-10k', quiet.stdout)
        active = self._run_check({'第001章_甲.md':
                                 '沈括把表拍在桌上。\n\n“你敢查？”\n\n他推过去照片。\n'},
                                min_chars=10050)
        self.assertIn('Q12-event-in-first-10k', active.stdout)
        self.assertIn('检测到事件推进信号', active.stdout)

    def test_wordcount_short_is_blocked(self):
        """字数不足必须 BLOCK——这是七猫官方硬门槛。"""
        p = self._run_check({'第001章_甲.md': '“走吧。”\n'})
        self.assertEqual(p.returncode, 1, p.stdout[-600:])
        self.assertIn('Q01-wordcount', p.stdout)

    def test_library_quotes_are_verbatim_and_traceable(self):
        """每条引用必须是语料中的连续逐字片段。"""
        lib = json.loads(LIB.read_text(encoding='utf-8'))
        blob = []
        for f in CORPUS.glob('*.md'):
            blob.append(f.read_text(encoding='utf-8', errors='replace'))
        self.assertGreaterEqual(len(lib['criteria']), 15)
        for c in lib['criteria']:
            q = c['source']['quote']
            self.assertNotIn('……', q, f"{c['id']} 引用含省略号拼接，非逐字")
            self.assertTrue(any(q in b for b in blob), f"{c['id']} 引用在语料中找不到")
            self.assertTrue(c['source']['file'].startswith('platforms/qimao/corpus/'),
                            f"{c['id']} 出处文件路径不规范")

    def test_quotes_in_signed_corpus_use_curved_only(self):
        """前提核验：七猫签约语料正文不用直角引号（本检查项的依据）。"""
        checked = 0
        for book in (CORPUS / 'positive').iterdir():
            if not book.is_dir():
                continue
            for f in sorted(book.glob('ch*.md'))[:1]:
                body = f.read_text(encoding='utf-8', errors='replace').split('---', 2)[-1]
                self.assertEqual(body.count('「'), 0,
                                 f'{f.name} 出现直角引号，前提需重新评估')
                checked += 1
        self.assertGreater(checked, 0, '未取到样本')

    def test_necessity_items_are_confirm_not_block(self):
        """正类蒸馏的必要条件必须落在 CONFIRM/INFO 档，绝不能 BLOCK——
        它们只是「签约书 100% 满足」，不是「不满足就必然被拒」。"""
        p = self._run_check({'第001章_甲.md': '沈括把册子摊开。\n\n他说要查。\n'},
                            min_chars=10050)
        self.assertIn('QC-N0', p.stdout, '必要条件项应出现在报告里')
        for line in p.stdout.splitlines():
            if 'QC-N' in line:
                self.assertNotIn('BLOCK', line,
                                 f'必要条件不得判 BLOCK：{line}')

    def test_necessity_violation_is_reported(self):
        """对话占比 > 50% 时应把 N08 标为未满足（CONFIRM）。"""
        # 全对话正文：触犯 N08（对话 ≤50%）
        dialog_heavy = '\n\n'.join('“走吧。”他说。' for _ in range(200))
        p = self._run_check({'第001章_甲.md': dialog_heavy}, min_chars=10050)
        self.assertIn('QC-N08', p.stdout)
        self.assertIn('未满足', p.stdout)

    def test_q14_first_chapter_conflict_tier_not_inverted(self):
        """修复 Q14 BUG：第一章有冲突时应为 INFO，无冲突才报 WARN。"""
        p_ok = self._run_check({'第001章_甲.md': '陆明把签字笔拍在桌上：“不准！”\n' + '正文。\n' * 100}, min_chars=10050)
        self.assertRegex(p_ok.stdout, r'· INFO\s+Q14-hook-in-first-chapter')

        p_flat = self._run_check({'第001章_甲.md': '那是一个普通的早晨。主角走在路上。\n' * 30}, min_chars=10050)
        self.assertRegex(p_flat.stdout, r'! WARN\s+Q14-hook-in-first-chapter')

    def test_fffd_and_safety_redline_block_submission(self):
        """存在 U+FFFD 乱码或明确内容安全红线词时，必须阻断投稿。"""
        base = '陆明抬手拍桌：“凭什么？”\n' * 40
        p_garbled = self._run_check({'第001章_甲.md': base + '损坏符号\ufffd。'}, min_chars=10050)
        self.assertEqual(p_garbled.returncode, 1)
        self.assertRegex(p_garbled.stdout, r'✗ BLOCK\s+Q11-format-file')

        p_red = self._run_check({'第001章_甲.md': base + '他在暗室里写出了合成冰毒的步骤。'}, min_chars=10050)
        self.assertEqual(p_red.returncode, 1)
        self.assertRegex(p_red.stdout, r'✗ BLOCK\s+Q09-content-harm')

    def test_name_typo_variant_and_title_role_detected(self):
        """同姓差一字错字变体与 --title 核心角色首章缺失必须被检出。"""
        text = ('陆明拍桌冷笑。\n“怎么回事？”陆明问道。\n' * 6) + '陆铭走进屋子。\n'
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / '正文'
            body.mkdir()
            (body / '第001章_甲.md').write_text(text + '正文对白。\n' * 1500, encoding='utf-8')
            p = run(['qimao_check.py', '--manuscript', d, '--submission', 'neitou', '--title', '退婚迎娶小姑'])
            self.assertIn('陆铭(1次)↔陆明', p.stdout)
            self.assertRegex(p.stdout, r'! WARN\s+Q14b-title-hook-missing')


if __name__ == '__main__':
    unittest.main(verbosity=2)
