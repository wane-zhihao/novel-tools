#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""corpus_normalize.py — 语料清洗：把抓取伪迹从样本里剔除

## 为什么需要这个（2026-11-11）

扩同题材正例后，116 本样本里有三类**抓取伪迹**污染了密度指标。
伪迹不是写法差异，是**抓取与排版差异**，必须清掉，否则闸门在量伪迹。

### 伪迹 1：半角引号 `"` 当对白定界符（23 本，正负两类都有）

```
开局丹田被废，我靠炼丹杀疯了（签约）   "这是……"        ← 半角
开局撞破女神劈腿，我转身日入十万（未签） 是"好"。        ← 半角
```

后果是**双向**的：
  * 签约书用半角 → 对白被当叙述 → dlg 偏低 → **签约书被误判成「对白过疏」**
  * 未签书用半角 → 同上 → dlg = 0 → **未签书被误判成「没有对话」**
这不是随机噪声，是**与标签相关**的——因为两类样本来自书库的不同位置。

### 伪迹 2：App 聚合文本（章节被截断 + 推广页脚）

```
九劫归元/ch001.md  12 段 1136 字，末尾是
    「PS：万水千山总是情，投我一票行不行？」
    「扫一扫·手机接着看」
    「公交地铁随意阅读，新用户享超额福利」
```

一章只有 1000 字且末尾带推广语 → 段落极长（字/段 98–215），
密度指标测的是**聚合器的切片方式**。

### 伪迹 3：页脚（9 条/本，两类都有）

「扫一扫·手机接着看」等。实测两类样本**都是 9 条**，所以不引入偏置，
但它占用段落、干扰密度，照样清掉。

## 本工具做什么

1. 半角 `"` → 全角 `“`/`”`（成对配对，中文语境按出现顺序交替）
2. 删页脚行（按已知推广语模式）
3. **删掉段数过少的章**（< 12 段视为聚合切片，不是完整章节）
4. 写回并记录改动，产出清洗报告

**只改语料副本，不动原始 HTML 快照**（快照是审计证据）。
清洗前先备份，改动逐条记录在 data/corpus-normalize-report.json。

用法：
    python corpus_normalize.py --dry-run      # 只报告，不写
    python corpus_normalize.py                 # 清洗并落盘
    python corpus_normalize.py --restore       # 从备份还原
