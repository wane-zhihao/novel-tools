#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文学语料抓取与清理的回归测试。"""
import importlib.util
import unittest
from pathlib import Path


TOOLS = Path(__file__).resolve().parent


def load_harvester():
    spec = importlib.util.spec_from_file_location(
        '_test_literary_harvest', TOOLS / 'literary_harvest.py'
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CopyrightBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harvester = load_harvester()

    def test_author_enters_public_domain_only_after_fiftieth_year_ends(self):
        """截至 2026-11-09，1976 年去世作者仍不应被抓取。"""
        from datetime import date

        today = date(2026, 11, 9)
        self.assertEqual(self.harvester.public_domain_cutoff(today), 1975)
        self.assertTrue(self.harvester.is_public_domain(1975, today))
        self.assertFalse(self.harvester.is_public_domain(1976, today))

    def test_harvest_skips_author_before_public_domain_date(self):
        """边界年份作者不得进入网络抓取或本地索引。"""
        from datetime import date
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            original = {
                'out_root': self.harvester.OUT_ROOT,
                'index': self.harvester.INDEX,
                'books': self.harvester.BOOKS,
                'fetch_work': self.harvester.fetch_work,
                'sleep': self.harvester.time.sleep,
            }
            calls = []
            self.harvester.OUT_ROOT = str(root)
            self.harvester.INDEX = str(root / '_index.json')
            self.harvester.BOOKS = [{
                'author': '边界作者', 'died': 1976, 'book': '不应抓取', 'works': ['测试篇']
            }]
            self.harvester.fetch_work = lambda title: calls.append(title)
            self.harvester.time.sleep = lambda seconds: None
            try:
                self.assertEqual(self.harvester.harvest(today=date(2026, 11, 9)), 0)
            finally:
                self.harvester.OUT_ROOT = original['out_root']
                self.harvester.INDEX = original['index']
                self.harvester.BOOKS = original['books']
                self.harvester.fetch_work = original['fetch_work']
                self.harvester.time.sleep = original['sleep']

        self.assertEqual(calls, [])

    def test_harvest_records_skipped_works_and_allows_explicit_root(self):
        """抓取目录与跳过原因必须可审计，且可安全写入独立新目录。"""
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'fresh'
            original = {
                'books': self.harvester.BOOKS,
                'fetch_work': self.harvester.fetch_work,
                'sleep': self.harvester.time.sleep,
            }
            self.harvester.BOOKS = [{
                'author': '測試作者',
                'died': 1900,
                'book': '測試集',
                'works': ['成功篇', '缺失篇'],
            }]
            self.harvester.fetch_work = lambda title: (
                {
                    'title': title,
                    'pageid': 1,
                    'revision': 2,
                    'chars': 400,
                    'text': '這是一段可供檢驗的小說正文。' * 40,
                    'source_url': 'https://zh.wikisource.org/w/index.php?curid=1',
                    'sha256': 'b' * 64,
                }
                if title == '成功篇'
                else None
            )
            self.harvester.time.sleep = lambda seconds: None
            try:
                result = self.harvester.harvest(out_root=root)
                index = json.loads((root / '_index.json').read_text(encoding='utf-8'))
            finally:
                self.harvester.BOOKS = original['books']
                self.harvester.fetch_work = original['fetch_work']
                self.harvester.time.sleep = original['sleep']

        self.assertEqual(result, 0)
        self.assertEqual(index['skipped'][0]['title'], '缺失篇')
        self.assertTrue(index['books'][0]['is_selection'])
        self.assertEqual(
            index['books'][0]['works'][0]['chars_scope'],
            'CJK U+4E00-U+9FFF after extraction',
        )

    def test_reharvest_keeps_previous_work_when_one_refetch_fails(self):
        """同一书目内部分篇重抓失败时，已入库的旧篇目必须保留在索引里。"""
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'corpus'
            book_dir = root / '測試作者_測試集'
            book_dir.mkdir(parents=True)
            old_file = 'ch002_舊篇.md'
            (book_dir / old_file).write_text(body + '\n', encoding='utf-8')
            (root / '_index.json').write_text(json.dumps({
                'books': [{
                    'dir': book_dir.name, 'author': '測試作者', 'book': '測試集',
                    'author_died': 1900, 'works': [{
                        'title': '舊篇', 'file': old_file, 'pageid': 9,
                        'revision': 10,
                        'source_url': 'https://zh.wikisource.org/w/index.php?curid=9',
                        'chars': sum('一' <= ch <= '鿿' for ch in body),
                        'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                    }],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            original = {
                'books': self.harvester.BOOKS,
                'fetch_work': self.harvester.fetch_work,
                'sleep': self.harvester.time.sleep,
            }
            self.harvester.BOOKS = [{
                'author': '測試作者', 'died': 1900, 'book': '測試集',
                'works': ['新篇', '舊篇'],
            }]
            self.harvester.fetch_work = lambda title: (
                {
                    'title': title, 'pageid': 1, 'revision': 2,
                    'chars': 400, 'text': body,
                    'source_url': 'https://zh.wikisource.org/w/index.php?curid=1',
                    'sha256': 'c' * 64,
                }
                if title == '新篇'
                else None
            )
            self.harvester.time.sleep = lambda seconds: None
            try:
                self.assertEqual(self.harvester.harvest(out_root=root), 0)
                index = json.loads((root / '_index.json').read_text(encoding='utf-8'))
            finally:
                self.harvester.BOOKS = original['books']
                self.harvester.fetch_work = original['fetch_work']
                self.harvester.time.sleep = original['sleep']

        titles = {w['title'] for w in index['books'][0]['works']}
        self.assertEqual(titles, {'新篇', '舊篇'})


class CleanLiteraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harvester = load_harvester()

    def test_clean_removes_fullwidth_headers_and_long_copyright_footer(self):
        """真实正文不得把维基页眉或长版权说明计入文本指标。"""
        raw = '''
作者：魯迅
此版本取自《魯迅全集》。
他說「這賬不對」。
本作品現時在兩岸因著作權保護期屆滿而屬於公有領域。根據2020年第三次修正的《中华人民共和国著作权法》第二十三條第二款，作者死亡後五十年進入公有領域。
'''

        self.assertEqual(self.harvester.clean_literary(raw), '他說“這賬不對”。')

    def test_clean_removes_only_leading_page_title_when_title_is_known(self):
        """页面标题不是正文；同名词在后续正文中仍必须保留。"""
        raw = '''
狂人日記
作者：魯迅
狂人日記不是我想說的全部。
'''

        self.assertEqual(
            self.harvester.clean_literary(raw, title='狂人日記'),
            '狂人日記不是我想說的全部。',
        )

    def test_clean_strips_zero_width_typesetting_artifacts(self):
        """校对页的零宽空格是排版残留，进入指标前必须剔除。"""
        raw = '他受了三次窘，心​​裏的不安更甚了。'

        self.assertEqual(
            self.harvester.clean_literary(raw),
            '他受了三次窘，心裏的不安更甚了。',
        )

    def test_clean_strips_more_info_template_line(self):
        """`更多资料：X` 是维基 See-also 模板行，整行都不是正文。"""
        raw = '更多资料：犧牲\n\n言語是奇怪的東西。拿種類說，我們有許多。'

        self.assertEqual(
            self.harvester.clean_literary(raw),
            '言語是奇怪的東西。拿種類說，我們有許多。',
        )

    def test_fetch_work_extracts_only_prp_body_and_preserves_inline_text(self):
        """真实 Wikisource DOM 中页头/页脚不可进入正文，行内标签不可断句。"""
        prose = '這是一段只應由正文容器提供的敘事文字。' * 24
        raw = f'''<div class="mw-content-ltr mw-parser-output">
<div id="headerContainer"><p>狂人日記</p><p>作者：魯迅</p><p>版本信息</p></div>
<div class="prp-pages-output" lang="zh-Hant">
<p><span class="pagenum ws-pagenum"><span class="ws-noexport">&#8203;</span></span>魯鎮<span>的酒店</span>的格局。{prose}</p>
<p>他說「這賬不對」。</p>
<p>他<span class="variant-text">活<span class="variant-tooltip">一作「越」</span></span>下去。</p>
<div class="wst-right"><p>（一九一九年三月。）</p></div>
</div>
<div class="licenseContainer"><p>本作品現時在兩岸屬於公有領域。</p></div>
</div>'''
        original_api = self.harvester.api
        self.harvester.api = lambda params: {
            'parse': {'pageid': 123, 'revid': 456, 'text': {'*': raw}}
        }
        try:
            work = self.harvester.fetch_work('孔乙己')
        finally:
            self.harvester.api = original_api

        self.assertIsNotNone(work)
        self.assertIn('魯鎮的酒店的格局。', work['text'])
        self.assertIn('他說“這賬不對”。', work['text'])
        self.assertIn('他活下去。', work['text'])
        self.assertNotIn('一作', work['text'])
        self.assertNotIn('狂人日記', work['text'])
        self.assertNotIn('作者：', work['text'])
        self.assertNotIn('版本信息', work['text'])
        self.assertNotIn('公有領域', work['text'])
        self.assertNotIn('一九一九年三月', work['text'])
        self.assertNotIn('​', work['text'])

    def test_fetch_work_records_stable_wikisource_page_url(self):
        """抓取记录必须可由 pageid 回到具体 Wikisource 页。"""
        raw = ('<div class="mw-parser-output"><div class="prp-pages-output"><p>'
               + ('這是一段可供檢驗的小說正文。' * 40)
               + '</p></div></div>')
        original_api = self.harvester.api
        self.harvester.api = lambda params: {
            'parse': {'pageid': 123, 'revid': 456, 'text': {'*': raw}}
        }
        try:
            work = self.harvester.fetch_work('測試')
        finally:
            self.harvester.api = original_api

        self.assertEqual(
            work['source_url'],
            'https://zh.wikisource.org/w/index.php?curid=123',
        )

    def test_harvest_persists_source_url_in_index(self):
        """后续 QA 读取的是索引，所以 URL 必须随篇目记录落盘。"""
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            original = {
                'out_root': self.harvester.OUT_ROOT,
                'index': self.harvester.INDEX,
                'books': self.harvester.BOOKS,
                'fetch_work': self.harvester.fetch_work,
                'sleep': self.harvester.time.sleep,
            }
            self.harvester.OUT_ROOT = str(root)
            self.harvester.INDEX = str(root / '_index.json')
            self.harvester.BOOKS = [{
                'author': '測試作者', 'died': 1900, 'book': '測試集', 'works': ['測試篇']
            }]
            self.harvester.fetch_work = lambda title: {
                'title': title, 'pageid': 123, 'revision': 456,
                'chars': 400, 'text': '這是一段可供檢驗的小說正文。' * 40,
                'source_url': 'https://zh.wikisource.org/w/index.php?curid=123',
                'sha256': 'a' * 64,
            }
            self.harvester.time.sleep = lambda seconds: None
            try:
                self.assertEqual(self.harvester.harvest(), 0)
                index = json.loads((root / '_index.json').read_text(encoding='utf-8'))
            finally:
                self.harvester.OUT_ROOT = original['out_root']
                self.harvester.INDEX = original['index']
                self.harvester.BOOKS = original['books']
                self.harvester.fetch_work = original['fetch_work']
                self.harvester.time.sleep = original['sleep']

        self.assertEqual(
            index['books'][0]['works'][0]['source_url'],
            'https://zh.wikisource.org/w/index.php?curid=123',
        )

    def test_repair_existing_rewrites_clean_body_and_provenance_together(self):
        """离线修复必须同步更新正文、字符数、哈希和可复核 URL。"""
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        raw = (
            '測試作品\n\n作者：測試作者\n\n'
            + '這是一段可供檢驗的小說正文。' * 40
            + '\n\n此版本取自《測試全集》。\n'
        )
        clean = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book_dir = root / '測試作者_測試集'
            book_dir.mkdir()
            filename = 'ch001_測試作品.md'
            (book_dir / filename).write_text(raw, encoding='utf-8')
            index_path = root / '_index.json'
            index_path.write_text(json.dumps({
                'books': [{
                    'dir': book_dir.name, 'author': '測試作者', 'book': '測試集',
                    'author_died': 1900, 'works': [{
                        'title': '測試作品', 'file': filename, 'pageid': 123,
                        'revision': 456, 'chars': len(raw),
                        'sha256': hashlib.sha256(raw.encode('utf-8')).hexdigest(),
                    }],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            self.assertEqual(self.harvester.repair_existing(root), 0)
            repaired = (book_dir / filename).read_text(encoding='utf-8')
            index = json.loads(index_path.read_text(encoding='utf-8'))

        work = index['books'][0]['works'][0]
        self.assertEqual(repaired, clean + '\n')
        self.assertEqual(work['chars'], sum('一' <= ch <= '鿿' for ch in clean))
        self.assertEqual(work['sha256'], hashlib.sha256(clean.encode('utf-8')).hexdigest())
        self.assertEqual(work['source_url'], 'https://zh.wikisource.org/w/index.php?curid=123')

    def test_repair_cli_repairs_explicit_root(self):
        """命令行修复必须只处理调用方明确给出的语料目录。"""
        import hashlib
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book_dir = root / '測試作者_測試集'
            book_dir.mkdir()
            filename = 'ch001_測試作品.md'
            (book_dir / filename).write_text(body, encoding='utf-8')
            (root / '_index.json').write_text(json.dumps({
                'books': [{
                    'dir': book_dir.name, 'author': '測試作者', 'book': '測試集',
                    'author_died': 1900, 'works': [{
                        'title': '測試作品', 'file': filename, 'pageid': 123,
                        'revision': 456,
                        'chars': sum('一' <= ch <= '鿿' for ch in body),
                        'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                    }],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            result = subprocess.run(
                [sys.executable, str(TOOLS / 'literary_harvest.py'),
                 '--repair-existing', '--root', str(root)],
                capture_output=True, text=True, encoding='utf-8', check=False,
            )
            index = json.loads((root / '_index.json').read_text(encoding='utf-8'))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[repaired] 1 篇', result.stdout)
        self.assertEqual(
            index['books'][0]['works'][0]['source_url'],
            'https://zh.wikisource.org/w/index.php?curid=123',
        )

    def test_repair_to_writes_clean_candidate_without_mutating_source(self):
        """安全修复应产出新候选库，源语料内容保持不变。"""
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        raw = (
            '測試作品\n\n作者：測試作者\n\n'
            + '這是一段可供檢驗的小說正文。' * 40
            + '\n\n此版本取自《測試全集》。\n'
        )
        clean = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'source'
            candidate = Path(temp) / 'candidate'
            source.mkdir()
            book_dir = source / '測試作者_測試集'
            book_dir.mkdir()
            filename = 'ch001_測試作品.md'
            (book_dir / filename).write_text(raw, encoding='utf-8')
            (source / '_index.json').write_text(json.dumps({
                'books': [{
                    'dir': book_dir.name, 'author': '測試作者', 'book': '測試集',
                    'author_died': 1900, 'works': [{
                        'title': '測試作品', 'file': filename, 'pageid': 123,
                        'revision': 456,
                        'chars': sum('一' <= ch <= '鿿' for ch in raw),
                        'sha256': hashlib.sha256(raw.encode('utf-8')).hexdigest(),
                    }],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            self.assertEqual(self.harvester.repair_to(source, candidate), 0)
            repaired = (candidate / book_dir.name / filename).read_text(encoding='utf-8')
            source_after = (book_dir / filename).read_text(encoding='utf-8')

        self.assertEqual(repaired, clean + '\n')
        self.assertEqual(source_after, raw)

    def test_repair_to_cli_creates_explicit_candidate_only(self):
        """候选模式的 CLI 必须保留源库，并只写指定的新目录。"""
        import hashlib
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'source'
            candidate = Path(temp) / 'candidate'
            source.mkdir()
            book_dir = source / '測試作者_測試集'
            book_dir.mkdir()
            filename = 'ch001_測試作品.md'
            (book_dir / filename).write_text(body, encoding='utf-8')
            (source / '_index.json').write_text(json.dumps({
                'books': [{
                    'dir': book_dir.name, 'author': '測試作者', 'book': '測試集',
                    'author_died': 1900, 'works': [{
                        'title': '測試作品', 'file': filename, 'pageid': 123,
                        'revision': 456,
                        'chars': sum('一' <= ch <= '鿿' for ch in body),
                        'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                    }],
                }],
            }, ensure_ascii=False), encoding='utf-8')

            result = subprocess.run(
                [sys.executable, str(TOOLS / 'literary_harvest.py'),
                 '--repair-to', str(candidate), '--root', str(source)],
                capture_output=True, text=True, encoding='utf-8', check=False,
            )
            source_after = (book_dir / filename).read_text(encoding='utf-8')

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[candidate] 1 篇', result.stdout)
        self.assertEqual(source_after, body)


if __name__ == '__main__':
    unittest.main(verbosity=2)
