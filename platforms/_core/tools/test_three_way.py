#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""three_way_compare.py 与 literary_harvest.py 的回归测试

锁住的行为（都是曾经出过错或容易出错的）：
  1. direction() 只用「距离比」判，不做侧向推断——
     前两版分别判反方向、判错同侧不同距。
  2. 文学语料只收 1976 年前去世的作者（中国著作权法：去世满 50 年）。
  3. 文学组**不得**被写进 samples.json 的任何正例组。
  4. 文学语料的引号必须已归一为弯引号（否则对话占比恒为 0，
     实测老舍/鲁迅整本对话 0%）。
  5. 归一只改引号，不改用词。
"""
import importlib.util
import io
import json
import re
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CORE = TOOLS.parent
PLATFORMS = CORE.parent
DATA = CORE / 'data'
LITERARY = CORE / 'corpus' / 'literary_pd'


def load(name):
    spec = importlib.util.spec_from_file_location(f'_t3_{name}', TOOLS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class DirectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tw = load('three_way_compare')

    def test_flat_when_signed_and_unsigned_close(self):
        self.assertEqual(self.tw.direction(1.0, 1.0, 1.05), 'FLAT')

    def test_literary_side_when_closer_to_unsigned(self):
        """文学 30，签约 5，未签 25 → 离未签更近 → LITERARY_SIDE。"""
        self.assertEqual(self.tw.direction(30, 5, 25), 'LITERARY_SIDE')

    def test_signed_side_when_closer_to_signed(self):
        self.assertEqual(self.tw.direction(6, 5, 25), 'SIGNED_SIDE')

    def test_zero_unsigned_does_not_divide(self):
        # 不应抛 ZeroDivisionError
        self.assertIn(self.tw.direction(0, 0, 0), ('FLAT', 'SIGNED_SIDE', 'LITERARY_SIDE'))


class LiteraryHarvestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lh = load('literary_harvest')

    def test_all_authors_died_before_copyright_cutoff(self):
        """只收保护期已届满的作者（中国：去世后第 50 年年底进入公有领域）。"""
        from datetime import date
        cutoff = self.lh.public_domain_cutoff(date(2026, 11, 9))
        self.assertEqual(cutoff, 1975)
        for b in self.lh.BOOKS:
            self.assertLessEqual(b['died'], cutoff, f"{b['author']} 保护期未届满")

    def test_corpus_uses_curved_quotes(self):
        """文学语料必须已归一为弯引号，否则对话占比恒为 0。

        2026-11-09 修：原实现每本书只看第一个文件就 break，
        后面文件的引号问题完全测不到。现在逐文件检查。
        """
        roots = [p for p in (LITERARY, CORE / 'corpus' / 'literary_pd_release')
                 if p.is_dir()]
        if not roots:
            self.skipTest('未抓取文学语料')
        for root in roots:
            for f in sorted(root.glob('*/*.md')):
                t = f.read_text(encoding='utf-8')
                if len(re.findall(r'[一-鿿]', t)) < 500:
                    continue
                self.assertEqual(t.count('「'), 0,
                                 f'{f.name} 仍有直角引号，对话指标会失真')

    def test_literary_not_used_as_positive_in_samples(self):
        """文学参照组不得出现在 samples.json 的任何正例组里。"""
        s = json.loads((DATA / 'samples.json').read_text(encoding='utf-8'))
        for plat, cfg in s.get('platforms', {}).items():
            for g in (cfg.get('positive_groups') or []):
                self.assertNotIn('literary_pd', g.get('dir', ''),
                                 f'{plat} 把文学语料当成了正例：{g.get("id")}')

    def test_clean_only_translates_quotes(self):
        """清理只改引号与模板行，不改正文用词。"""
        raw = '他說「這賬不對」。'
        out = self.lh.clean_literary(raw)
        self.assertIn('“這賬不對”', out)
        self.assertIn('他說', out)

    def test_authors_differing_by_at_least_ten(self):
        """语料扩展后至少覆盖 10 位作者——否则不能称「足够多」的文学参照。"""
        authors = {b['author'] for b in self.lh.BOOKS}
        self.assertGreaterEqual(len(authors), 10, f'作者数不足：{sorted(authors)}')

    def test_forms_cover_fiction_and_prose(self):
        """小说与叙事散文两类都必须在书目里，否则三维对照只测一种文体。"""
        forms = {b.get('form') for b in self.lh.BOOKS}
        self.assertIn('fiction', forms)
        self.assertIn('prose', forms)

    def test_catalog_only_entries_are_documented_not_harvested(self):
        """已核查为目录页的作品必须显式记录，且不能同时出现在抓取书目里。"""
        book_keys = {(b['author'], w) for b in self.lh.BOOKS for w in b['works']}
        for entry in self.lh.CATALOG_ONLY:
            self.assertNotIn((entry['author'], entry['work']), book_keys,
                             f"{entry['work']} 是目录页，不应进入抓取书目")
            self.assertTrue(entry.get('reason'))


class LiteraryCorpusGateTests(unittest.TestCase):
    """未通过 QA 的文学语料不得进入三维对照，否则比较器会拿污染文本当地基。"""

    @classmethod
    def setUpClass(cls):
        cls.tw = load('three_way_compare')

    def test_literary_group_is_empty_when_qa_not_passed(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book = root / 'corpus' / '魯迅_測試'
            book.mkdir(parents=True)
            (book / 'ch001_x.md').write_text('這是一段可供檢驗的小說正文。' * 40,
                                             encoding='utf-8')
            (root / 'corpus' / '_index.json').write_text('{"books": []}', encoding='utf-8')
            qa = {'root': str(root / 'corpus'), 'passed': False,
                  'summary': {'blocked': 3}, 'findings': []}
            (root / 'qa.json').write_text(json.dumps(qa, ensure_ascii=False),
                                          encoding='utf-8')

            got = self.tw.gated_literary_root(str(root / 'corpus'), str(root / 'qa.json'))

        self.assertIsNone(got)

    def test_literary_group_is_enabled_when_qa_passed(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corpus = root / 'corpus'
            corpus.mkdir()
            qa = {'root': str(corpus), 'passed': True,
                  'summary': {'blocked': 0}, 'findings': []}
            (root / 'qa.json').write_text(json.dumps(qa, ensure_ascii=False),
                                          encoding='utf-8')

            got = self.tw.gated_literary_root(str(corpus), str(root / 'qa.json'))

        self.assertEqual(got, str(corpus))


if __name__ == '__main__':
    unittest.main(verbosity=2)
