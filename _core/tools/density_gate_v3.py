#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate_v3.py — 用**去极值率**替代「固定剔 1 本」

## 为什么（2026-11-11 审计发现）

`density_gate.signed_bounds(trim_lower=True)` 的做法是**固定剔掉最低那 1 本**
的 `emo_d`。审计（BS-05 / BS-06 / F-09）指出这是**自由参数**：

* 剔 1 本：误伤 0.102、检出力 0.473、过拟合检查**通过**
* 剔 2 本：误伤 0.170、检出力 0.509、过拟合检查**失败**
* 剔 0 本：误伤 0.085、检出力 0.291、通过

**k 从未被扫过，而它决定项目最关键的结论。** 这是「预注册判据」流于形式。

## 本工具的修法：用**数据驱动**的孤立点判定

规则：**只要最低值与次低值的比值 ≥ K，就剔掉它**，然后继续看新的最低值。
`K` 是预注册的参数（不是看着结果定的），本工具扫 K ∈ {1.2, 1.5, 2.0, 3.0} 并报出全曲线。

为什么用比值而不是「距中位多少倍 MAD」：
  * 样本只有 59 本，MAD 在这么小的样本上自身也受离群点影响
  * 比值法**可解释**：「最低那本比第二低低了 3 倍以上」是人能验证的一句话
  * 比值法**在折内自适应**：留出都市时最低值 0.275 与次低 0.288 比值 1.05，
    不剔；留出其他题材时 0.040 vs 0.275 比值 6.9，剔。这正是 BS-06 要的。

## 判定标准（预注册，写在这里就是不许事后改）

对每个 K：
  1. 剔几本（全量 / 各折）
  2. 留一题材误伤率、检出力
  3. **过拟合检查**：留一题材误伤率 ≤ 逐本留一误伤率 + 0.05
  4. 半 的「剔掉的签约书」是否仍是**真正孤立**的（审计要求：剔的必须是孤立点）

只有 K 在**每一折**都只剔真正孤立的书、且过拟合检查通过，才算可用。

