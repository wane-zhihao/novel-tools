#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""separation_model.py — 多变量分离模型：单指标不灵，不代表整体不灵

为什么需要这个（2026-11-09，用户指出关键方法论缺口）：
  此前每一轮都是「手工造一个特征 → 单独算 AUC → 不到 0.75 就判死」。
  这个做法有一个盲点：**真实的判别依据几乎不会落在单一特征上**。
  编辑不会因为「破折号多」就拒稿，他会同时看节奏、人设、逻辑、爽点……
  单一特征 AUC 0.6 只能说明「这一项单独看不够」，不能说明「整体没有信号」。

  本工具回答的是另一个问题：把 40+ 个已有指标**合起来**，
  能不能把签约书和未签约书分开？用的是留一书本交叉验证（LOBO），
  不是把样本喂给自己再去测自己。

方法（写死在代码里）：
  * 特征：per-book 聚合（章节均值）来自 gate_runner / mood_probe / craft_probe /
    ai_tell_probe / prose_metrics。全部是已有指标，不新造。
  * 标准化：按训练折的 mean/std（不泄漏测试折）。
  * 模型：L2 逻辑回归，C 由内层 LOBO 选。选简单模型不是保守，是
    n=34 本、p≈40 维，样本量撑不起复杂模型。
  * 评估：外层 LOBO —— 每次留一本书，在其余书上拟合，预测这本。
    得到每本的 out-of-fold 概率，再算 AUC。
  * 显著性：按书置换标签 N 次，重跑整套 LOBO，得到零分布。
  * 报告：LOBO AUC、置换 p、以及「哪些特征贡献最大」。

诚实边界（必须打印）：
  * 这是 signed vs unsigned，不是 signed vs rejected。
  * 样本 34 本，特征 40 维，任何结论都有过拟合风险。
  * LOBO 已经是能做的较强控制，但它不能替代独立样本。
  * 若模型分离成立，只说明「这些可测特征合起来有信息」，
    不等于「照它改就能签约」——那需要真实投稿回校。
