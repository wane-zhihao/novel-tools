#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""literary_corpus_qa.py 的回归测试。"""
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path


TOOLS = Path(__file__).resolve().parent
CJK = re.compile(r'[一-鿿]')


def load_qa():
    spec = importlib.util.spec_from_file_location(
        '_test_literary_corpus_qa', TOOLS / 'literary_corpus_qa.py'
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def work_record(title, filename, body, source_url=None):
    record = {
        'title': title,
        'file': filename,
        'pageid': 1,
        'revision': 2,
        'chars': len(CJK.findall(body)),
        'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
    }
    if source_url:
        record['source_url'] = source_url
    return record


def write_fixture(root, body, source_url=None):
    book_dir = root / '魯迅_測試'
    book_dir.mkdir()
    filename = 'ch001_測試.md'
    (book_dir / filename).write_text(body, encoding='utf-8')
    index = {
        'label': 'PUBLIC_DOMAIN_LITERARY',
        'books': [{
            'dir': book_dir.name,
            'author': '魯迅',
            'author_died': 1936,
            'works': [work_record('測試', filename, body, source_url)],
        }],
    }
    (root / '_index.json').write_text(
        json.dumps(index, ensure_ascii=False), encoding='utf-8'
    )


class LiteraryCorpusQATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qa = load_qa()

    def test_audit_blocks_unprovenanced_boilerplate(self):
        """含维基页眉的文本和缺失来源 URL 不能被列为可用文学参照。"""
        body = (
            '作者：魯迅\n\n'
            + '這是一段可供檢驗的小說正文。' * 40
            + '\n\n此版本取自《魯迅全集》。\n'
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body)

            report = self.qa.audit(root)

        codes = {finding['code'] for finding in report['findings']}
        self.assertFalse(report['passed'])
        self.assertIn('BOILERPLATE_CONTAMINATION', codes)
        self.assertIn('MISSING_SOURCE_URL', codes)

    def test_audit_accepts_clean_hash_matched_public_domain_work(self):
        """来源、哈希和正文均完整的公版文学样本应通过基础 QA。"""
        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body, 'https://zh.wikisource.org/wiki/測試')

            report = self.qa.audit(root)

        self.assertTrue(report['passed'])
        self.assertEqual(report['summary']['works'], 1)
        self.assertEqual(report['summary']['cjk_chars'], len(CJK.findall(body)))

    def test_audit_blocks_editorial_markers_and_format_controls(self):
        """版本标题、异文校注和零宽字符都不是可度量的小说正文。"""
        body = (
            '版本信息\n\n'
            + '這是一段可供檢驗的小說正文。' * 40
            + '\n\n買一作“要買”。\n\n​'
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body, 'https://zh.wikisource.org/wiki/測試')

            report = self.qa.audit(root)

        codes = {finding['code'] for finding in report['findings']}
        self.assertFalse(report['passed'])
        self.assertIn('BOILERPLATE_CONTAMINATION', codes)
        self.assertIn('EDITORIAL_VARIANT', codes)
        self.assertIn('FORMAT_CONTROL', codes)

    def test_audit_blocks_another_indexed_title_in_leading_text(self):
        """同集导航标题落入另一篇正文的前导区时必须阻断，而非静默保留。"""
        first_body = '另一篇\n\n' + ('這是一段可供檢驗的小說正文。' * 40)
        second_body = '這是另一篇完整的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book_dir = root / '魯迅_測試'
            book_dir.mkdir()
            first_file = 'ch001_測試.md'
            second_file = 'ch002_另一篇.md'
            (book_dir / first_file).write_text(first_body, encoding='utf-8')
            (book_dir / second_file).write_text(second_body, encoding='utf-8')
            index = {
                'label': 'PUBLIC_DOMAIN_LITERARY',
                'books': [{
                    'dir': book_dir.name,
                    'author': '魯迅',
                    'author_died': 1936,
                    'works': [
                        work_record('測試', first_file, first_body,
                                    'https://zh.wikisource.org/wiki/測試'),
                        work_record('另一篇', second_file, second_body,
                                    'https://zh.wikisource.org/wiki/另一篇'),
                    ],
                }],
            }
            (root / '_index.json').write_text(
                json.dumps(index, ensure_ascii=False), encoding='utf-8'
            )

            report = self.qa.audit(root)

        codes = {finding['code'] for finding in report['findings']}
        self.assertFalse(report['passed'])
        self.assertIn('LEADING_SIBLING_TITLE', codes)

    def test_ordinary_phrases_yi_shuo_and_yi_zuo_without_quote_are_not_variants(self):
        """「還有一說呢」「一說可就說到根上」是正常白话，不是校勘异文。"""
        body = (
            '還有一說呢，咱們能老吃這盌飯嗎？'
            + '這是一段可供檢驗的小說正文。' * 40
            + '\n\n王小四不大說話，一說可就說到根上。'
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body, 'https://zh.wikisource.org/wiki/測試')

            report = self.qa.audit(root)

        self.assertTrue(report['passed'], report['findings'])

    def test_report_records_coverage_and_author_share(self):
        """QA 报告必须给出作者数、体裁分布与单作者占比，供后续比较器声明权重。"""
        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body, 'https://zh.wikisource.org/wiki/測試')

            report = self.qa.audit(root)

        summary = report['summary']
        self.assertEqual(summary['authors'], 1)
        self.assertEqual(summary['forms'], {'unspecified': 1})
        self.assertEqual(summary['max_author_cjk_share'], 1.0)

    def test_small_corpus_fails_preregistered_coverage_gate(self):
        """单作者小样本不能冒充「足够多」的参照语料；覆盖门槛必须单列。"""
        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fixture(root, body, 'https://zh.wikisource.org/wiki/測試')

            report = self.qa.audit(root)

        coverage = report['coverage']
        self.assertFalse(coverage['passed'])
        self.assertEqual(
            sorted(coverage['failed']),
            sorted(['authors', 'works', 'cjk_chars', 'forms', 'author_share']),
        )
        # 正文完整性仍可单独通过；两者语义不同，不能混为一谈。
        self.assertTrue(report['passed'])

    def test_corpus_meeting_thresholds_passes_coverage_gate(self):
        body = '這是一段可供檢驗的小說正文。' * 40
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            authors = ['作者' + chr(0x4e00 + i) for i in range(10)]
            books = []
            for a_i, author in enumerate(authors):
                bdir = root / f'{author}_集'
                bdir.mkdir()
                works = []
                for j in range(10):
                    filename = f'ch{j:03d}_{a_i}_{j}.md'
                    (bdir / filename).write_text(body, encoding='utf-8')
                    works.append(work_record(f'{a_i}-{j}', filename, body,
                                             'https://zh.wikisource.org/wiki/測試'))
                books.append({
                    'dir': bdir.name, 'author': author, 'author_died': 1936,
                    'form': 'fiction' if a_i % 2 else 'prose',
                    'works': works,
                })
            (root / '_index.json').write_text(
                json.dumps({'books': books}, ensure_ascii=False), encoding='utf-8')

            # 门槛由预注册常量定义；这里只验证「全部满足即放行」的逻辑，
            # 所以临时把 CJK 门槛降到夹具规模，真实门槛由上面的负例锁住。
            saved = self.qa.COVERAGE_THRESHOLDS
            self.qa.COVERAGE_THRESHOLDS = {**saved, 'cjk_chars': 50_000}
            try:
                report = self.qa.audit(root)
            finally:
                self.qa.COVERAGE_THRESHOLDS = saved

        self.assertTrue(report['passed'], report['findings'][:3])
        self.assertTrue(report['coverage']['passed'], report['coverage'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