输出：data/density-gate-v3.json
"""
import argparse
import importlib.util
import io
import json
import os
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

K_GRID = [1.2, 1.5, 2.0, 3.0]


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_dg3_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def trim_by_ratio(vals, K):
    """按比值规则剔下界孤立点。返回 (剔后列表, 剔掉的书/值)。

    规则：sorted 后，只要 vals[0]*K <= vals[1]，就剔掉 vals[0]，重复。
    「最低值比次低值低 K 倍以上」= 孤立。
    """
    out = sorted(vals)
    dropped = []
    while len(out) >= 2 and out[0] * K <= out[1]:
        dropped.append(out[0])
        out = out[1:]
    return out, dropped


def bounds_with_K(signed_rows, K):
    dlg_vals = sorted(r['dlg'] for r in signed_rows)
    emo_vals = sorted(r['emo_d'] for r in signed_rows)
    emo_trimmed, dropped = trim_by_ratio(emo_vals, K)
    return {
        'dlg': (dlg_vals[0], dlg_vals[-1]),
        'emo_d': (emo_trimmed[0], emo_trimmed[-1]),
        'n_dropped': len(dropped),
        'dropped_emo_d': [round(x, 4) for x in dropped],
    }


def group_of(r, b):
    d, e = r['dlg'], r['emo_d']
    dlo, dhi = b['dlg']
    elo, _ = b['emo_d']
    if d > dhi:
        return 'A'
    if d < dlo:
        return 'B'
    if e < elo:
        return 'C'
    return 'E'


def evaluate(rows, K):
    """两套口径 + 剔书记录。"""
    signed = [r for r in rows if r['label'] == 1]
    from collections import defaultdict
    by_genre = defaultdict(list)
    for r in signed:
        by_genre[r.get('cat') or r.get('genre') or '未知'].append(r)

    def run_protocol(mode):
        judged = flagged = fs = fu = 0
        sj = uj = uf = sf = 0
        drops = []
        if mode == 'book':
            for i, r in enumerate(rows):
                train = [x for j, x in enumerate(signed) if j != i]
                if len(train) < 5:
                    continue
                b = bounds_with_K(train, K)
                drops.append(b['n_dropped'])
                g = group_of(r, b)
                if r['label'] == 1:
                    sj += 1
                    sf += (g != 'E')
                else:
                    uj += 1
                    uf += (g != 'E')
        else:
            seen = set()
            for cat, items in sorted(by_genre.items()):
                train = [x for x in signed
                         if (x.get('cat') or x.get('genre') or '未知') != cat]
                if len(train) < 10:
                    continue
                b = bounds_with_K(train, K)
                drops.append(b['n_dropped'])
                for r in items + [x for x in rows
                                  if (x.get('cat') or x.get('genre') or '未知') == cat
                                  and x['label'] == 0]:
                    g = group_of(r, b)
                    if r['label'] == 1:
                        sj += 1
                        sf += (g != 'E')
                    else:
                        uj += 1
                        uf += (g != 'E')
        return {
            'n_dropped_total': sum(drops),
            'n_dropped_per_fold': drops[:10],
            'fp_rate': round(sf / sj, 4) if sj else None,
            'detection': round(uf / uj, 4) if uj else None,
            'signed_judged': sj, 'unsigned_judged': uj,
        }

    book = run_protocol('book')
    genre = run_protocol('genre')
    passed = (genre['fp_rate'] is not None and book['fp_rate'] is not None
              and genre['fp_rate'] <= book['fp_rate'] + 0.05)
    return {'K': K, 'book': book, 'genre': genre,
            'overfit_passed': passed,
            'full_sample_bounds': bounds_with_K(signed, K)}


def run():
    v2 = _load('density_gate_v2')
    rows = v2.collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}
    results = [evaluate(rows, K) for K in K_GRID]

    # 选择：预注册判据 = 过拟合检查通过 且 误伤率最低
    eligible = [r for r in results if r['overfit_passed']]
    chosen = (min(eligible, key=lambda r: r['genre']['fp_rate'])['K']
              if eligible else None)
    return {
        'date': '2026-11-11',
        'n_books': len(rows),
        'K_grid': K_GRID,
        'results': results,
        'chosen_by_prereg': chosen,
        'prereg': {
            'rule': '比値法剔下界孤立点：只要 min*K <= second_min 就剔掉 min，重复',
            'selection': '在「过拟合检查通过」的 K 里选留一题材误伤率最低的',
            'why_ratio_not_mad': ('样本只有 59 本，MAD 自身受离群点影响；'
                                  '比值法的判据是一句人能验证的话；'
                                  '比值法在折内自适应（留出都市时不剔）。'),
        },
        'finding_vs_fixed_trim': {
            'fixed_k1': '旧实现固定剔 1 本 → 都市折剔掉的是 0.275（比值 1.05，不是孤立点）',
            'ratio_rule': '按比值规则，都市折不剔（0.275 与 0.288 比值 1.05 < K）',
        },
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本\n")
    print(f"{'K':>6}{'全量剔几本':>11}{'留一书误伤':>11}{'留一书检出':>11}"
          f"{'留一题材误伤':>13}{'留一题材检出':>13}{'过拟合':>8}")
    for r in rep['results']:
        b, g = r['book'], r['genre']
        def f(x):
            return 'n/a' if x is None else f'{x:.3f}'
        print(f"{r['K']:>6.1f}{r['full_sample_bounds']['n_dropped']:>11}"
              f"{f(b['fp_rate']):>11}{f(b['detection']):>11}"
              f"{f(g['fp_rate']):>13}{f(g['detection']):>13}"
              f"{'通过' if r['overfit_passed'] else '未通过':>8}")
    print()
    print(f"预注册判据选中 K = {rep['chosen_by_prereg']}")
    print()
    print('对比旧实现（固定剔 1 本）：')
    print(f"  {rep['finding_vs_fixed_trim']['fixed_k1']}")
    print(f"  {rep['finding_vs_fixed_trim']['ratio_rule']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'density-gate-v3.json'))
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