"""
import argparse
import glob
import io
import json
import os
import re
import shutil
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')
CORPUS = os.path.join(PLATFORMS_ROOT, 'zongheng', 'corpus')
BACKUP = os.path.join(CORPUS, '_backup_pre_normalize')

# 推广页脚 / 站点插入语（整行匹配）
FOOTER_PATTERNS = [
    re.compile(r'^扫一扫'),
    re.compile(r'^公交地铁随意阅读'),
    re.compile(r'^手机接着看'),
    re.compile(r'^PS[:：]'),
    re.compile(r'^（?本书?由.{0,20}提供'),
    re.compile(r'^[（(]?未完待续[）)]?$'),
    re.compile(r'^PS[：:]'),
    re.compile(r'^最新章节地址'),
    re.compile(r'^天才一秒记住.{0,10}www'),
    re.compile(r'^\d{1,2}月\d{1,2}日更新'),
]
# 一章少于这么多段 → 视为聚合切片
MIN_PARAS_PER_CHAPTER = 12


def ascii_quote_pairs(text):
    """把半角 " 归一为全角 “ ”。

    ## 难点：同一行里可能**混用**两种引号

    实测残留的 41 处都是混用，例如：

    ```
    “轰——"                ← 全角开 + 半角闭
    "唉呀妈呀，江老三这说没就没了啊。”   ← 半角开 + 全角闭
    ```

    **按行交替配对处理不了这种情况**——一行里只有 1 个半角引号，
    交替法只能猜，猜错就造出悬空的全角引号。

    ## 做法：先数全角引号的配对情况，再决定半角引号该开还是该闭

    对每一行：
      1. 统计全角 `“` 与 `”` 的个数。
      2. 若 `“` 多于 `”`（有未闭的全角开引号），则**下一个半角引号是闭引号** → `”`
      3. 若 `”` 多于 `“`，则**下一个半角引号是开引号** → `“`
      4. 若两边相等（该行没有全角引号），则半角引号按出现顺序交替
         （第 1、3、5… 为开，第 2、4、6… 为闭）；落单的最后 1 个保持半角。
    """
    out_lines = []
    n_conv = 0
    for line in text.split('\n'):
        if '"' not in line:
            out_lines.append(line)
            continue
        n_open = line.count('“')
        n_close = line.count('”')
        parts = line.split('"')
        n_quotes = len(parts) - 1
        rebuilt = [parts[0]]
        for i in range(1, len(parts)):
            if n_open > n_close:
                q = '”'          # 有未闭的全角开引号 → 这里是闭
                n_close += 1
            elif n_close > n_open:
                q = '“'          # 有未闭的全角闭引号 → 这里是开
                n_open += 1
            else:
                # 该行没有全角引号 → 交替配对；落单的最后一个保持半角
                if n_quotes % 2 == 1 and i == n_quotes:
                    q = '"'
                else:
                    q = '“' if (i % 2 == 1) else '”'
            rebuilt.append(q + parts[i])
        s = ''.join(rebuilt)
        n_conv += s.count('“') + s.count('”') - (n_open + n_close)
        out_lines.append(s)
    return '\n'.join(out_lines), n_conv


def clean_text(text):
    """返回 (清洗后文本, 统计)。"""
    stats = {'ascii_quotes': 0, 'footer_lines': 0, 'short_chapter': False}
    text, stats['ascii_quotes'] = ascii_quote_pairs(text)
    lines = text.split('\n')
    kept = []
    for ln in lines:
        s = ln.strip()
        if s and any(p.search(s) for p in FOOTER_PATTERNS):
            stats['footer_lines'] += 1
            continue
        kept.append(ln)
    text = '\n'.join(kept)
    paras = [p for p in text.split('\n') if p.strip()]
    if len(paras) < MIN_PARAS_PER_CHAPTER:
        stats['short_chapter'] = True
    return text, stats


def book_dirs():
    for sub in ('positive_store', 'negative_unsigned'):
        root = os.path.join(CORPUS, sub)
        if not os.path.isdir(root):
            continue
        for d in sorted(glob.glob(os.path.join(root, '*'))):
            if os.path.isdir(d):
                yield sub, d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--restore', action='store_true')
    ap.add_argument('--report', default=os.path.join(DATA, 'corpus-normalize-report.json'))
    a = ap.parse_args()

    if a.restore:
        if not os.path.isdir(BACKUP):
            print(f'没有备份目录：{BACKUP}', file=sys.stderr)
            return 2
        n = 0
        for sub, d in book_dirs():
            rel = os.path.relpath(d, CORPUS)
            src = os.path.join(BACKUP, rel)
            if not os.path.isdir(src):
                continue
            for f in glob.glob(os.path.join(src, '*.md')):
                shutil.copy2(f, os.path.join(d, os.path.basename(f)))
            n += 1
        print(f'已从备份还原 {n} 本')
        return 0

    report = {'date': '2026-11-11', 'books': [], 'totals': {
        'ascii_quotes': 0, 'footer_lines': 0, 'short_chapters_dropped': 0,
        'books_touched': 0}}
    for sub, d in book_dirs():
        files = sorted(glob.glob(os.path.join(d, '*.md')))
        rec = {'dir': os.path.relpath(d, CORPUS), 'chapters': len(files),
               'ascii_quotes': 0, 'footer_lines': 0, 'dropped_chapters': []}
        for f in files:
            orig = io.open(f, encoding='utf-8').read()
            cleaned, st = clean_text(orig)
            rec['ascii_quotes'] += st['ascii_quotes']
            rec['footer_lines'] += st['footer_lines']
            if st['short_chapter']:
                rec['dropped_chapters'].append(os.path.basename(f))
                report['totals']['short_chapters_dropped'] += 1
                if not a.dry_run:
                    # **先备份再删**（2026-11-11 审计 NORMALIZE-01）：
                    # 旧实现这里直接 os.remove，备份块在 continue 之后 →
                    # 这 6 章永久丢失，--restore 还原不回来。
                    bak = os.path.join(BACKUP, rec['dir'])
                    os.makedirs(bak, exist_ok=True)
                    dst = os.path.join(bak, os.path.basename(f))
                    if not os.path.isfile(dst):
                        shutil.copy2(f, dst)
                    os.remove(f)
                continue
            if cleaned != orig and not a.dry_run:
                bak = os.path.join(BACKUP, rec['dir'])
                os.makedirs(bak, exist_ok=True)
                if not os.path.isfile(os.path.join(bak, os.path.basename(f))):
                    shutil.copy2(f, os.path.join(bak, os.path.basename(f)))
                with io.open(f, 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(cleaned)
        report['totals']['ascii_quotes'] += rec['ascii_quotes']
        report['totals']['footer_lines'] += rec['footer_lines']
        if rec['ascii_quotes'] or rec['footer_lines'] or rec['dropped_chapters']:
            report['books'].append(rec)
            report['totals']['books_touched'] += 1

    print(f"{'书':<30}{'半角引号':>9}{'页脚行':>7}{'删章':>6}")
    for rec in report['books']:
        print(f"{rec['dir'].split(os.sep)[-1][:28]:<30}{rec['ascii_quotes']:>9}"
              f"{rec['footer_lines']:>7}{len(rec['dropped_chapters']):>6}")
    t = report['totals']
    print(f"\n合计：{t['books_touched']} 本被改动，"
          f"半角引号 {t['ascii_quotes']} 个，页脚行 {t['footer_lines']} 行，"
          f"删章 {t['short_chapters_dropped']} 章")
    if a.dry_run:
        print('\n[dry-run] 未写盘')
    else:
        print(f'\n备份在 {BACKUP}')
    with io.open(a.report, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f'→ {a.report}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
