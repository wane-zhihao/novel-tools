#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frame_confound_check.py — 抽样框混杂检验（正例与负例是不是同框）

## 为什么必须有这个工具（2026-11-11）

正例（已签约）从书库第 1–2 页抓，负例（未签约）从第 1–4 页抓。
书库**按更新时间排序**——若签约书更新更频繁，它们就更靠前，
那么「签约 vs 未签��」的差别里就混进了一部分「第 1 页 vs 第 4 页」的差别。

**抽样框不同 = 比较无效。** 2026-11-09 就因为女频/男频错配吃过一次亏。

## 三条检验

1. **分批次判别力**：新批次（页码差异最大）里信号若更弱 → 混杂的迹象。
2. **同题材合并**：合并两批后 AUC 若**上升** → 页码不是主导因素
   （混杂被平均掉的话应该下降）。
3. **闸门层异常组精度**：三批的被指出书的签约比例若一致 → 新批次没有多出假阳性。

## 必须承认的限制

**这三条都是间接检验。** 直接检验是「抓同一页的签约书与未签约书，
看同页内标签与指标的关联」——那是网络操作，不在这个工具里。
输出里会写明直接检验尚未完成。

输出：data/frame-confound.json
"""
import argparse
import importlib.util
import io
import json
import os
import statistics as st
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
CORPUS = os.path.join(os.path.dirname(CORE), 'zongheng', 'corpus')


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_fc_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def new_book_dirs():
    """本轮扩样新抓的书（_index.json 里带 store_category 字段的）。"""
    out = set()
    for sub in ('positive_store', 'negative_unsigned'):
        idx = os.path.join(CORPUS, sub, '_index.json')
        if not os.path.isfile(idx):
            continue
        try:
            for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                if b.get('store_category'):
                    out.add(b.get('dir') or b.get('book_id'))
        except (OSError, ValueError):
            continue
    return out


def auc(a, b):
    if not a or not b:
        return None
    c = sum(1.0 if x > y else (0.5 if x == y else 0.0) for x in a for y in b)
    return c / (len(a) * len(b))


def batch_report(rows, label):
    s = [r for r in rows if r['label'] == 1]
    u = [r for r in rows if r['label'] == 0]
    a = auc([r['emo_d'] for r in s], [r['emo_d'] for r in u]) if (s and u) else None
    return {
        'batch': label, 'n': len(rows), 'n_signed': len(s), 'n_unsigned': len(u),
        'emo_d_auc': round(a, 4) if a is not None else None,
        'signed_median_emo_d': round(st.median([r['emo_d'] for r in s]), 4) if s else None,
        'unsigned_median_emo_d': round(st.median([r['emo_d'] for r in u]), 4) if u else None,
    }


def gate_report(rows, dgp):
    signed = [r for r in rows if r['label'] == 1]
    if not signed:
        return None
    b = dgp.bounds_from(signed)
    from collections import defaultdict
    t = defaultdict(lambda: [0, 0])
    for r in rows:
        g = dgp.dg_group(r, b)
        t[g][0] += 1
        t[g][1] += r['label']
    abnormal = sum(v[0] for k, v in t.items() if k != 'E')
    ab_signed = sum(v[1] for k, v in t.items() if k != 'E')
    ab_unsigned = abnormal - ab_signed
    return {
        'groups': {k: f'{v[1]}/{v[0]}' for k, v in sorted(t.items())},
        'abnormal_total': abnormal,
        'abnormal_signed': ab_signed,
        'abnormal_unsigned': ab_unsigned,
        # **精度 = 异常组里未签书的比例**（越高越好）——与 density_gate_pairing
        # 的 precision 口径一致。**不是** 签约书比例（那是 1-precision）。
        'abnormal_precision': round(ab_unsigned / abnormal, 4) if abnormal else None,
    }


def run():
    v2 = _load('density_gate_v2')
    dgp = _load('density_gate_pairing')
    rows = v2.collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}
    new = new_book_dirs()
    old_rows = [r for r in rows if r['book'] not in new]
    new_rows = [r for r in rows if r['book'] in new]

    batches = {
        'old_same_frame': batch_report(old_rows, '旧批次（同框最干净，页 1–3，无题材筛选）'),
        'new_mixed_pages': batch_report(new_rows, '新批次（按题材筛，正负例页码来源不同）'),
        'all': batch_report(rows, '全量'),
    }

    per_genre = {}
    for cat in sorted({r['cat'] for r in rows}):
        sub = [r for r in rows if r['cat'] == cat]
        s = [r for r in sub if r['label'] == 1]
        u = [r for r in sub if r['label'] == 0]
        old_sub = [r for r in old_rows if r['cat'] == cat]
        new_sub = [r for r in new_rows if r['cat'] == cat]
        os_ = [r for r in old_sub if r['label'] == 1]
        ou = [r for r in old_sub if r['label'] == 0]
        ns_ = [r for r in new_sub if r['label'] == 1]
        nu = [r for r in new_sub if r['label'] == 0]
        per_genre[cat] = {
            'n_signed': len(s), 'n_unsigned': len(u),
            'auc_old': round(auc([r['emo_d'] for r in os_], [r['emo_d'] for r in ou]), 4)
            if (os_ and ou) else None,
            'auc_new': round(auc([r['emo_d'] for r in ns_], [r['emo_d'] for r in nu]), 4)
            if (ns_ and nu) else None,
            'auc_merged': round(auc([r['emo_d'] for r in s], [r['emo_d'] for r in u]), 4)
            if (s and u) else None,
        }

    gates = {
        'old_same_frame': gate_report(old_rows, dgp),
        'new_mixed_pages': gate_report(new_rows, dgp),
        'all': gate_report(rows, dgp),
    }

    # 判定：合并后 AUC 普遍不降（混杂被平均掉的话应该降）
    merged_ge_new = []
    for cat, v in per_genre.items():
        if v['auc_merged'] is not None and v['auc_new'] is not None:
            merged_ge_new.append(v['auc_merged'] >= v['auc_new'] - 0.02)
    precs = [g['abnormal_precision'] for g in gates.values() if g and g['abnormal_precision'] is not None]
    verdict = {
        'merge_not_worse': (sum(merged_ge_new) >= max(1, len(merged_ge_new) - 1)),
        'precision_consistent': (max(precs) - min(precs) <= 0.05) if precs else None,
        'n_genres_checked': len(merged_ge_new),
    }
    verdict['no_evidence_of_frame_confound'] = bool(
        verdict['merge_not_worse'] and verdict['precision_consistent'])

    return {
        'date': '2026-11-11',
        'n_books': len(rows),
        'n_new_batch': len(new_rows),
        'n_old_batch': len(old_rows),
        'batches': batches,
        'per_genre': per_genre,
        'gate_by_batch': gates,
        'verdict': verdict,
        'limitation': ('这三条都是**间接**检验。直接检验（抓同一页的签约书与未签书，'
                       '看同页内标签与指标的关联）是网络操作，2026-11-11 尝试时纵横'
                       '已开始限流（TLS EOF），**尚未完成**。'
                       '另外本次扩样正例扫页 1–2、负例扫页 1–4，页码来源确实不同。'),
        'next_time_rule': '正例与负例必须扫完全相同的 (题材, 页码) 组合。',
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（旧批次 {rep['n_old_batch']} / 新批次 {rep['n_new_batch']}）\n")
    print(f"{'批次':<42}{'n':>5}{'签':>5}{'未':>5}{'emo_d AUC':>12}")
    for k, v in rep['batches'].items():
        a = 'n/a' if v['emo_d_auc'] is None else f"{v['emo_d_auc']:.4f}"
        print(f"{v['batch']:<42}{v['n']:>5}{v['n_signed']:>5}{v['n_unsigned']:>5}{a:>12}")
    print()
    print(f"{'题材':<10}{'旧AUC':>9}{'新AUC':>9}{'合并AUC':>10}")
    for cat, v in rep['per_genre'].items():
        def f(x):
            return 'n/a' if x is None else f'{x:.3f}'
        print(f"{cat:<10}{f(v['auc_old']):>9}{f(v['auc_new']):>9}{f(v['auc_merged']):>10}")
    print()
    print('闸门（按批次）：')
    for k, g in rep['gate_by_batch'].items():
        if not g:
            continue
        p = 'n/a' if g['abnormal_precision'] is None else f"{g['abnormal_precision']:.3f}"
        print(f"  {k:<18} {g['groups']}  异常组精度 {p}")
    print()
    v = rep['verdict']
    print(f"判定：合并后 AUC 普遍不降 = {v['merge_not_worse']}；"
          f"三批精度一致 = {v['precision_consistent']}")
    print(f"**无抽样框混杂的证据：{v['no_evidence_of_frame_confound']}**")
    print()
    print(f"限制：{rep['limitation']}")
    print(f"下次规则：{rep['next_time_rule']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'frame-confound.json'))
    a = ap.parse_args()
    rep = run()
    render(rep)
    if 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
