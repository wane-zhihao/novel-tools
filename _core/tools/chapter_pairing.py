#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chapter_pairing.py — 章级标记到底有没有独立证据（配对验证）

## 为什么必须做这个（2026-11-11 验证 SEM-13）

`GOAL-novel-tools.md` 的 G3 原先写「每条判断有配对证据」。
但**章级「异常章」标记从来没做过配对验证**——它们是把书级区间逐章套用，
没有独立的章级校准。工具却把它们当「可定位到具体章」的证据输出
（《顶职》8 章）。

## 本工具问三个问题，每个都能证伪

### 问题 1：章级标记数是不是**书级 emo_d 的单调函数**？

如果是，那么「这一章被标了」不携带书级判定之外的**任何**信息——
它只是把「这本书 emo_d 低」换了个说法写 8 遍。

检验：算每本书的 `frac_below`（低于下界的章占比）、与书级 emo_d 的秩相关。
若 |r| > 0.95，说明它几乎完全由书级值决定。

### 问题 2：章级标记数有独立的判别力吗？

AUC(frac_below, signed vs unsigned)，并与 AUC(书级 emo_d) 对比。
**并在书级 emo_d 的分层内比较**——这是控制书级值后的净效应。

### 问题 3：章间 emo_d 的**离散度**有独立判别力吗？

如果「章级」真有独立信息，它应该体现在**一致性**上：
有的书每章都差不多，有的书忽高忽低。
算 `emo_d_sd`（章间标准差），做同样的分层检验。

## 判定

只有当问题 2 或问题 3 给出「控制书级值后仍显著」，
章级标记才有资格叫「证据」；否则它只能叫**定位线索**，
必须在工具输出里标明。

输出：data/chapter-pairing.json
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import random
import statistics as st
import sys

try:
    '·—≥≤→←⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

N_PERM = 5000
SEED = 20261111


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_cp_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def collect():
    """每本书：书级密度 + 章级序列。"""
    dg = _load('density_gate')
    sm = _load('separation_model')
    rows = []
    for name, d, y in sm.load_samples():
        chs = []
        allp = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps = dg._paragraphs(path)
            allp.extend(ps)
            den = dg.density(ps)
            if den:
                chs.append(den)
        if len(chs) < 2:
            continue
        book = dg.density(allp)
        if not book:
            continue
        rows.append({
            'book': name, 'label': y,
            'dlg': book['dlg'], 'emo_d': book['emo_d'],
            'chapter_emo_d': [c['emo_d'] for c in chs],
            'chapter_dlg': [c['dlg'] for c in chs],
            'n_chapters': len(chs),
        })
    return rows


def auc(a, b):
    if not a or not b:
        return None
    c = sum(1.0 if x > y else (0.5 if x == y else 0.0) for x in a for y in b)
    return c / (len(a) * len(b))


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for pos, i in enumerate(order):
            r[i] = pos
        return r
    rx, ry = rank(xs), rank(ys)
    n = len(rx)
    mx, my = st.mean(rx), st.mean(ry)
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    dx = sum((rx[i] - mx) ** 2 for i in range(n)) ** 0.5
    dy = sum((ry[i] - my) ** 2 for i in range(n)) ** 0.5
    return num / (dx * dy) if dx and dy else None


def stratified_auc(rows, key, strata_key, n_bins=3):
    """在 `strata_key` 的分层内部算 `key` 的 AUC，再按样本量加权平均。

    这是「控制书级值之后，章级统计还有没有净判别力」的检验。
    """
    vals = sorted(r[strata_key] for r in rows)
    if not vals:
        return None, []
    cuts = [vals[int(len(vals) * k / n_bins)] for k in range(1, n_bins)]
    bins = [[] for _ in range(n_bins)]
    for r in rows:
        b = sum(1 for c in cuts if r[strata_key] >= c)
        bins[min(b, n_bins - 1)].append(r)
    tot_w = 0.0
    acc = 0.0
    detail = []
    for i, b in enumerate(bins):
        s = [r[key] for r in b if r['label'] == 1]
        u = [r[key] for r in b if r['label'] == 0]
        a = auc(s, u)
        detail.append({'bin': i, 'n_signed': len(s), 'n_unsigned': len(u),
                       'auc': round(a, 4) if a is not None else None})
        if a is None:
            continue
        w = len(s) * len(u)
        acc += a * w
        tot_w += w
    return (acc / tot_w if tot_w else None), detail


def perm_stratified(rows, key, strata_key, obs, n=N_PERM, bins=3):
    """分层 AUC 的置换检验（在层内打乱标签）。"""
    rnd = random.Random(SEED)
    vals = sorted(r[strata_key] for r in rows)
    cuts = [vals[int(len(vals) * k / bins)] for k in range(1, bins)]
    groups = [[] for _ in range(bins)]
    for r in rows:
        b = sum(1 for c in cuts if r[strata_key] >= c)
        groups[min(b, bins - 1)].append(r)
    count = 0
    for _ in range(n):
        acc = 0.0
        w_tot = 0.0
        for g in groups:
            labels = [r['label'] for r in g]
            rnd.shuffle(labels)
            s = [r[key] for r, l in zip(g, labels) if l == 1]
            u = [r[key] for r, l in zip(g, labels) if l == 0]
            a = auc(s, u)
            if a is None:
                continue
            w = len(s) * len(u)
            acc += a * w
            w_tot += w
        if w_tot and abs(acc / w_tot - 0.5) >= abs(obs - 0.5):
            count += 1
    return (count + 1) / (n + 1)


