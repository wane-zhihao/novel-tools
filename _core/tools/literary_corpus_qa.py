#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""literary_corpus_qa.py — 公版文学工艺参照语料的独立质量门。

它只核验本地派生语料，不下载、不改写任何文本。文学语料不得作为签约标签；
本工具只回答它能否作为三维工艺对照的干净、可追溯输入。
"""
import argparse
from datetime import date
import hashlib
import io
import json
import re
import sys
import unicodedata
from pathlib import Path


HERE = Path(__file__).resolve().parent
CORE = HERE.parent
DEFAULT_ROOT = CORE / 'corpus' / 'literary_pd'
COPYRIGHT_TERM_YEARS = 50
MIN_WORK_CJK = 300
# 2026-11-09 预注册：多少语料才算「足够多」。
# 这些数字在扩样开始前写定，不由现有语料倒推；它们不是「高工艺」认证，
# 只回答「样本框是否覆盖到可以做描述性参照」。
COVERAGE_THRESHOLDS = {
    'authors': 10,
    'works': 100,
    'cjk_chars': 500_000,
    'forms': ['fiction', 'prose'],
    'max_author_cjk_share': 0.35,
}
CJK = re.compile(r'[一-鿿]')
DIRECT_QUOTES = re.compile(r'[「」『』]')
EDITORIAL_VARIANT = re.compile(
    r'(?:一作|一說|一说)\s*[「『“]'
    r'|(?:異文|异文)\s*[：:]'
    r'|(?:單行本|单行本|連載本|连载本)\s*[：:]'
)
BOILERPLATE_LINES = (
    re.compile(r'^\s*(?:作者|Author)\s*[：:]'),
    re.compile(r'^\s*(?:此版本取自|本版本取自|本頁版本取自|本页版本取自)'),
    re.compile(r'^\s*(?:版本信息|版本資訊)\s*$'),
    re.compile(r'^\s*本作品(?:現時|现时|的作者|在).*(?:公有領域|公有领域|版權|版权)'),
    re.compile(r'^\s*(?:分類|分类)\s*[：:]'),
    re.compile(r'^\s*(?:檢索自|检索自)'),
    re.compile(r'^\s*(?:↑?返回頂部|↑?返回顶部)\s*$'),
)


def copyright_cutoff(today=None):
    today = today or date.today()
    return today.year - COPYRIGHT_TERM_YEARS - 1


def cjk_count(text):
    return len(CJK.findall(text))


def _title_key(value):
    value = unicodedata.normalize('NFKC', value or '')
    value = re.sub(r'\s*[（(][^（）()]+[）)]\s*$', '', value)
    return re.sub(r'\s+', '', value)


def _finding(report, code, path, message):
    report['findings'].append({
        'severity': 'BLOCK',
        'code': code,
        'path': str(path),
        'message': message,
    })


def _read_index(root, report):
    path = root / '_index.json'
    if not path.is_file():
        _finding(report, 'MISSING_INDEX', path, '缺少 _index.json，无法追溯来源。')
        return None
    try:
        with io.open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        _finding(report, 'INVALID_INDEX', path, f'_index.json 不可读：{type(exc).__name__}')
        return None


def _has_boilerplate(text):
    return any(pattern.search(line) for line in text.splitlines() for pattern in BOILERPLATE_LINES)


def audit(root=DEFAULT_ROOT):
    """独立复核一份文学参照语料，返回 JSON 可序列化报告。"""
    root = Path(root)
    report = {
        'root': str(root),
        'passed': False,
        'summary': {'books': 0, 'works': 0, 'cjk_chars': 0, 'blocked': 0,
                    'authors': 0, 'forms': {}, 'max_author_cjk_share': None},
        'findings': [],
        'note': 'PUBLIC_DOMAIN_LITERARY 仅作工艺参照，绝不是签约正例。',
    }
    index = _read_index(root, report)
    if not isinstance(index, dict):
        report['summary']['blocked'] = len(report['findings'])
        return report

    books = index.get('books')
    if not isinstance(books, list) or not books:
        _finding(report, 'EMPTY_BOOKS', root / '_index.json', '索引中没有作品集合。')
        report['summary']['blocked'] = len(report['findings'])
        return report

    # 只用于发现前导区的同集导航泄漏，绝不据此修改正文。
    indexed_titles = set()
    for book in books:
        if isinstance(book, dict):
            for work in book.get('works') or []:
                if isinstance(work, dict):
                    key = _title_key(work.get('title'))
                    if key:
                        indexed_titles.add(key)

    seen_files = set()
    author_cjk = {}
    for book in books:
        if not isinstance(book, dict):
            _finding(report, 'INVALID_BOOK_RECORD', root / '_index.json', 'book 记录不是对象。')
            continue
        name = book.get('dir')
        book_dir = root / str(name or '<missing-dir>')
        if not name or not book_dir.is_dir():
            _finding(report, 'MISSING_BOOK_DIR', book_dir, '索引指向的书目目录不存在。')
            continue
        report['summary']['books'] += 1
        author = book.get('author') or '?'
        form = book.get('form') or 'unspecified'
        report['summary']['forms'][form] = report['summary']['forms'].get(form, 0) + 1
        died = book.get('author_died')
        cutoff = copyright_cutoff()
        if not isinstance(died, int) or died > cutoff:
            _finding(report, 'COPYRIGHT_UNVERIFIED', book_dir,
                     f'作者去世年份必须为不晚于 {cutoff} 的整数。')

        works = book.get('works')
        if not isinstance(works, list) or not works:
            _finding(report, 'EMPTY_BOOK', book_dir, '书目没有可审计篇目。')
            continue
        for work in works:
            if not isinstance(work, dict):
                _finding(report, 'INVALID_WORK_RECORD', book_dir, 'work 记录不是对象。')
                continue
            filename = work.get('file')
            path = book_dir / str(filename or '<missing-file>')
            if not filename or not path.is_file():
                _finding(report, 'MISSING_WORK_FILE', path, '索引指向的篇目文件不存在。')
                continue
            relative = str(path.relative_to(root))
            if relative in seen_files:
                _finding(report, 'DUPLICATE_INDEX_FILE', path, '同一篇目被索引重复引用。')
                continue
            seen_files.add(relative)
            report['summary']['works'] += 1

            source_url = work.get('source_url')
            if not isinstance(source_url, str) or not source_url.startswith('https://zh.wikisource.org/'):
                _finding(report, 'MISSING_SOURCE_URL', path,
                         '每篇必须记录 zh.wikisource.org 的可复核来源 URL。')
            if not isinstance(work.get('pageid'), int) or not isinstance(work.get('revision'), int):
                _finding(report, 'MISSING_REVISION_PROVENANCE', path,
                         '每篇必须记录 pageid 与 revision。')

            try:
                text = path.read_text(encoding='utf-8').rstrip('\r\n')
            except OSError as exc:
                _finding(report, 'UNREADABLE_WORK_FILE', path, type(exc).__name__)
                continue
            chars = cjk_count(text)
            report['summary']['cjk_chars'] += chars
            author_cjk[author] = author_cjk.get(author, 0) + chars
            if chars < MIN_WORK_CJK:
                _finding(report, 'WORK_TOO_SHORT', path,
                         f'正文仅 {chars} 个汉字，低于最小值 {MIN_WORK_CJK}。')
            if work.get('chars') != chars:
                _finding(report, 'CHAR_COUNT_MISMATCH', path,
                         f'索引 chars={work.get("chars")!r}，实际={chars}。')
            actual_hash = hashlib.sha256(text.encode('utf-8')).hexdigest()
            if work.get('sha256') != actual_hash:
                _finding(report, 'HASH_MISMATCH', path, '正文哈希与索引不一致。')
            if DIRECT_QUOTES.search(text):
                _finding(report, 'UNNORMALIZED_QUOTES', path,
                         '仍含直角引号，dialog_pct 会被低估。')
            if _has_boilerplate(text):
                _finding(report, 'BOILERPLATE_CONTAMINATION', path,
                         '仍含维基页眉、版本说明、分类、导航或版权页脚。')
            if EDITORIAL_VARIANT.search(text):
                _finding(report, 'EDITORIAL_VARIANT', path,
                         '仍含异文、版本差异或编辑校注标记。')
            if any(unicodedata.category(ch) == 'Cf' for ch in text):
                _finding(report, 'FORMAT_CONTROL', path,
                         '仍含未声明的 Unicode 格式控制字符。')

            lead_lines = [s.strip() for s in text.splitlines() if s.strip()][:3]
            own_title = _title_key(work.get('title'))
            leaked = sorted({
                _title_key(line) for line in lead_lines
                if _title_key(line) in indexed_titles and _title_key(line) != own_title
            })
            if leaked:
                _finding(report, 'LEADING_SIBLING_TITLE', path,
                         f'正文前导区混入其他已索引作品的标题：{leaked}。')

    # 反查：磁盘中存在但索引漏记的正文不能偷偷进入后续 group()。
    for path in root.glob('*/*.md'):
        relative = str(path.relative_to(root))
        if relative not in seen_files:
            _finding(report, 'ORPHAN_WORK_FILE', path, '磁盘篇目未出现在 _index.json。')

    report['summary']['authors'] = len(author_cjk)
    if report['summary']['cjk_chars']:
        report['summary']['max_author_cjk_share'] = round(
            max(author_cjk.values()) / report['summary']['cjk_chars'], 4)
    report['summary']['blocked'] = len(report['findings'])
    report['passed'] = not report['findings']
    report['coverage'] = coverage_check(report['summary'])
    return report


def coverage_check(summary):
    """语料覆盖门槛（预注册）。与正文完整性分开：两者语义不同，各自过/不过。"""
    failed = []
    if summary['authors'] < COVERAGE_THRESHOLDS['authors']:
        failed.append('authors')
    if summary['works'] < COVERAGE_THRESHOLDS['works']:
        failed.append('works')
    if summary['cjk_chars'] < COVERAGE_THRESHOLDS['cjk_chars']:
        failed.append('cjk_chars')
    present_forms = set(summary['forms'])
    missing_forms = [f for f in COVERAGE_THRESHOLDS['forms'] if f not in present_forms]
    if missing_forms:
        failed.append('forms')
    share = summary.get('max_author_cjk_share')
    if share is None or share > COVERAGE_THRESHOLDS['max_author_cjk_share']:
        failed.append('author_share')
    return {
        'passed': not failed,
        'failed': failed,
        'thresholds': COVERAGE_THRESHOLDS,
        'observed': {
            'authors': summary['authors'],
            'works': summary['works'],
            'cjk_chars': summary['cjk_chars'],
            'forms': sorted(present_forms),
            'max_author_cjk_share': share,
        },
        'note': ('覆盖门槛只说明「样本框够不够宽」，不说明选材文学质量；'
                 '文学参照组永远不是签约标签。'),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default=str(DEFAULT_ROOT), help='文学语料目录')
    parser.add_argument('--json', help='报告写入路径')
    args = parser.parse_args()
    report = audit(args.root)
    summary = report['summary']
    print(f"文学语料 QA：{summary['books']} 部 / {summary['works']} 篇 / "
          f"{summary['cjk_chars']} 汉字 / 阻断 {summary['blocked']} 条")
    for item in report['findings']:
        print(f"[{item['code']}] {item['path']} — {item['message']}")
    print('PASS' if report['passed'] else 'BLOCK')
    coverage = report.get('coverage') or {}
    if report['passed']:
        cov = 'PASS' if coverage.get('passed') else \
            '未达覆盖门槛：' + '、'.join(coverage.get('failed') or [])
        print(f'覆盖：{cov}')
    if args.json:
        with io.open(args.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print(f'[written] {args.json}')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