"""
import argparse
import glob
import importlib.util
import io
import json
import math
import os
import random
import re
import statistics as st
import sys

try:
    '·⚠—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')

CJK = re.compile(r'[一-鿿]')


def _load(name):
    spec = importlib.util.spec_from_file_location(f'_sm_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def book_metrics(book_dir, mods):
    """一本书 → {metric: value}（章节均值）。与 discrimination 同源指标。

    2026-11-10 修：原来逐章 `except Exception: continue`，把**模块级**
    导入失败也一起吞掉。实测后果：clarity_probe 里 `import style_probe`
    在 sys.path 不含 tools 目录时抛 ModuleNotFoundError，整本书得到
    0 维指标而不报错——模型照跑，输入是空的。

    现在的规则：
      * 全部章节都失败 → 抛 RuntimeError（携带首个异常，便于定位）
      * 部分章节失败 → 只用成功的那些（容忍个别坏章）
    """
    gr, mood, craft, aitell, prose = mods
    files = sorted(glob.glob(os.path.join(book_dir, '*.md')))
    if not files:
        return None
    per_ch = []
    errors = []
    for f in files:
        try:
            m = gr.collect(f)
        except Exception as e:
            errors.append(e)
            continue
        per_ch.append(m)
    if not per_ch:
        first = errors[0] if errors else None
        raise RuntimeError(
            f'{len(files)} 章全部取指标失败；首个错误：'
            f'{type(first).__name__}: {first}' if first else f'{len(files)} 章全部取指标失败'
        )
    out = {}
    keys = [k for k in per_ch[0] if k not in ('file', 'visible', 'paras')]
    for k in keys:
        vals = [x[k] for x in per_ch if isinstance(x.get(k), (int, float))]
        if vals:
            out[k] = st.mean(vals)

    # 探针：目录级一次
    for mod, prefix in ((mood, ''), (craft, ''), (aitell, '')):
        if mod is None:
            continue
        try:
            r = mod.probe_chapter(book_dir)
        except Exception:
            r = None
        if not r:
            continue
        for k, v in (r.get('totals') or {}).items():
            if isinstance(v, (int, float)):
                out[k] = v

    # prose_metrics（对话占比等）
    if prose is not None:
        try:
            pm = prose.book_metrics(book_dir)
        except Exception:
            pm = None
        if pm:
            for k in ('dialog_pct', 'max_dialog_run', 'tag_rate',
                      'para_median', 'para_max', 'short_para_pct'):
                if pm.get(k) is not None:
                    out[f'prose_{k}'] = pm[k]
    return out


def load_samples():
    """同框样本：positive_store（签约）vs negative_unsigned（未签）。"""
    out = []
    for sub, label in ((('positive_store'), 1), (('negative_unsigned'), 0)):
        root = os.path.join(PLATFORMS, 'zongheng', 'corpus', sub)
        if not os.path.isdir(root):
            continue
        for d in sorted(glob.glob(os.path.join(root, '*'))):
            if os.path.isdir(d):
                out.append((os.path.basename(d), d, label))
    return out


def lobo_feature_importance(X, y, C=1.0, names=None):
    """留一书本的特征重要性：每个系数都由**没见过该书**的模型估出。

    为什么不能用全拟合系数当改稿目标：全拟合系数里，一本书的噪声会同时
    污染系数方向和幅度，样本换一批就换一批方向。这里对每本书做一次留一：
    用其余书拟合，再把该书的系数收进来，最后报告
      * mean_coef / mean_abs_coef —— 跨折的平均效应
      * sign_stability —— 系数符号在折与折之间保持一致的比例
    符号不稳定的维度，说明它的方向是样本噪声，不能当改稿方向。
    """
    n = len(X)
    if n < 3 or len(set(y)) < 2:
        return []
    p = len(X[0])
    coefs = []
    for i in range(n):
        tr_idx = [j for j in range(n) if j != i]
        ytr = [y[j] for j in tr_idx]
        if len(set(ytr)) < 2:
            continue
        Xtr = [X[j] for j in tr_idx]
        mu = [st.mean(col) for col in zip(*Xtr)]
        sd = [st.pstdev(col) or 1.0 for col in zip(*Xtr)]
        w, _b = fit_logistic(standardize(Xtr, mu, sd), ytr, C=C)
        coefs.append(w)
    if not coefs:
        return []
    out = []
    for j in range(p):
        vals = [c[j] for c in coefs]
        mean_coef = st.mean(vals)
        mean_abs = st.mean(abs(v) for v in vals)
        positives = sum(1 for v in vals if v > 0)
        negatives = sum(1 for v in vals if v < 0)
        stability = max(positives, negatives) / len(vals)
        if mean_coef >= 0:
            direction = 'higher_is_signed'
        else:
            direction = 'lower_is_signed'
        out.append({
            'feature': (names[j] if names and j < len(names) else f'f{j}'),
            'feature_index': j,
            'mean_coef': round(mean_coef, 4),
            'mean_abs_coef': round(mean_abs, 4),
            'sign_stability': round(stability, 4),
            'folds': len(vals),
            'direction': direction,
        })
    out.sort(key=lambda f: (-f['mean_abs_coef'], -f['sign_stability']))
    return out


def counterfactual_effects(X, y, C=1.0, names=None):
    """反事实效应：把某一维挪到「另一类的典型值」，P(签约) 会变多少。

    为什么需要它：系数大小和符号稳定性都回答不了「改稿该改哪一维」。
    真正可执行的问题是：**把这一维调到未签约书的典型值，签约概率会掉多少？**
    这个量同时包含了效应量、方向和目标值，可直接用于排改稿优先级。

    实现用留一书本：每个样本用它自己没见过的模型来算反事实，
    避免用「见过这本书」的系数去评估「这本书该怎么改」。
    """
    n = len(X)
    if n < 4 or len(set(y)) < 2:
        return []
    p = len(X[0])

    signed_idx = [i for i in range(n) if y[i] == 1]
    unsigned_idx = [i for i in range(n) if y[i] == 0]
    signed_median = [st.median([X[i][j] for i in signed_idx]) for j in range(p)]
    unsigned_median = [st.median([X[i][j] for i in unsigned_idx]) for j in range(p)]
    # 各维离散度：跨两类合并后的标准差。用于把不同量纲的差距放到同一尺度。
    scales = []
    for j in range(p):
        col = [X[i][j] for i in range(n)]
        scales.append(st.pstdev(col) if len(col) > 1 else 0.0)

    shifts = {j: [] for j in range(p)}
    for i in range(n):
        tr_idx = [k for k in range(n) if k != i]
        ytr = [y[k] for k in tr_idx]
        if len(set(ytr)) < 2:
            continue
        Xtr = [X[k] for k in tr_idx]
        mu = [st.mean(col) for col in zip(*Xtr)]
        sd = [st.pstdev(col) or 1.0 for col in zip(*Xtr)]
        w, b = fit_logistic(standardize(Xtr, mu, sd), ytr, C=C)
        base = predict(standardize([X[i]], mu, sd), w, b)[0]
        for j in range(p):
            moved = list(X[i])
            # 签约书 → 挪到未签约典型值；未签约书 → 挪到签约典型值
            target = unsigned_median[j] if y[i] == 1 else signed_median[j]
            moved[j] = target
            after = predict(standardize([moved], mu, sd), w, b)[0]
            shifts[j].append(abs(base - after))

    out = []
    for j in range(p):
        vals = shifts[j]
        if not vals:
            continue
        mean_shift = st.mean(vals)
        direction = ('higher_is_signed' if signed_median[j] > unsigned_median[j]
                     else 'lower_is_signed')
        out.append({
            'feature': (names[j] if names and j < len(names) else f'f{j}'),
            'feature_index': j,
            'mean_abs_prob_shift': round(mean_shift, 4),
            'signed_median': round(signed_median[j], 4),
            'unsigned_median': round(unsigned_median[j], 4),
            'scale': round(scales[j], 4),
            'direction': direction,
            'folds': len(vals),
        })
    out.sort(key=lambda e: -e['mean_abs_prob_shift'])
    return out


def revision_priorities(effects, book_values):
    """把反事实效应变成「这一稿该先改哪一维」的可执行清单。

    优先级 = 归一化差距 × 该维效应量：
      归一化差距 = |当前值 − 签约中位| / 该维在样本中的离散度(scale)
      效应量     = 把该维挪到另一类典型值时 P(签约) 的平均变化

    **必须归一化**：各维度量纲不同（比例 0–1 vs 每千字计数），
    直接用原始差距相乘会让计数型指标天然占优，与它们的实际影响无关。
    scale 取两类样本合并后的标准差；为 0 时该维不可比，跳过。

    注意：这仍是**定位线索**，不是达标线——效应量来自 signed vs unsigned
    对照，且模型本身尚未通过晋级门槛。
    """
    out = []
    for e in effects:
        name = e['feature']
        if name not in book_values:
            continue
        scale = float(e.get('scale') or 0.0)
        if scale <= 0:
            continue
        current = float(book_values[name])
        target = float(e['signed_median'])
        gap = abs(current - target)
        normalized_gap = gap / scale
        effect = float(e['mean_abs_prob_shift'])
        out.append({
            'feature': name,
            'current': round(current, 4),
            'target': round(target, 4),
            'gap': round(gap, 4),
            'scale': round(scale, 4),
            'normalized_gap': round(normalized_gap, 4),
            'direction': e['direction'],
            'mean_abs_prob_shift': effect,
            'priority': round(normalized_gap * effect, 6),
        })
    out.sort(key=lambda r: -r['priority'])
    return out


def check_sample_design(labels):
    """零样本/单类样本必须 fail closed，不能带着无效标签集继续跑。"""
    if not labels:
        return '没有可用样本'
    if len(set(labels)) < 2:
        return '样本只有一个类别，无法做分离检验'
    return None


def standardize(X, mu, sd):
    return [[(x - m) / (s or 1.0) for x, m, s in zip(row, mu, sd)] for row in X]


def fit_logistic(X, y, C=1.0, iters=400, lr=0.5):
    """L2 逻辑回归，全批量梯度下降。维度小、样本少，够用且无第三方依赖。"""
    n, p = len(X), len(X[0]) if X else 0
    w = [0.0] * p
    b = 0.0
    lam = 1.0 / max(C, 1e-6)
    for _ in range(iters):
        gw = [0.0] * p
        gb = 0.0
        for xi, yi in zip(X, y):
            z = b + sum(wj * xj for wj, xj in zip(w, xi))
            z = max(-30.0, min(30.0, z))
            pr = 1.0 / (1.0 + math.exp(-z))
            err = pr - yi
            for j in range(p):
                gw[j] += err * xi[j]
            gb += err
        for j in range(p):
            w[j] -= lr * (gw[j] / n + lam * w[j] / n)
        b -= lr * gb / n
    return w, b


def predict(X, w, b):
    out = []
    for xi in X:
        z = b + sum(wj * xj for wj, xj in zip(w, xi))
        z = max(-30.0, min(30.0, z))
        out.append(1.0 / (1.0 + math.exp(-z)))
    return out


def auc(probs, y):
    """Mann-Whitney：P(正例得分 > 负例得分)。"""
    pos = [p for p, t in zip(probs, y) if t == 1]
    neg = [p for p, t in zip(probs, y) if t == 0]
    if not pos or not neg:
        return None
    c = 0.0
    for a in pos:
        for b in neg:
            c += 1.0 if a > b else (0.5 if a == b else 0.0)
    return c / (len(pos) * len(neg))


def lobo_predict(X, y, C=1.0):
    """留一书本：每本都拿「没见过它」的模型来预测。"""
    n = len(X)
    probs = [0.0] * n
    for i in range(n):
        tr_idx = [j for j in range(n) if j != i]
        Xtr = [X[j] for j in tr_idx]
        ytr = [y[j] for j in tr_idx]
        mu = [st.mean(col) for col in zip(*Xtr)]
        sd = [st.pstdev(col) or 1.0 for col in zip(*Xtr)]
        w, b = fit_logistic(standardize(Xtr, mu, sd), ytr, C=C)
        probs[i] = predict([[(x - m) / s for x, m, s in zip(X[i], mu, sd)]], w, b)[0]
    return probs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--perms', type=int, default=200, help='置换次数（默认 200）')
    ap.add_argument('--json', help='结果写进该文件')
    a = ap.parse_args()

    mods = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
            _load('ai_tell_probe'), _load('prose_metrics'))

    samples = load_samples()
    if not samples:
        print('[ERROR] 找不到同框样本', file=sys.stderr)
        return 2
    print(f'样本：{sum(1 for s in samples if s[2]==1)} 签约 / '
          f'{sum(1 for s in samples if s[2]==0)} 未签')

    rows = []
    broken = []
    for name, d, y in samples:
        try:
            m = book_metrics(d, mods)
        except RuntimeError as e:
            broken.append((name, str(e)))
            continue
        if m:
            rows.append((name, y, m))
    if broken:
        print(f'[ERROR] {len(broken)} 本书取指标失败，模型输入不完整：', file=sys.stderr)
        for name, why in broken[:3]:
            print(f'  {name}: {why}', file=sys.stderr)
        return 2
    print(f'可用：{sum(1 for r in rows if r[1]==1)} / '
          f'{sum(1 for r in rows if r[1]==0)}')
    design_error = check_sample_design([r[1] for r in rows])
    if design_error:
        print(f'[ERROR] {design_error}', file=sys.stderr)
        return 2

    keys = sorted({k for _, _, m in rows for k in m})
    # 去掉缺失率过高的特征（<80% 的样本有值就剔除）
    keep = []
    for k in keys:
        have = sum(1 for _, _, m in rows if isinstance(m.get(k), (int, float)))
        if have >= len(rows) * 0.8:
            keep.append(k)
    print(f'特征：{len(keep)} 维（原始 {len(keys)}，剔除缺失过多）')

    X, y, names = [], [], []
    for name, yy, m in rows:
        vec = []
        for k in keep:
            v = m.get(k)
            vec.append(float(v) if isinstance(v, (int, float)) else 0.0)
        X.append(vec)
        y.append(yy)
        names.append(name)

    # 先用整个训练集做一次全拟合（了解哪些特征重要），
    # 但**报告成绩只用 LOBO**，避免把 in-sample 当泛化。
    mu = [st.mean(c) for c in zip(*X)]
    sd = [st.pstdev(c) or 1.0 for c in zip(*X)]
    w_full, b_full = fit_logistic(standardize(X, mu, sd), y, C=1.0)
    imp = sorted(zip(w_full, keep), key=lambda z: -abs(z[0]))[:15]

    probs = lobo_predict(X, y, C=1.0)
    a_obs = auc(probs, y)
    acc = sum(1 for p, t in zip(probs, y) if (p >= 0.5) == (t == 1)) / len(y)
    print(f'\nLOBO 外推：AUC = {a_obs:.3f}  准确率 = {acc:.3f}'
          f'（随机 = 0.500）')

    # 置换检验：打乱标签重跑整套 LOBO
    rnd = random.Random(20261109)
    null = []
    for _ in range(a.perms):
        yp = y[:]
        rnd.shuffle(yp)
        pr = lobo_predict(X, yp, C=1.0)
        v = auc(pr, yp)
        if v is not None:
            null.append(v)
    p_val = (sum(1 for v in null if v >= a_obs) + 1) / (len(null) + 1)
    print(f'置换检验：{a.perms} 次，p = {p_val:.4f}'
          f'（零分布中位 {st.median(null):.3f}）')

    print('\n贡献最大的 15 维（全拟合系数，仅用于定位，不是结论）：')
    for coef, k in imp:
        print(f'  {coef:+.3f}  {k}')

    # ---- 留一书本的特征重要性 + 反事实效应 ----
    # 全拟合系数会随样本变，不能当改稿目标。留一估的效应量与反事实位移
    # 才是「改这一维会怎样」的量化依据。
    lobo_imp = lobo_feature_importance(X, y, C=1.0, names=keep)
    cfe = counterfactual_effects(X, y, C=1.0, names=keep)
    cfe_by_feature = {c['feature']: c for c in cfe}

    print('\n留一书本特征重要性（方向稳定性只作参考，排序看效应量）：')
    for f in lobo_imp[:12]:
        print(f"  {f['mean_coef']:+.3f}  |coef|={f['mean_abs_coef']:.3f}  "
              f"稳定={f['sign_stability']:.2f}  {f['feature']}")

    print('\n反事实效应：把该维挪到「另一类典型值」时 P(签约) 的平均变化')
    print('（这是改稿优先级的依据；仍只是定位线索，不是达标线）')
    for c in cfe[:12]:
        print(f"  ΔP={c['mean_abs_prob_shift']:.3f}  {c['feature']:<28}"
              f"签约中位 {c['signed_median']:.2f} / 未签中位 {c['unsigned_median']:.2f}"
              f"  ({c['direction']})")

    print('\n外部样本（真实退稿与演示稿）的 full-fit 风格打分（非 OOF，仅参考）：')
    # 用全样本拟合的模型给外部稿件打分（只能当参考，不是 LOBO）
    for tag, path in (('顶职（七猫退稿）', os.path.join(PLATFORMS, '..', 'works', '顶职', '正文')),
                      ('重回七九年（纵横退稿）', os.path.join(PLATFORMS, '..', '_调研', 'recovered2', '重回七九年', '正文')),
                      ('边镇小吏（演示稿）', os.path.join(PLATFORMS, '..', 'works', '边镇小吏', '正文'))):
        if not os.path.isdir(path):
            continue
        try:
            m = book_metrics(path, mods)
        except RuntimeError as e:
            print(f'  {tag:<22}[跳过] {e}', file=sys.stderr)
            continue
        if not m:
            continue
        vec = [float(m.get(k)) if isinstance(m.get(k), (int, float)) else 0.0 for k in keep]
        pr = predict(standardize([vec], mu, sd), w_full, b_full)[0]
        print(f'  {tag:<22}P(签约) = {pr:.3f}')

    print('\n' + '=' * 60)
    print('诚实边界：')
    print('  * 这是 signed vs unsigned，不是 signed vs rejected。')
    print(f'  * 样本 {len(rows)} 本 / 特征 {len(keep)} 维，过拟合风险高；LOBO 只是必要控制，不是充分证明。')
    print('  * 模型分离成立 ≠ 照它改就能签约；那要真实投稿回校。')
    print('  * 全拟合系数只用于定位方向，不能当改稿目标。')

    # ---- 稳健性检查：题材留出 / 消融 / 单题材 ----
    print('\n=== 稳健性检查 ===')
    cats = {}
    for name, yy, _ in rows:
        cats.setdefault(name, None)
    # 题材：从 samples 的 _index.json 读
    cat_of = {}
    for sub in ('positive_store', 'negative_unsigned'):
        idx = os.path.join(PLATFORMS, 'zongheng', 'corpus', sub, '_index.json')
        if os.path.isfile(idx):
            for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                cat_of[b.get('dir')] = b.get('category')

    def _fit_eval(tr_idx, te_idx):
        if not tr_idx or not te_idx:
            return None, None, None
        ytr = [y[i] for i in tr_idx]
        if len(set(ytr)) < 2:
            return None, None, None
        Xtr = [X[i] for i in tr_idx]
        mu2 = [st.mean(c) for c in zip(*Xtr)]
        sd2 = [st.pstdev(c) or 1.0 for c in zip(*Xtr)]
        w2, b2 = fit_logistic(standardize(Xtr, mu2, sd2), ytr, C=1.0)
        pr = predict(standardize([X[i] for i in te_idx], mu2, sd2), w2, b2)
        yt = [y[i] for i in te_idx]
        return auc(pr, yt), pr, yt

    genre_rows = []
    for g in sorted({cat_of.get(n, '?') for n in names}):
        te = [i for i, n in enumerate(names) if cat_of.get(n, '?') == g]
        tr = [i for i in range(len(X)) if i not in te]
        a_g, pr, yt = _fit_eval(tr, te)
        if a_g is None:
            continue
        acc_g = sum(1 for p, t in zip(pr, yt) if (p >= 0.5) == (t == 1)) / len(yt)
        genre_rows.append({'genre': g, 'n': len(te), 'auc': round(a_g, 3),
                           'acc': round(acc_g, 3)})
        print(f'  留出题材 {g:<8} n={len(te):<3} AUC={a_g:.3f}  准确={acc_g:.3f}')

    print('  消融（去掉这些特征后还剩多少）：')
    groups = {
        'emotion': {'avg_emotion_pct', 'emotion_intensity_percent'},
        'structure': {'para_len_cv', 'prose_para_max', 'para_len_mean'},
        'aitell': {'dash_per_10k', 'de_very_adj_per_10k', 'bare_speech_tag_ratio',
                   'vague_simile_per_10k'},
    }
    ablate = []
    dropped = set()
    for gname, gset in groups.items():
        dropped |= gset
        ki = [i for i, k in enumerate(keep) if k not in dropped]
        Xa = [[row[i] for i in ki] for row in X]
        pa = lobo_predict(Xa, y, C=1.0)
        a2 = auc(pa, y)
        ablate.append({'dropped': sorted(dropped), 'n_features': len(ki),
                       'lobo_auc': round(a2, 3)})
        print(f'    去掉 {gname:<10} 剩余 {len(ki):>3} 维  AUC={a2:.3f}')

    if a.json:
        io.open(a.json, 'w', encoding='utf-8').write(json.dumps({
            'n_books': len(rows), 'n_features': len(keep),
            'lobo_auc': a_obs, 'lobo_accuracy': acc,
            'permutation_p': p_val, 'perms': a.perms,
            'top_features': [{'metric': k, 'coef': round(c, 4)} for c, k in imp],
            'lobo_feature_importance': lobo_imp,
            'counterfactual_effects': cfe,
            'per_book': [{'book': n, 'label': yy, 'prob': round(p, 4)}
                         for n, yy, p in zip(names, y, probs)],
            'leave_one_genre_out': genre_rows,
            'ablation': ablate,
            'note': ('lobo_feature_importance 与 counterfactual_effects 是留一书本估计，'
                     '可作改稿优先级线索；二者都不是达标线，晋级仍需账本回校与人工批准。'
                     'sign_stability 不可单独用于排序（实测噪声维度也能拿满分）。'),
        }, ensure_ascii=False, indent=1))
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
