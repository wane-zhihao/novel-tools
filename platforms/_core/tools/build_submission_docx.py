#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_submission_docx.py — 把稿子打成可投的单一 Word 文档

## 为什么单独一个工具

上一版是把 Markdown 直接倒进 docx，结果：
  * 18 处 `***` 场景分隔符原样进了 Word（三个星号）
  * 大纲部分的 `**加粗**` 语法残留 9 段
  * 大纲里的人物表是 `|` 表格，Word 里全是竖线

## 本工具做的事

1. 正文：`***` → 居中分隔线（Word 里是排版符号，不是文本）
2. 大纲：剥掉 `**`、把 `|` 表格转成真正的 Word 表格
3. 统一字体、字号、行距、段间距
4. 输出后**自检**：读回 docx，确认没有残留 Markdown 语法

用法：
    python build_submission_docx.py --book "F:/小说/works/边镇小吏" \
        --title "边镇小吏" --out "F:/小说/works/边镇小吏/投稿包_边镇小吏.docx"
    python build_submission_docx.py --selftest
"""
import argparse
import glob
import io
import os
import re
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')


def read(p):
    with io.open(p, encoding='utf-8') as f:
        return f.read()


def _chapter_sort_key(path):
    base = os.path.basename(path)
    m = re.search(r'(?:第\s*0*(\d{1,4})\s*章|ch\s*0*(\d{1,4}))', base, re.I)
    if m:
        num = int(m.group(1) or m.group(2))
        return (0, num, base)
    return (1, 0, base)


def chapters(book):
    body = os.path.join(book, '正文')
    root = body if os.path.isdir(body) else book
    files = [
        p for p in glob.glob(os.path.join(root, '*.md'))
        if '_原稿_' not in os.path.basename(p)
        and not os.path.basename(p).startswith('_')
        and not os.path.basename(p).endswith('~')
        and os.path.basename(p) not in {'relay.md', '简介.md'}
    ]
    return sorted(files, key=_chapter_sort_key)


def _discover_outlines(book, outline_path=None):
    """按优先序发现大纲文件：显式指定 > 大纲/大纲.md > 卷纲_第*卷.md + 目录_*.md。"""
    if outline_path and os.path.isfile(outline_path):
        return [outline_path]
    legacy = os.path.join(book, '大纲', '大纲.md')
    if os.path.isfile(legacy):
        return [legacy]
    odir = os.path.join(book, '大纲')
    if not os.path.isdir(odir):
        return []
    vols = sorted(glob.glob(os.path.join(odir, '卷纲_*.md')))
    cats = sorted(glob.glob(os.path.join(odir, '目录_*.md')))
    extra = [p for p in (vols + cats) if '_原稿_' not in os.path.basename(p)]
    return extra


def _title_from_filename(path: str) -> str:
    """从章文件名还原规范标题：`第001章_三号床子趴窝第三天.md` → `第001章 三号床子趴窝第三天`。

    **为什么需要它**（2026-11-29 实测）：

    章文件里**首行就是正文**，没有 `# 第N章 标题` 这一行
    （标题只存在于文件名）。于是 `parse_chapter` 返回 `title=None`，
    调用方回退到 `os.path.basename(path)` ——**把文件名原样打进 docx**：

        第001章_三号床子趴窝第三天.md      ← 带 .md 后缀和下划线

    这是编辑打开 docx 第一眼就看到的九行标题。
    docx 是最终交付物，标题格式错误等于交付质量不合格。

    这里只做**格式还原**，不编造内容：下划线换空格、去掉 `.md`。
    """
    base = os.path.basename(path or "")
    stem = os.path.splitext(base)[0]
    # `第001章_标题` → `第001章 标题`；`第001章` 无标题时原样
    stem = stem.replace("_", " ").strip()
    # 多余空白压成一个
    stem = re.sub(r"\s+", " ", stem)
    return stem or base


def parse_chapter(text):
    """返回 (标题, [段落])。标题取自 `# ` 行。"""
    title, out = None, []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('# ') and title is None:
            title = s[2:].strip()
            continue
        out.append(s)
    return title, out


def parse_outline(text):
    """把大纲拆成块：
        ('heading', level, text)
        ('para', text)
        ('table', [rows])
        ('bullet', text)
    """
    blocks = []
    table = []
    for line in text.splitlines():
        s = line.rstrip()
        if not s.strip():
            if table:
                blocks.append(('table', table)); table = []
            continue
        if s.strip().startswith('|'):
            cells = [c.strip() for c in s.strip().strip('|').split('|')]
            if all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c):
                continue           # 分隔行
            table.append(cells)
            continue
        if table:
            blocks.append(('table', table)); table = []
        m = re.match(r'^(#{1,3})\s+(.*)', s)
        if m:
            blocks.append(('heading', len(m.group(1)), m.group(2).strip()))
            continue
        if re.match(r'^\s*[-*]\s+', s):
            blocks.append(('bullet', re.sub(r'^\s*[-*]\s+', '', s).strip()))
            continue
        blocks.append(('para', s.strip()))
    if table:
        blocks.append(('table', table))
    return blocks


def strip_bold(s):
    return re.sub(r'\*\*(.+?)\*\*', r'\1', s).replace('**', '')


def _build_pure_ooxml(title, blurb_paras, chap_items, outline_items, out):
    """零依赖标准库 OOXML (.docx) 构造器（无 python-docx 时自动降级使用，支持章节、段落、表格）。"""
    import zipfile
    from xml.sax.saxutils import escape

    def _p_xml(text, style=None, center=False, indent=False, bold=False, space_before=0, space_after=0):
        ppr = []
        if style:
            ppr.append(f'<w:pStyle w:val="{escape(style)}"/>')
        if center:
            ppr.append('<w:jc w:val="center"/>')
        if indent:
            ppr.append('<w:ind w:firstLine="403"/>')
        if space_before or space_after:
            ppr.append(f'<w:spacing w:before="{space_before}" w:after="{space_after}"/>')
        rpr = '<w:rPr><w:b/></w:rPr>' if bold else ''
        ppr_xml = f'<w:pPr>{"".join(ppr)}</w:pPr>' if ppr else ''
        return f'<w:p>{ppr_xml}<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'

    def _tbl_xml(rows):
        if not rows:
            return ''
        cols = max(len(r) for r in rows)
        tr_list = []
        for r in rows:
            tcs = []
            for j in range(cols):
                val = strip_bold(r[j]) if j < len(r) else ''
                tcs.append(f'<w:tc>{_p_xml(val)}</w:tc>')
            tr_list.append(f'<w:tr>{"".join(tcs)}</w:tr>')
        return f'<w:tbl><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/><w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders></w:tblPr>{"".join(tr_list)}</w:tbl>'

    parts = [_p_xml(title, style='Title', center=True, bold=True, space_after=240)]
    if blurb_paras:
        parts.append(_p_xml('作品简介', style='Heading1', center=True, bold=True, space_before=240, space_after=120))
        for bp_line in blurb_paras:
            parts.append(_p_xml(bp_line))
    for ch_title, paras in chap_items:
        parts.append(_p_xml(ch_title, style='Heading1', bold=True, space_before=360, space_after=200))
        for t in paras:
            if t == '***' or re.fullmatch(r'\*{3,}', t):
                parts.append(_p_xml('＊　＊　＊', center=True, space_before=120, space_after=120))
            else:
                parts.append(_p_xml(t, indent=True))
    if outline_items:
        parts.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        parts.append(_p_xml('作品大纲', style='Heading1', center=True, bold=True, space_after=180))
        for b in outline_items:
            kind = b[0]
            if kind == 'heading':
                parts.append(_p_xml(strip_bold(b[2]), style=f'Heading{min(3, b[1])}', bold=True, space_before=180, space_after=100))
            elif kind == 'bullet':
                parts.append(_p_xml(f'• {strip_bold(b[1])}'))
            elif kind == 'table':
                parts.append(_tbl_xml(b[1]))
            else:
                parts.append(_p_xml(strip_bold(b[1])))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(parts)}<w:sectPr/></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '</Relationships>'
    )
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('[Content_Types].xml', content_types)
        zf.writestr('_rels/.rels', rels)
        zf.writestr('word/document.xml', doc_xml)


def _read_pure_ooxml(path):
    """纯标准库读取 docx 的所有段落文本与表格个数（与 verify 同口径）。"""
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    with zipfile.ZipFile(path, 'r') as zf:
        xml_bytes = zf.read('word/document.xml')
    root = ET.fromstring(xml_bytes)
    tables = len(root.findall('.//w:tbl', ns))
    ps = []
    for p in root.findall('.//w:p', ns):
        txt = ''.join(t.text or '' for t in p.findall('.//w:t', ns))
        if txt.strip():
            ps.append(txt)
    return ps, tables


def build(book, title, out, outline_path=None, blurb_path=None, include_outline=True):
    blurb_paras = []
    bp = blurb_path or os.path.join(book, '投稿包', '作品简介.txt')
    if os.path.isfile(bp):
        blurb_paras = [line.strip() for line in read(bp).splitlines() if line.strip()]

    chap_items = []
    n_scene = 0
    for path in chapters(book):
        ch_title, paras = parse_chapter(read(path))
        if not paras:
            continue
        for t in paras:
            if t == '***' or re.fullmatch(r'\*{3,}', t):
                n_scene += 1
        chap_items.append((ch_title or _title_from_filename(path), paras))

    outline_blocks = []
    if include_outline:
        for op in _discover_outlines(book, outline_path=outline_path):
            outline_blocks.extend(parse_outline(read(op)))

    try:
        from docx import Document
        from docx.shared import Pt, Inches
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
        from docx.oxml.ns import qn
        has_python_docx = True
    except ModuleNotFoundError:
        has_python_docx = False

    if not has_python_docx:
        _build_pure_ooxml(title, blurb_paras, chap_items, outline_blocks, out)
        return {'chapters': len(chap_items), 'scene_breaks': n_scene,
                'outline_blocks': len(outline_blocks), 'blurb_paras': len(blurb_paras),
                'path': out, 'size': os.path.getsize(out), 'backend': 'pure-ooxml'}

    doc = Document()
    normal = doc.styles['Normal']
    normal.font.name = '宋体'
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
    pf = normal.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = 1.5
    pf.space_after = Pt(0)

    def add_body(text, indent=True):
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Inches(0.28) if indent else None
        p.add_run(text)
        return p

    def add_scene_break():
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(6)
        p.add_run('＊　＊　＊')

    h = doc.add_heading(title, level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER

    if blurb_paras:
        hh = doc.add_heading('作品简介', level=1)
        hh.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for s in blurb_paras:
            add_body(s, indent=False)

    for ch_title, paras in chap_items:
        hp = doc.add_heading(ch_title, level=1)
        hp.paragraph_format.space_before = Pt(18)
        hp.paragraph_format.space_after = Pt(10)
        for t in paras:
            if t == '***' or re.fullmatch(r'\*{3,}', t):
                add_scene_break()
            else:
                add_body(t)

    if outline_blocks:
        doc.add_page_break()
        hh = doc.add_heading('作品大纲', level=1)
        hh.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for b in outline_blocks:
            kind = b[0]
            if kind == 'heading':
                level = min(3, b[1])
                doc.add_heading(strip_bold(b[2]), level=level)
            elif kind == 'bullet':
                doc.add_paragraph(strip_bold(b[1]), style='List Bullet')
            elif kind == 'table':
                rows = b[1]
                if not rows:
                    continue
                cols = max(len(r) for r in rows)
                tb = doc.add_table(rows=len(rows), cols=cols)
                tb.style = 'Table Grid'
                for i, r in enumerate(rows):
                    for j in range(cols):
                        tb.cell(i, j).text = strip_bold(r[j]) if j < len(r) else ''
            else:
                add_body(strip_bold(b[1]), indent=False)

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    doc.save(out)
    return {'chapters': len(chap_items), 'scene_breaks': n_scene,
            'outline_blocks': len(outline_blocks), 'blurb_paras': len(blurb_paras),
            'path': out, 'size': os.path.getsize(out), 'backend': 'python-docx'}


def verify(path, book):
    """读回 docx 自检：不得残留 Markdown 语法；正文段必须齐全。"""
    try:
        from docx import Document
        d = Document(path)
        ps = [p.text for p in d.paragraphs if p.text.strip()]
        tables = len(d.tables)
    except ModuleNotFoundError:
        ps, tables = _read_pure_ooxml(path)

    residue = [t for t in ps if '**' in t or re.fullmatch(r'\*{3,}', t) or '|---' in t]
    src = []
    for f in chapters(book):
        _t, paras = parse_chapter(read(f))
        src.extend(x for x in paras if not re.fullmatch(r'\*{3,}', x))
    docset = set(ps)
    missing = [t for t in src if t not in docset]
    return {'paragraphs': len(ps), 'tables': tables,
            'markdown_residue': residue, 'missing_source_paragraphs': missing}


def selftest():
    import tempfile
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    b = parse_outline('## 标题\n**加粗**段落\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- 项目\n')
    kinds = [x[0] for x in b]
    c('heading' in kinds, '应识别标题')
    c('table' in kinds, '应识别表格')
    c('bullet' in kinds, '应识别列表项')
    tb = [x for x in b if x[0] == 'table'][0][1]
    c(tb == [['a', 'b'], ['1', '2']], f'表格解析错误：{tb}')
    c(strip_bold('**甲**乙') == '甲乙', '去加粗失败')

    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文'); os.makedirs(body)
        with io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8') as f:
            f.write('# 第001章 甲\n\n第一段。\n\n***\n\n第二段。\n')
        ol = os.path.join(d, '大纲'); os.makedirs(ol)
        with io.open(os.path.join(ol, '大纲.md'), 'w', encoding='utf-8') as f:
            f.write('# 大纲\n\n## 人物\n\n| 名 | 定位 |\n|---|---|\n| 甲 | 主 |\n')
        bl = os.path.join(d, '投稿包'); os.makedirs(bl)
        with io.open(os.path.join(bl, '作品简介.txt'), 'w', encoding='utf-8') as f:
            f.write('这是一句简介。\n\n这是第二段简介。\n')
        out = os.path.join(d, 'o.docx')
        r = build(d, '测试书', out)
        c(r['chapters'] == 1, '章数应为 1')
        c(r.get('blurb_paras') == 2, f'简介段数应为 2，实际 {r.get("blurb_paras")}')
        c(r['scene_breaks'] == 1, '场景分隔应被识别')
        v = verify(out, d)
        c(not v['markdown_residue'], f'残留 markdown：{v["markdown_residue"]}')
        c(not v['missing_source_paragraphs'],
          f'正文缺段：{v["missing_source_paragraphs"]}')
        c(v['tables'] == 1, f'应生成 1 个表格，实际 {v["tables"]}')

        # 验证多卷大纲自动发现（无 大纲/大纲.md 时自动拼合 卷纲_*.md + 目录_*.md）
        os.remove(os.path.join(ol, '大纲.md'))
        with io.open(os.path.join(ol, '卷纲_第一卷.md'), 'w', encoding='utf-8') as f:
            f.write('# 第一卷卷纲\n\n- **主线**：反击破局\n')
        with io.open(os.path.join(ol, '目录_第1卷.md'), 'w', encoding='utf-8') as f:
            f.write('1. 掀桌\n')
        out2 = os.path.join(d, 'o_multi.docx')
        r2 = build(d, '多卷测试书', out2)
        c(r2['outline_blocks'] >= 3, f'多卷大纲应自动合并，实际 {r2["outline_blocks"]}')
        v2 = verify(out2, d)
        c(not v2['markdown_residue'] and not v2['missing_source_paragraphs'], '多卷产物自检应通过')

    if ok:
        print('SELFTEST PASS：大纲解析、场景分隔、无 markdown 残留、正文齐全、表格生成')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--title')
    ap.add_argument('--out')
    ap.add_argument('--outline')
    ap.add_argument('--blurb', help='作品简介文件（txt/md）；缺省取 <book>/投稿包/作品简介.txt')
    ap.add_argument('--split-outline', action='store_true', help='拆分为正文与大纲两份 docx')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.book or not a.out:
        ap.error('需要 --book 与 --out')
    title = a.title or os.path.basename(os.path.normpath(a.book))
    if a.split_outline:
        r = build(a.book, title, a.out, a.outline, a.blurb, include_outline=False)
        out_ol = os.path.splitext(a.out)[0] + '_大纲.docx'
        _build_pure_ooxml(f'{title}（大纲）', [], [],
                          [b for op in _discover_outlines(a.book, a.outline) for b in parse_outline(read(op))],
                          out_ol)
    else:
        r = build(a.book, title, a.out, a.outline, a.blurb)
    print('=== 生成投稿文档 ===')
    print('  %s' % r['path'])
    print('  %d 章 / %d 处场景分隔 / 简介 %d 段 / 大纲 %d 块 / %.0f KB'
          % (r['chapters'], r['scene_breaks'], r.get('blurb_paras', 0),
             r['outline_blocks'], r['size'] / 1024))
    v = verify(r['path'], a.book)
    print()
    print('=== 自检 ===')
    print('  段落 %d，表格 %d' % (v['paragraphs'], v['tables']))
    print('  残留 Markdown：%d 段' % len(v['markdown_residue']))
    for t in v['markdown_residue'][:5]:
        print('     %r' % t[:50])
    print('  正文缺段：%d' % len(v['missing_source_paragraphs']))
    for t in v['missing_source_paragraphs'][:5]:
        print('     缺：%s' % t[:50])
    if v['markdown_residue'] or v['missing_source_paragraphs']:
        print()
        print('**自检未通过，不要投。**')
        return 1
    print()
    print('自检通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
