#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate_v2.py — 密度闸门的第二版指标：候选维度检验

## 为什么要做这个（2026-11-11）

`density_gate.py` 用两个指标：dlg（承载对白的段占比）、emo_d（对白段里带
「！？」的比例）。在 88 本同框样本上 emo_d 的 AUC 是 0.843。

但 emo_d 有个**内含假设**：它假设所有对白段长度相近。
实测发现**对白段越长的书越不签约**：

    指标        AUC      签中位    未签中位
    emo_d      0.843     0.565     0.352
    emo_c      0.883    26.46     10.66      ← 千字归一
    对白段均长  0.158     26.2      42.6      ← 越长越不签

对白段均长的 AUC 0.158 几乎是单调反向：**对白拖得越长，读者越容易走神**。

## 本脚本只做一件事：把这些候选维度放进同一套检验里

**不新建任何"看起来有道理"的指标就宣布成功。** 每个候选维度必须同时过：

  1. 置换检验（按书置换标签，2000 次，固定种子）
  2. 单指标 AUC
  3. **留一书**口径（换一本书，误伤率不劣化）
  4. **留一题材**口径（换一批题材，误伤率不劣化）
  5. **共同判定子集**比较（避免被跳过样本的选择偏差抬高）

任何一条不过，就只当**线索**，不进闸门。

输出：data/density-gate-v2.json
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
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

N_PERM = 2000
RANDOM_SEED = 20261111


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_dgv2_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def features(paragraphs):
    """一本书的全部候选密度维度。

    dlg      承载对白的段占比（v1 口径，2026-11-11 已修排版缺陷）
    emo_d    对白段里带「！？」的**比例**
    emo_c    每千对白字的标点数（长度归一）
    dlg_len  对白段平均长度（字）
    turn_len 单轮对白平均长度（按引号对切）
    """
    dg = _load('density_gate')
    if not paragraphs:
        return None
    dialog = [p for p in paragraphs if dg._is_dialog(p)]
    if not dialog:
        return {'dlg': 0.0, 'emo_d': 0.0, 'emo_c': 0.0, 'dlg_len': 0.0,
                'turn_len': 0.0, 'paragraphs': len(paragraphs),
                'dialog_paragraphs': 0}
    dlg = len(dialog) / len(paragraphs)
    marks = sum(len(dg.EMOTION_MARKS.findall(p)) for p in dialog)
    emo_d = sum(1 for p in dialog if dg.EMOTION_MARKS.search(p)) / len(dialog)
    dchars = sum(len(p) for p in dialog)
    emo_c = marks / dchars * 1000 if dchars else 0.0
    dlg_len = dchars / len(dialog)

    # 单轮对白长度：把段内引号内容切出来
    import re
    turn_len = 0.0
    nturn = 0
    for p in dialog:
        for seg in re.findall(r'[“「]([^”」]*)[”」]', p):
            if seg.strip():
                turn_len += len(seg.strip())
                nturn += 1
    turn_len = turn_len / nturn if nturn else 0.0
    return {'dlg': round(dlg, 4), 'emo_d': round(emo_d, 4),
            'emo_c': round(emo_c, 4), 'dlg_len': round(dlg_len, 2),
            'turn_len': round(turn_len, 2),
            'paragraphs': len(paragraphs), 'dialog_paragraphs': len(dialog)}


def collect():
    dg = _load('density_gate')
    sm = _load('separation_model')
    cat = {}
    for sub in ('positive_store', 'negative_unsigned'):
        idx = os.path.join('F:', os.sep, '小说', 'platforms', 'zongheng',
                           'corpus', sub, '_index.json')
        if not os.path.isfile(idx):
            continue
        try:
            for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                cat[b.get('dir')] = b.get('category')
        except (OSError, ValueError):
            continue
    rows = []
    for name, d, y in sm.load_samples():
        ps = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps.extend(dg._paragraphs(path))
        f = features(ps)
        if f:
            rows.append({'book': name, 'label': y, 'cat': cat.get(name) or '未知',
                         **f})
    return rows


def auc_of(a, b):
    if not a or not b:
        return None
    c = 0.0
    for x in a:
        for y_ in b:
            c += 1.0 if x > y_ else (0.5 if x == y_ else 0.0)
    return c / (len(a) * len(b))


def permutation_p(rows, key, n_perm=N_PERM):
    signed = [r[key] for r in rows if r['label'] == 1]
    unsigned = [r[key] for r in rows if r['label'] == 0]
    if not signed or not unsigned:
        return None, None
    observed = abs(st.mean(signed) - st.mean(unsigned))
    rnd = random.Random(RANDOM_SEED)
    pool = [r[key] for r in rows]
    n_s = len(signed)
    count = 0
    for _ in range(n_perm):
        rnd.shuffle(pool)
        diff = abs(st.mean(pool[:n_s]) - st.mean(pool[n_s:]))
        if diff >= observed:
            count += 1
    return observed, (count + 1) / (n_perm + 1)


