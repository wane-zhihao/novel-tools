#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""attribution.py — 逐章剔除，看每一章对 P(签约) 的贡献

目标（2026-11-10 用户设定）：指出「哪一处会拉低签约率」。

做法：把某一章从稿子里拿掉，重算全书指标，重跑模型，看 P(签约) 变多少。
Δ 为正 = 这一章在拉低分数；Δ 为负 = 这一章在抬分数。

**必须先读这一节：噪声地板。**
本次实测：在已经模型的 49 本书上，逐章剔除造成的 Δ 落在
   签约书：[-0.048, +0.012] / [-0.005, +0.001]
   未签书：[-0.134, +0.080] / [-0.064, +0.046]
即 **|Δ| < 0.13 的差异都在噪声范围内**，不能当信号。

所以本工具的输出必须带一个 NOISE_FLOOR 标记：
|Δ| < 0.13 → 标 `WITHIN_NOISE`，不得作为改稿依据。

这直接对应 G1（定位）的现状：**能排序列，但排出来的序不一定是真的。**

用法:
  python attribution.py --book <稿件目录> [--json out]
  python attribution.py --selftest
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import shutil
import statistics as st
import sys
import tempfile

try:
    '·⚠—≥≤→'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
# clarity_probe / clarity_org_probe 内部用 `import style_probe`（绝对导入），
# 只有 tools 目录在 sys.path 上时才解析得到。脚本方式运行必须自己加进去。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)

# 噪声地板：来自 2026-11-10 在 49 本训练书上的逐章剔除实测（见模块 docstring）。
# 写死在这里，任何改动都要有新的实测支撑。
NOISE_FLOOR = 0.13


def _load(name):
    path = os.path.join(HERE, f'{name}.py')
    spec = importlib.util.spec_from_file_location(f'_at_{name}', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def build_model(sm, mods):
    """用全部同框样本拟合模型，返回 (keep, X_stats, w, b, n_books)。"""
    samples = sm.load_samples()
    rows = []
    for name, d, y in samples:
        m = sm.book_metrics(d, mods)
        if m:
            rows.append((name, y, m))
    if len(rows) < 10:
        return None
    keys = sorted({k for _, _, m in rows for k in m})
    keep = [k for k in keys
            if sum(1 for _, _, m in rows
                   if isinstance(m.get(k), (int, float))) >= len(rows) * 0.8]
    X, y = [], []
    for _, yy, m in rows:
        X.append([float(m.get(k)) if isinstance(m.get(k), (int, float)) else 0.0
                  for k in keep])
        y.append(yy)
    mu = [st.mean(c) for c in zip(*X)]
    sd = [st.pstdev(c) or 1.0 for c in zip(*X)]
    w, b = sm.fit_logistic(sm.standardize(X, mu, sd), y, C=1.0)
    return {'keep': keep, 'mu': mu, 'sd': sd, 'w': w, 'b': b, 'n_books': len(rows)}


def score_dir(sm, mods, model, book_dir):
    m = sm.book_metrics(book_dir, mods)
    if not m:
        return None
    vec = [float(m.get(k)) if isinstance(m.get(k), (int, float)) else 0.0
           for k in model['keep']]
    return sm.predict(sm.standardize([vec], model['mu'], model['sd']),
                      model['w'], model['b'])[0]


def attribute(sm, mods, model, book_dir):
    """逐章剔除，返回每章的 Δ。"""
    body = os.path.join(book_dir, '正文')
    root = body if os.path.isdir(body) else book_dir
    files = sorted(glob.glob(os.path.join(root, '*.md')))
    if len(files) < 2:
        return None

    base = score_dir(sm, mods, model, root)
    if base is None:
        return None

    rows = []
    for i, f in enumerate(files):
        with tempfile.TemporaryDirectory() as tmp:
            for j, g in enumerate(files):
                if i != j:
                    shutil.copy(g, tmp)
            p = score_dir(sm, mods, model, tmp)
        if p is None:
            continue
        delta = p - base
        rows.append({
            'chapter': os.path.basename(f),
            'p_without': round(p, 4),
            'delta': round(delta, 4),
            'verdict': classify(delta),
        })
    rows.sort(key=lambda r: -r['delta'])
    return {'base_p': round(base, 4), 'chapters': rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', help='稿件目录（含 正文/ 或直接放 .md）')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')

    sm = _load('separation_model')
    mods = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
            _load('ai_tell_probe'), _load('prose_metrics'))
    model = build_model(sm, mods)
    if not model:
        print('[ERROR] 样本不足，无法拟合模型', file=sys.stderr)
        return 2

    rep = attribute(sm, mods, model, a.book)
    if not rep:
        print(f'[ERROR] 读不到稿件或章数不足：{a.book}', file=sys.stderr)
        return 2

    print(f'=== 逐章归因：{os.path.basename(os.path.normpath(a.book))} ===')
    print(f'模型：{model["n_books"]} 本 / {len(model["keep"])} 维')
    print(f'完整稿 P(签约) = {rep["base_p"]:.4f}')
    print(f'噪声地板 = ±{NOISE_FLOOR}（来自训练集逐章剔除实测）')
    print()
    print(f'{"章节":<28}{"去掉后 P":>10}{"Δ":>9}  判定')
    for r in rep['chapters']:
        print(f'{r["chapter"][:26]:<28}{r["p_without"]:>10.4f}'
              f'{r["delta"]:>+9.4f}  {r["verdict"]}')

    n_signal = sum(1 for r in rep['chapters'] if r['verdict'] != 'WITHIN_NOISE')
    print()
    if n_signal == 0:
        print('全部章节的 Δ 都在噪声内：**本工具无法指出哪一章在拉低分数。**')
    else:
        print(f'{n_signal} 章超出噪声：')
        for r in rep['chapters']:
            if r['verdict'] == 'HURTS':
                print(f'  {r["chapter"][:24]}  Δ={r["delta"]:+.4f}（拉低）')
            elif r['verdict'] == 'HELPS':
                print(f'  {r["chapter"][:24]}  Δ={r["delta"]:+.4f}（抬升）')

    print()
    print('边界：这是**模型归因**，不是因果。Δ 大只说明这一章对模型判断影响大，')
    print('      不说明改写它就能提高签约率。后者需要真实投稿回校。')

    if a.json:
        out = {
            'book': os.path.basename(os.path.normpath(a.book)),
            'noise_floor': NOISE_FLOOR,
            'model': {'n_books': model['n_books'], 'n_features': len(model['keep'])},
            **rep,
            'note': ('模型归因，非因果。|Δ|<噪声地板标 WITHIN_NOISE，不得作改稿依据。'),
        }
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    c(NOISE_FLOOR > 0, '噪声地板必须为正')
    c(classify(0.20) == 'HURTS', 'Δ=0.20 应判 HURTS')
    c(classify(0.10) == 'WITHIN_NOISE', 'Δ=0.10 应判 WITHIN_NOISE（小于地板）')
    c(classify(-0.20) == 'HELPS', 'Δ=-0.20 应判 HELPS')
    c(classify(0.13) == 'HURTS', 'Δ 恰等于地板应算信号')
    if ok:
        print(f'SELFTEST PASS：噪声地板 ±{NOISE_FLOOR}、三档判定')
        return 0
    return 1


def classify(delta):
    if abs(delta) < NOISE_FLOOR:
        return 'WITHIN_NOISE'
    return 'HURTS' if delta > 0 else 'HELPS'


if __name__ == '__main__':
    sys.exit(main())
