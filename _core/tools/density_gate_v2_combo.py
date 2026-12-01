#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate_v2_combo.py — 候选维度**组合**是否比单维度更强

## 为什么要单独做这个（2026-11-11）

`density_gate_v2.py` 的结论：
    emo_d    AUC 0.841   置换 p=0.0005
    emo_c    AUC 0.899   置换 p=0.0005   ← 但与 emo_d 相关 r=0.84
    dlg_len  AUC 0.728   置换 p=0.0040   ← 与 emo_d 相关 r=-0.02（近乎独立）
    turn_len AUC 0.564   置换 p=0.7161   （无信号）

`emo_c` 和 `emo_d` 高度相关，**不能当两份独立证据**；
真正可能带来新信息的是 `dlg_len`——它与 `emo_d` 几乎正交。

**但「各自有信号」不等于「合起来更强」。** 一个弱但独立的维度，
加进强维度里，可能因为权重不当而**拉低**整体判别力。

本脚本用**留一书**的逻辑回归做检验：
每本书的预测都由「没见过这本书」的数据拟合的权重给出。
只有当组合的留一 AUC **显著高于**最佳单维度时，组合才有意义。

输出：data/density-gate-v2-combo.json
"""
import argparse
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
        f'_dgvc_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def logreg(X, y, C=1.0, iters=120, lr=0.6):
    """极简逻辑回归（梯度下降 + L2）。返回权重 w（截断含在 X 里）。"""
    n = len(X)
    p = len(X[0])
    w = [0.0] * p
    for _ in range(iters):
        g = [0.0] * p
        for xi, yi in zip(X, y):
            z = sum(w[k] * xi[k] for k in range(p))
            pr = 1.0 / (1.0 + pow(2.718281828, -max(-30, min(30, z))))
            d = pr - yi
            for k in range(p):
                g[k] += d * xi[k]
        for k in range(p):
            w[k] -= lr * (g[k] / n + (C * w[k]) / n)
    return w


def standardize(X):
    cols = list(zip(*X))
    mu = [st.mean(c) for c in cols]
    sd = [st.pstdev(c) or 1.0 for c in cols]
    return [[(v - mu[k]) / sd[k] for k, v in enumerate(row)] for row in X], mu, sd


def prep(X, mu, sd):
    return [[1.0] + [(row[k] - mu[k]) / sd[k] for k in range(len(mu))]
            for row in X]


def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l == 1]
    neg = [s for s, l in zip(scores, labels) if l == 0]
    if not pos or not neg:
        return None
    c = sum(1.0 if x > y else (0.5 if x == y else 0.0) for x in pos for y in neg)
    return c / (len(pos) * len(neg))


def loo_scores(rows, keys):
    """留一书：每本书的分数都由「没见过它」的权重给出。"""
    X = [[r[k] for k in keys] for r in rows]
    y = [r['label'] for r in rows]
    scores = []
    coefs = []
    for i in range(len(rows)):
        tr = [j for j in range(len(rows)) if j != i]
        Xtr = [X[j] for j in tr]
        ytr = [y[j] for j in tr]
        if len(set(ytr)) < 2:
            scores.append(0.0)
            coefs.append(None)
            continue
        Xs, mu, sd = standardize(Xtr)
        w = logreg(prep(Xs, mu, sd), ytr)
        coefs.append(w)
        xi = prep([X[i]], mu, sd)[0]
        scores.append(sum(w[k] * xi[k] for k in range(len(w))))
    return scores, coefs


def permutation_p(rows, keys, scores_fn, n_perm=None):
    """按书置换标签，看留一 AUC 的差异是否显著。

    **性能**：每次置换都要重训全部书数个模型（留一书），2000 次 ≈ 40 万次拟合。
    实测单次留一 2 秒 → 2000 次 ≈ 70 分钟/组合，太慢。

    n_perm 必须在**调用时**从模块级变量读（不能用默认参数，
    默认参数在函数定义时就绑定了，`--perm` 改不动它——
    这个坑让脚本跑满 2000 次然后被超时杀掉，表现为「静默无输出」）。
    """
    if n_perm is None:
        n_perm = N_PERM
    base = auc(*scores_fn(rows))
    rnd = random.Random(RANDOM_SEED)
    count = 0
    labels = [r['label'] for r in rows]
    for _ in range(n_perm):
        perm_labels = labels[:]
        rnd.shuffle(perm_labels)
        permuted = [dict(r, label=perm_labels[i]) for i, r in enumerate(rows)]
        a = auc(*scores_fn(permuted))
        if a is None:
            continue
        if abs(a - 0.5) >= abs(base - 0.5):
            count += 1
    return base, (count + 1) / (n_perm + 1)


def run():
    v2 = _load('density_gate_v2')
    rows = v2.collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}

    combos = [
        (['emo_d'], '仅 emo_d（现行）'),
        (['emo_c'], '仅 emo_c（长度归一）'),
        (['dlg_len'], '仅 dlg_len（对白段均长）'),
        (['dlg'], '仅 dlg'),
        (['emo_d', 'dlg_len'], 'emo_d + dlg_len'),
        (['emo_c', 'dlg_len'], 'emo_c + dlg_len'),
        (['emo_d', 'dlg'], 'emo_d + dlg'),
        (['emo_d', 'dlg_len', 'dlg'], 'emo_d + dlg_len + dlg'),
    ]
    out = {}
    for keys, label in combos:
        scores, coefs = loo_scores(rows, keys)
        a = auc(scores, [r['label'] for r in rows])
        # 权重符号稳定性：各折系数符号一致的比例（方向不稳 = 噪声）
        sign_stability = {}
        for k in range(len(keys)):
            signs = [1 if c[k + 1] > 0 else -1 for c in coefs if c is not None]
            if signs:
                sign_stability[keys[k]] = round(
                    max(signs.count(1), signs.count(-1)) / len(signs), 4)
        out[label] = {'keys': keys, 'loo_auc': round(a, 4) if a else None,
                       'sign_stability': sign_stability}

    # 置换检验只对最有希望的两个组合做（每个较慢，留一要重训全部书数个模型）
    perm_results = {}
    for keys, label in combos:
        if label not in ('仅 emo_d（现行）', 'emo_d + dlg_len', '仅 dlg_len（对白段均长）'):
            continue
        base, p = permutation_p(
            rows, keys,
            lambda rs: (lambda sc: (sc, [r['label'] for r in rs]))(
                loo_scores(rs, keys)[0]))
        perm_results[label] = {'loo_auc': round(base, 4), 'permutation_p': p}

    best_single = max((v['loo_auc'], k) for k, v in out.items()
                       if k.startswith('仅'))
    best_any = max((v['loo_auc'], k) for k, v in out.items())
    return {
        'date': '2026-11-11',
        'n_books': len(rows),
        'combos': out,
        'permutation': perm_results,
        'best_single': {'label': best_single[1], 'loo_auc': best_single[0]},
        'best_any': {'label': best_any[1], 'loo_auc': best_any[0]},
        'gain_over_best_single': round(best_any[0] - best_single[0], 4),
        'note': ('全部用留一书权重（每本书的分数由没见过它的模型给出）。'
                 '组合要成立必须**显著超过**最佳单维度，'
                 '且各维系数符号在折之间稳定（方向不稳 = 噪声维度）。'),
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（留一书权重）\n")
    print(f"{'组合':<26}{'留一AUC':>9}  系数符号稳定性")
    for label, v in rep['combos'].items():
        stab = ' '.join(f'{k}:{s:.2f}' for k, s in v['sign_stability'].items())
        print(f"{label:<26}{v['loo_auc']:>9.4f}  {stab}")
    print()
    for label, v in rep['permutation'].items():
        print(f"  置换检验 {label:<24} AUC {v['loo_auc']:.4f}  p={v['permutation_p']:.4f}")
    print()
    print(f"最佳单维度：{rep['best_single']['label']}（{rep['best_single']['loo_auc']:.4f}）")
    print(f"最佳组合：  {rep['best_any']['label']}（{rep['best_any']['loo_auc']:.4f}）")
    print(f"组合增益：  {rep['gain_over_best_single']:+.4f}"
          f"{'  → 组合不成立' if rep['gain_over_best_single'] <= 0.005 else '  → 组合有增益'}")


def main():
    global N_PERM
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'density-gate-v2-combo.json'))
    ap.add_argument('--perm', type=int, default=N_PERM,
                    help='置换次数（默认 2000；冒烟测试可用小值，但结果不可作为结论）')
    a = ap.parse_args()
    N_PERM = a.perm
    rep = run()
    render(rep)
    if 'error' not in rep:
        rep['n_perm'] = a.perm
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
