#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prose_metrics.py — 行文节奏度量（可复现任一稿 vs 签约语料）

为什么单独成工具：
  「对话占比」「连续对话行数」「说/道 标签率」这三个数在多次改写里被反复引用，
  但此前是临时脚本现算的。临时脚本改一次参数，历史数字就不可比。本工具固定口径，
  语料与待测稿用**同一段代码**计算，输出逐档对照，任何数字都能一键复跑。

口径定义（写死，不得在各处另立）：
  - 正文：目录下全部 .md，去掉以 # 开头的标题行
  - 字数：CJK 统一表意文字个数（不含标点、数字、空白）
  - 对话占比：弯引号 “…” 内的 CJK 字数 / 总 CJK 字数
  - 连续对话行：连续的、以 “ 开头的非空行，取全篇最长
  - 说/道 标签率：带叙述标签的对话行 / 全部对话行
      **标签只在引号外找**——引号内的「你说」「我说」是台词，不是叙述标签，
      计入会把干净的对白误判成标签滥用。引号外仍须排除「知道」「道理」等词。
  - 段落中位/最大值：CJK 字数
  - 短段率：**叙述性**短段（≤12 CJK 字、不以引号开头）占全部段落的比
      对应余华的「一句顶一段」：关键信息用最少的字，独立成段。
      排除对话段，因为对话段天然短，计进去会把节奏差异抹平。

用法：
  python -X utf8 prose_metrics.py --book works/边镇小吏
  python -X utf8 prose_metrics.py --corpus platforms/qimao/corpus/positive
  python -X utf8 prose_metrics.py --book works/边镇小吏 --corpus platforms/qimao/corpus/positive
  python -X utf8 prose_metrics.py --book ... --json out.json
"""
import argparse
import glob
import io
import json
import os
import re
import statistics as st
import sys

CJK = re.compile(r'[一-鿿]')
DIALOG = re.compile(r'“[^”]{1,400}”')
TAG = re.compile(r'说|道')          # 说 / 道
TAG_FALSE = re.compile(r'知道|道理|道路|道欠|道人|难道|味道')
CH = re.compile(r'第(\d{1,4})章')


def read_book(path):
    """读一本书的正文；优先 正文/ 子目录。返回 [(文件名, 文本)]。"""
    body = os.path.join(path, '正文')
    d = body if os.path.isdir(body) else path
    files = sorted(glob.glob(os.path.join(d, '*.md')))
    if not files:
        return []
    return [(os.path.basename(f), io.open(f, encoding='utf-8', errors='replace').read())
            for f in files]


def outside_quotes(s):
    """一段文字里、弯引号之外的部分（叙述层）。"""
    return DIALOG.sub('', s)


def metrics(text):
    n = len(CJK.findall(text))
    if not n:
        return None
    lines = [l.strip() for l in text.splitlines()
             if l.strip() and not l.lstrip().startswith('#')]
    run = best = 0
    for s in lines:
        if s.startswith('“'):
            run += 1
            best = max(best, run)
        else:
            run = 0
    # 对话行 = 任何含一段完整 “…” 的行。
    # 只认「以引号开头」的行会漏掉 `马金标对红裙女子道：“……”` 这种
    # 说话人前置的写法——签约语料里这种写法很常见，漏掉会让标签率虚高。
    dlg_lines = [s for s in lines if DIALOG.search(s)]
    tagged = 0
    for s in dlg_lines:
        body = TAG_FALSE.sub('', outside_quotes(s))
        if TAG.search(body):
            tagged += 1
    dialog_chars = sum(len(CJK.findall(x)) for x in DIALOG.findall(text))
    paras = [p for p in text.splitlines() if p.strip() and CJK.findall(p)]
    lens = [len(CJK.findall(p)) for p in paras]
    body_paras = [p.strip() for p in paras if not p.strip().startswith('“')]
    short_paras = [p for p in body_paras if len(CJK.findall(p)) <= 12]
    return {
        'chars': n,
        'dialog_pct': round(dialog_chars / n * 100, 2),
        'max_dialog_run': best,
        'tag_rate': round(tagged / len(dlg_lines), 3) if dlg_lines else 0.0,
        'dialog_lines': len(dlg_lines),
        'para_median': round(st.median(lens), 1) if lens else 0,
        'para_max': max(lens) if lens else 0,
        'short_para_pct': round(len(short_paras) / len(paras) * 100, 1) if paras else 0.0,
    }


def book_metrics(path):
    parts = read_book(path)
    if not parts:
        return None
    text = '\n'.join(t for _, t in parts)
    m = metrics(text)
    if m:
        m['book'] = os.path.basename(os.path.normpath(path))
        m['files'] = len(parts)
    return m


def summarize(rows):
    if not rows:
        return {}
    keys = ['dialog_pct', 'max_dialog_run', 'tag_rate', 'para_median', 'para_max',
            'short_para_pct']
    out = {'books': len(rows)}
    for k in keys:
        vals = [r[k] for r in rows if r.get(k) is not None]
        if not vals:
            continue
        out[k] = {
            'min': round(min(vals), 2),
            'median': round(st.median(vals), 2),
            'max': round(max(vals), 2),
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', help='单本目录（含 正文/ 或直接放 .md）')
    ap.add_argument('--corpus', action='append',
                    help='语料根目录，其下每个子目录是一本书；可重复给多次以合并统计')
    ap.add_argument('--json', help='把结果写进该 JSON 文件')
    a = ap.parse_args()
    if not a.book and not a.corpus:
        ap.error('至少给 --book 或 --corpus')

    result = {}
    if a.corpus:
        rows = []
        for root in a.corpus:
            for d in sorted(glob.glob(os.path.join(root, '*'))):
                if os.path.isdir(d):
                    m = book_metrics(d)
                    if m:
                        rows.append(m)
        result['corpus'] = {'roots': a.corpus, 'rows': rows, 'summary': summarize(rows)}
        s = result['corpus']['summary']
        print(f'== 语料 {", ".join(a.corpus)}  共 {s.get("books", 0)} 本 ==')
        print(f'{"指标":<18}{"最小":<10}{"中位":<10}{"最大":<10}')
        for k in ['dialog_pct', 'max_dialog_run', 'tag_rate', 'para_median', 'para_max',
                  'short_para_pct']:
            if k in s:
                print(f'{k:<18}{s[k]["min"]:<10}{s[k]["median"]:<10}{s[k]["max"]:<10}')

    if a.book:
        m = book_metrics(a.book)
        if not m:
            print(f'[ERROR] 读不到正文：{a.book}', file=sys.stderr)
            return 2
        result['book'] = m
        print(f'== 待测 {m["book"]}  {m["chars"]} 字 / {m["files"]} 文件 ==')
        print(f'对话占比 {m["dialog_pct"]}%  最长连续对话 {m["max_dialog_run"]} 行  '
              f'标签率 {m["tag_rate"]}  段落中位 {m["para_median"]}  段落最大 {m["para_max"]}  '
              f'短段率 {m["short_para_pct"]}%')

    if a.json:
        io.open(a.json, 'w', encoding='utf-8').write(
            json.dumps(result, ensure_ascii=False, indent=1))
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