def run():
    rows = collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}
    dg = _load('density_gate')
    bounds = dg.signed_bounds()
    if not bounds:
        return {'error': '校准集不可用'}
    elo = bounds['emo_d'][0]

    for r in rows:
        ce = r['chapter_emo_d']
        r['frac_below'] = sum(1 for x in ce if x < elo) / len(ce)
        r['emo_d_sd'] = st.pstdev(ce) if len(ce) > 1 else 0.0
        r['emo_d_range'] = max(ce) - min(ce)

    # 问题 1：章级标记数是不是书级 emo_d 的单调函数
    rho = spearman([r['emo_d'] for r in rows], [r['frac_below'] for r in rows])

    # 问题 2：章级标记数的判别力（原始 + 控制书级后）
    s_fb = [r['frac_below'] for r in rows if r['label'] == 1]
    u_fb = [r['frac_below'] for r in rows if r['label'] == 0]
    auc_fb = auc(s_fb, u_fb)
    strat_fb, detail_fb = stratified_auc(rows, 'frac_below', 'emo_d')
    p_strat_fb = (perm_stratified(rows, 'frac_below', 'emo_d', strat_fb)
                  if strat_fb is not None else None)

    # 问题 3：章间离散度（控制书级 emo_d 后）
    s_sd = [r['emo_d_sd'] for r in rows if r['label'] == 1]
    u_sd = [r['emo_d_sd'] for r in rows if r['label'] == 0]
    auc_sd = auc(s_sd, u_sd)
    strat_sd, detail_sd = stratified_auc(rows, 'emo_d_sd', 'emo_d')
    p_strat_sd = (perm_stratified(rows, 'emo_d_sd', 'emo_d', strat_sd)
                  if strat_sd is not None else None)

    # 书级 emo_d 自己的 AUC（基准）
    s_b = [r['emo_d'] for r in rows if r['label'] == 1]
    u_b = [r['emo_d'] for r in rows if r['label'] == 0]
    auc_book = auc(s_b, u_b)

    # 判定
    def verdict(strat, p):
        if strat is None or p is None:
            return 'NO_DATA'
        if abs(strat - 0.5) < 0.05 or p > 0.05:
            return 'NO_INDEPENDENT_SIGNAL'
        return 'HAS_INDEPENDENT_SIGNAL'

    v_fb = verdict(strat_fb, p_strat_fb)
    v_sd = verdict(strat_sd, p_strat_sd)

    return {
        'date': '2026-11-11',
        'n_books': len(rows),
        'n_signed': sum(1 for r in rows if r['label'] == 1),
        'n_unsigned': sum(1 for r in rows if r['label'] == 0),
        'chapter_emo_d_lower_bound': round(elo, 4),
        'q1_monotone': {
            'spearman_book_emo_d_vs_frac_below': round(rho, 4) if rho else None,
            'interpretation': ('|r| > 0.95 → 章级标记数几乎完全由书级 emo_d 决定，'
                               '不携带额外信息。'),
            'is_monotone': bool(rho is not None and abs(rho) > 0.95),
        },
        'q2_frac_below': {
            'auc_raw': round(auc_fb, 4) if auc_fb else None,
            'auc_stratified_by_book_emo_d': round(strat_fb, 4) if strat_fb else None,
            'perm_p_stratified': p_strat_fb,
            'per_stratum': detail_fb,
            'verdict': v_fb,
        },
        'q3_chapter_dispersion': {
            'auc_raw': round(auc_sd, 4) if auc_sd else None,
            'auc_stratified_by_book_emo_d': round(strat_sd, 4) if strat_sd else None,
            'perm_p_stratified': p_strat_sd,
            'per_stratum': detail_sd,
            'verdict': v_sd,
        },
        'baseline_book_emo_d_auc': round(auc_book, 4) if auc_book else None,
        'conclusion': {
            'chapter_flags_have_independent_evidence': (v_fb == 'HAS_INDEPENDENT_SIGNAL'),
            'chapter_dispersion_has_independent_evidence': (v_sd == 'HAS_INDEPENDENT_SIGNAL'),
            'note': ('章级标记只有在「控制书级值后仍显著」时才算证据；'
                     '否则必须在工具输出里标为定位线索。'
                     '分层 = 按书级 emo_d 分 3 层，层内算 AUC，按样本量加权。'),
        },
        'n_perm': N_PERM,
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    print(f"章级下界（= 书级 emo_d 下界）：{rep['chapter_emo_d_lower_bound']}\n")
    q1 = rep['q1_monotone']
    print('问题 1：章级标记数是不是书级 emo_d 的单调函数？')
    print(f"  Spearman ρ(书级 emo_d, 低于下界的章占比) = "
          f"{q1['spearman_book_emo_d_vs_frac_below']}")
    print(f"  → {'**是**，章级标记不携带额外信息' if q1['is_monotone'] else '否'}\n")
    for key, title in (('q2_frac_below', '问题 2：章级标记数的判别力'),
                       ('q3_chapter_dispersion', '问题 3：章间 emo_d 离散度的判别力')):
        q = rep[key]
        print(title)
        print(f"  原始 AUC            {q['auc_raw']}")
        print(f"  控制书级 emo_d 后   {q['auc_stratified_by_book_emo_d']}"
              f"  置换 p = {q['perm_p_stratified']}")
        for s in q['per_stratum']:
            print(f"    层{s['bin']}: 签{s['n_signed']:<3} 未{s['n_unsigned']:<3} "
                  f"AUC {s['auc']}")
        print(f"  判定：**{q['verdict']}**\n")
    print(f"基准（书级 emo_d 自身 AUC）：{rep['baseline_book_emo_d_auc']}\n")
    c = rep['conclusion']
    print(f"章级标记有独立证据：{c['chapter_flags_have_independent_evidence']}")
    print(f"章级离散度有独立证据：{c['chapter_dispersion_has_independent_evidence']}")
    print(f"  {c['note']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'chapter-pairing.json'))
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
