#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pre_submission_record.py — 投稿前留档卡（**只记录，不判断**）

## 为什么存在

2026-11-13 的裁决（`data/gate-c-ruling-2026-11-13.md`）是：
这份 116 本语料无法支撑任何内容判据，当前没有任何指标能指出
「哪一处会拉低签约率」。

但真实投稿账本是唯一还能走的路，而账本要能用，必须有**投稿前的留档**：
- 不可变快照（内容指纹 + 时间戳），证明判据是在结果之前产生的
- 与结果无关的描述性特征（供日后回校）
- **不写任何预测结论**——现在没有已验证指标，写结论就是编

## 硬约束

1. **不输出「通过 / 不通过 / 达到签约水平 / 距签约还差」这类判定。**
2. **不把任何指标写成「目标」「达标值」「合格线」。**
   （`goal_guard.py` 会扫这些词）
3. 每一项都写清它的**定义**，不写它的**好坏**。
4. 退出码永远 0（除非读不到稿）。

## 记录的内容

    snapshot_id       内容指纹（sha256，前 16 位）+ 时间
    work / platform   稿名与目标平台
    chars / paras     字符数、段落数
    layout            排版描述（段长分布、引号对数分布）— **零判断**
    sentences         句子层描述（句长分布、句末标点构成）
    notes             自由文本（作者自己写，工具不改）

用法：
    python pre_submission_record.py --work "F:/小说/works/边镇小吏" --platform qimao
    python pre_submission_record.py --work ... --platform qimao --out rec.json
"""
import argparse
import glob
import hashlib
import io
import json
import os
import re
import statistics as st
import sys
from datetime import datetime, timezone

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

SENT = re.compile(r'(?<=[。！？!?])')
QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')


def chapters(work):
    body = os.path.join(work, '正文')
    root = body if os.path.isdir(body) else work
    out = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        ps = []
        with io.open(path, encoding='utf-8') as f:
            for line in f:
                s = line.strip()
                if s and not s.startswith('#'):
                    ps.append(s)
        if ps:
            out.append({'file': os.path.basename(path), 'paras': ps})
    return out


def describe(chs):
    ps = [p for ch in chs for p in ch['paras']]
    text = ''.join(ps)
    ss = [x.strip() for p in ps for x in SENT.split(p) if x.strip()]
    dl = [p for p in ps if any(q in p for q in DIALOG)]
    plens = [len(p) for p in ps] or [0]
    slens = [len(s) for s in ss] or [0]
    turns = {}
    for p in dl:
        n = len(QUOTED.findall(p))
        turns[n] = turns.get(n, 0) + 1
    return {
        'chars': len(text),
        'paragraphs': len(ps),
        'sentences': len(ss),
        'chapters': len(chs),
        'layout': {
            'para_len_mean': round(st.mean(plens), 2),
            'para_len_median': st.median(plens),
            'para_len_min': min(plens),
            'para_len_max': max(plens),
            'quote_pairs_per_dialog_para_mean': round(
                sum(len(QUOTED.findall(p)) for p in dl) / len(dl), 4) if dl else None,
            'quote_pairs_histogram': {str(k): v for k, v in sorted(turns.items())},
            'dialog_para_share': round(len(dl) / len(ps), 4) if ps else None,
        },
        'sentences_desc': {
            'sent_len_mean': round(st.mean(slens), 2),
            'sent_len_median': st.median(slens),
            'end_period_share': round(sum(1 for s in ss if s.rstrip().endswith('。')) / len(ss), 4) if ss else None,
            'end_quest_share': round(sum(1 for s in ss if s.rstrip().endswith(('？', '?'))) / len(ss), 4) if ss else None,
            'end_excl_share': round(sum(1 for s in ss if s.rstrip().endswith(('！', '!'))) / len(ss), 4) if ss else None,
        },
    }


def fingerprint(work):
    h = hashlib.sha256()
    for ch in chapters(work):
        h.update(ch['file'].encode('utf-8'))
        h.update(b'\x00')
        for p in ch['paras']:
            h.update(p.encode('utf-8'))
            h.update(b'\n')
    return h.hexdigest()


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    d = describe([{'file': 'a.md', 'paras': ['“甲。”他说，“乙。”', '没有引号。']}])
    c(d['paragraphs'] == 2, '段数')
    c(d['layout']['quote_pairs_histogram'].get('2') == 1, '两对引号的段应记 1')
    c(d['layout']['dialog_para_share'] == 0.5, '对白段占比')
    c(d['sentences'] >= 3, '句数')
    # 禁止字段
    for bad in ('verdict', 'passed', 'target', 'score'):
        c(bad not in d, f'不得含判定字段 {bad}')
    if ok:
        print('SELFTEST PASS：描述字段完整、无任何判定字段')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work')
    ap.add_argument('--platform')
    ap.add_argument('--note', default='')
    ap.add_argument('--out')
    ap.add_argument('--append', default=os.path.join(DATA, 'pre-submission-records.json'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.work:
        ap.error('需要 --work')
    chs = chapters(a.work)
    if not chs:
        print('读不到稿件：%s' % a.work)
        return 1
    fp = fingerprint(a.work)
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
    rec = {
        'snapshot_id': fp[:16],
        'content_sha256': fp,
        'created_at': now,
        'work': os.path.basename(os.path.normpath(a.work)),
        'platform': a.platform,
        'tool': 'pre_submission_record.py',
        **describe(chs),
        'author_note': a.note,
        'boundary': ('本卡只记录**投稿前**的稿件描述，不含任何预测或判定。'
                     '当前没有任何已通过判别力验证的指标，因此本卡不声称'
                     '「能否签约」或「距签约还差多少」。'),
    }
    print('=== 投稿前留档 ===')
    print('  稿：%s' % rec['work'])
    print('  快照：%s（内容指纹 %s…）' % (rec['snapshot_id'], fp[:12]))
    print('  时间：%s' % now)
    print('  %d 章 / %d 段 / %d 字 / %d 句' % (
        rec['chapters'], rec['paragraphs'], rec['chars'], rec['sentences']))
    print()
    print('  排版（描述，无好坏判定）：')
    L = rec['layout']
    print('    段长 均值 %.1f / 中位 %s / 范围 %d–%d' % (
        L['para_len_mean'], L['para_len_median'], L['para_len_min'], L['para_len_max']))
    print('    对白段占比 %s；每对白段平均引号对 %s' % (
        L['dialog_para_share'], L['quote_pairs_per_dialog_para_mean']))
    print('    引号对数分布 %s' % L['quote_pairs_histogram'])
    print()
    print('  句子层（描述）：')
    S = rec['sentences_desc']
    print('    句长 均值 %.1f / 中位 %s' % (S['sent_len_mean'], S['sent_len_median']))
    print('    句末：句号 %s / 问号 %s / 感叹 %s' % (
        S['end_period_share'], S['end_quest_share'], S['end_excl_share']))
    print()
    print('  边界：%s' % rec['boundary'])

    if a.out:
        with io.open(a.out, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        print('\n[written] %s' % a.out)
    if a.append:
        arr = []
        if os.path.isfile(a.append):
            try:
                arr = json.load(io.open(a.append, encoding='utf-8')).get('records', [])
            except (OSError, ValueError):
                arr = []
        arr.append(rec)
        with io.open(a.append, 'w', encoding='utf-8', newline='\n') as f:
            json.dump({'records': arr}, f, ensure_ascii=False, indent=1)
        print('[appended] %s（共 %d 条）' % (a.append, len(arr)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