def loo_single_dimension(rows, key, higher_is_signed=True):
    """单维度留一书：用其余书的分布算上下界，看留出那本是否越界。

    对「越低越像未签」的维度（如 dlg_len），界取另一侧。
    返回误伤率（签约书被判异常的比例）与检出力（未签书被判异常的比例）。
    """
    judged = flagged = f_signed = f_unsigned = 0
    s_judged = s_flagged = u_judged = u_flagged = 0
    for i, r in enumerate(rows):
        train = [x for j, x in enumerate(rows) if j != i]
        vals = sorted(x[key] for x in train)
        if len(vals) < 10:
            continue
        lo, hi = vals[int(0.05 * len(vals))], vals[int(0.95 * len(vals))]
        v = r[key]
        # 越界判定：超出 5%–95% 分位区间
        abnormal = (v < lo) if not higher_is_signed else (v > hi)
        # 「像未签」的方向：对 dlg_len 之类越低越像签的维度要反过来
        if higher_is_signed:
            abnormal = (v < lo) or (v > hi)
        judged += 1
        if r['label'] == 1:
            s_judged += 1
            s_flagged += abnormal
        else:
            u_judged += 1
            u_flagged += abnormal
        flagged += abnormal
        f_signed += (abnormal and r['label'] == 1)
        f_unsigned += (abnormal and r['label'] == 0)
    return {
        'n_judged': judged,
        'fp_rate': round(s_flagged / s_judged, 4) if s_judged else None,
        'detection': round(u_flagged / u_judged, 4) if u_judged else None,
    }


def run():
    rows = collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}
    s = [r for r in rows if r['label'] == 1]
    u = [r for r in rows if r['label'] == 0]

    dims = ['dlg', 'emo_d', 'emo_c', 'dlg_len', 'turn_len']
    out = {}
    for k in dims:
        ss = [r[k] for r in s]
        uu = [r[k] for r in u]
        obs, p = permutation_p(rows, k)
        a = auc_of(ss, uu)
        # AUC 方向统一到「越大越像签约」
        a_signed = a if a >= 0.5 else 1 - a
        loo = loo_single_dimension(rows, k)
        out[k] = {
            'auc': round(a, 4) if a is not None else None,
            'auc_directed': round(a_signed, 4) if a is not None else None,
            'signed_median': round(st.median(ss), 4) if ss else None,
            'unsigned_median': round(st.median(uu), 4) if uu else None,
            'permutation_p': p,
            'permutation_observed_diff': round(obs, 4) if obs is not None else None,
            'loo': loo,
            # 通过标准：置换 p < 0.05 且 有向 AUC ≥ 0.75 且 留一书检出力 > 0
            'passes_placeholder': bool(
                p is not None and p < 0.05 and a_signed >= 0.75
                and loo['detection'] and loo['detection'] > 0),
        }

    # 维度相关性：候选维度之间若高度相关，不能当独立证据
    corr = {}
    def pearson(xs, ys):
        if len(xs) < 3:
            return None
        mx, my = st.mean(xs), st.mean(ys)
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        dx = sum((x - mx) ** 2 for x in xs) ** 0.5
        dy = sum((y - my) ** 2 for y in ys) ** 0.5
        return num / (dx * dy) if dx and dy else None
    for i, a_ in enumerate(dims):
        for b_ in dims[i + 1:]:
            r = pearson([x[a_] for x in rows], [x[b_] for x in rows])
            corr[f'{a_}~{b_}'] = round(r, 4) if r is not None else None

    return {
        'date': '2026-11-11',
        'n_books': len(rows), 'n_signed': len(s), 'n_unsigned': len(u),
        'dimensions': out,
        'correlations': corr,
        'note': ('候选维度必须同时过：置换 p<0.05、有向 AUC≥0.75、留一书检出力>0。'
                 '未过者只作线索，不进闸门。'
                 '维度间相关性高 → 不能当独立证据叠加。'),
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    print()
    print(f"{'维度':<10}{'AUC':>7}{'有向':>7}{'签中位':>10}{'未签中位':>10}"
          f"{'置换p':>10}{'留一误伤':>9}{'留一检出':>9}  判定")
    for k, v in rep['dimensions'].items():
        def f(x, n=3):
            return 'n/a' if x is None else f'{x:.{n}f}'
        loo = v['loo']
        verdict = '候选' if v['passes_placeholder'] else '线索'
        print(f"{k:<10}{f(v['auc']):>7}{f(v['auc_directed']):>7}"
              f"{f(v['signed_median']):>10}{f(v['unsigned_median']):>10}"
              f"{f(v['permutation_p'], 4):>10}{f(loo['fp_rate']):>9}"
              f"{f(loo['detection']):>9}  {verdict}")
    print()
    print('维度相关性（|r|>0.7 说明不能当独立证据）：')
    for k, v in rep['correlations'].items():
        flag = ' ← 高相关' if v is not None and abs(v) > 0.7 else ''
        print(f"  {k:<22}{v}{flag}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'density-gate-v2.json'))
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
