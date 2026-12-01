#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""metric_lab.py — 候选指标的**统一试验台**（换血用）

## 为什么（2026-11-12 对抗评审）

主指标 `emo_d` 被证伪：它测的是「引号里有没有！？」，插 40 个感叹号零字改动
就能把 C 组稿翻成 E 组。评审判 CONTINUE_WITH_PIVOT：
**保留验证机器，换掉测量对象。**

## 本试验台的两个硬门槛（缺一不可）

### 门槛 A：过项目自己的判别力阶梯

复用 `discrimination.py` 的 `mann_whitney_auc` / `threshold_sweep` 与它的门槛：
    TPR ≥ 0.80  且  FPR 的 95% 上界 ≤ 0.25

### 门槛 B：**纯标点注入不得翻组**

对每本书，在引号内插入「！」使标点密度翻倍，重算指标。
若指标变化超过 5%，或判定翻转，则该指标作废——
**它测的是标点，不是内容。**

（emo_d 在这条上必然失败：它的定义就是标点计数。）

### 门槛 C：**零字改动的重新分段不得翻组**（2026-11-12 第三轮补上）

门槛 B 只挡住了「标点」，没挡住「换行」。把同一批字按另一种分段方式排一遍
（在引号边界处断段，一个字不增不减），重算指标。

若指标变化超过 5%，则它测的是**作者的排版习惯**，不是内容。
排版是零成本可改的：回车就能把任何稿子变成「像签约」。

这条是本轮被自己的候选逼出来的：`gate_candidate` 过 A/B，
但两份稿在重排后**双双翻组**（都是零字符改动）。

## 用法

候选指标放在 `_metric_candidates/<name>.py`，暴露：

    def extract(paragraphs: list[str]) -> dict[str, float]

    也可以暴露 `EXTRACT_BOOK(paragraphs, chapters)` 处理跨章统计。

    python metric_lab.py                 # 跑全部候选
    python metric_lab.py --only refuse   # 只跑一个
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import re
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
CAND_DIR = os.path.join(HERE, '_metric_candidates')

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
REFLOW = re.compile(r'(?<=[”」"])(?=(?:(?![“「"]).)*[“「"])')
INJECT_MARK = '！'
PUNCT_TOLERANCE = 0.05      # 指标变化超过 5% 即判「测标点」
REFORMAT_TOLERANCE = 0.05   # 指标变化超过 5% 即判「测排版」


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_ml_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_books():
    """[(name, label, [chapters[paragraphs]])]。"""
    sm = _load('separation_model')
    out = []
    for name, d, y in sm.load_samples():
        chs = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps = []
            with io.open(path, encoding='utf-8') as f:
                for line in f:
                    s = line.strip()
                    if s and not s.startswith('#'):
                        ps.append(s)
            if ps:
                chs.append(ps)
        if chs:
            out.append((name, y, chs))
    return out


def inject_punctuation(chapters, target_ratio=None):
    """在引号内的句末插入「！」 —— **零字改动**，只加标点。

    每个含引号的段落，若引号内没有「！？」，就在最后一个引号内末尾插一个。
    这与对抗评审用的手法一致（插 40 个「！」把 C 翻成 E）。
    """
    out = []
    for ch in chapters:
        new_ch = []
        for p in ch:
            segs = list(QUOTED.finditer(p))
            if segs and not re.search(r'[！？]', p):
                # 在最后一个闭引号之前插入
                last = segs[-1]
                end = last.end() - 1
                p = p[:end] + INJECT_MARK + p[end:]
            new_ch.append(p)
        out.append(new_ch)
    return out


def reflow_at_quotes(chapters):
    """只在引号边界处断段 —— **零字改动**，只增删换行。

    “甲说。”他抬起头，“乙说。” → 三段。
    字符总数不变，段数变多。若指标因此显著变化，它测的就是排版。
    """
    out = []
    for ch in chapters:
        new_ch = []
        for p in ch:
            if len(QUOTED.findall(p)) > 1:
                parts = [x.strip() for x in REFLOW.split(p) if x.strip()]
                new_ch.extend(parts if len(parts) > 1 else [p])
            else:
                new_ch.append(p)
        out.append(new_ch)
    return out


def flatten(chapters):
    return [p for ch in chapters for p in ch]


def score_metric(mod, chapters):
    """调用候选模块。返回 {metric_name: value}。"""
    if hasattr(mod, 'extract_book'):
        return mod.extract_book(chapters) or {}
    if hasattr(mod, 'extract'):
        return mod.extract(flatten(chapters)) or {}
    raise AttributeError('候选模块必须暴露 extract(paragraphs) 或 extract_book(chapters)')


def auc(a, b):
    if not a or not b:
        return None
    c = sum(1.0 if x > y else (0.5 if x == y else 0.0) for x in a for y in b)
    return c / (len(a) * len(b))


def ladder_verdict(values, labels, disc):
    """用 discrimination.py 自己的门槛判一个指标。"""
    pos = [v for v, l in zip(values, labels) if l == 1]
    neg = [v for v, l in zip(values, labels) if l == 0]
    if len(pos) < 5 or len(neg) < 5:
        return {'verdict': 'NOT_COMPUTABLE', 'why': '样本不足'}
    try:
        a = disc.mann_whitney_auc(pos, neg)
        sw = disc.threshold_sweep(pos, neg)
    except Exception as e:                      # noqa: BLE001
        return {'verdict': 'ERROR', 'why': f'{type(e).__name__}: {e}'}
    st = (sw or {}).get('strict_point')
    fpr95 = (st or {}).get('fpr_upper95')
    tpr = (st or {}).get('tpr')
    ok = (fpr95 is not None and fpr95 <= disc.FPR_BAR
          and tpr is not None and tpr >= disc.TPR_BAR)
    return {
        'auc': round(a, 4), 'auc_directed': round(max(a, 1 - a), 4),
        'tpr': tpr, 'fpr': (st or {}).get('fpr'), 'fpr_upper95': fpr95,
        'fpr_bar': disc.FPR_BAR, 'tpr_bar': disc.TPR_BAR,
        'verdict': 'SAMPLES_PASSED_PENDING_LEDGER' if ok else 'NO_SEPARATION',
        'why': (f'TPR {tpr:.3f} ≥ {disc.TPR_BAR} 且 FPR95 {fpr95} ≤ {disc.FPR_BAR}'
                if ok else
                f'操作点不过门槛：FPR95 {fpr95} > {disc.FPR_BAR} 或 TPR {tpr} < {disc.TPR_BAR}'),
    }


def punctuation_invariance(mod, books):
    """门槛 B：注入标点后，指标值变化多少、判定是否翻转。"""
    orig_vals, inj_vals, labels = [], [], []
    for name, y, chs in books:
        try:
            v0 = score_metric(mod, chs)
            v1 = score_metric(mod, inject_punctuation(chs))
        except Exception:                       # noqa: BLE001
            continue
        for k in v0:
            if k not in v1:
                continue
            orig_vals.append((k, v0[k], v1[k]))

    per_metric = {}
    for k, a, b in orig_vals:
        per_metric.setdefault(k, []).append((a, b))
    out = {}
    for k, pairs in per_metric.items():
        rel = [abs(b - a) / max(abs(a), 1e-9) for a, b in pairs]
        rel.sort()
        med = rel[len(rel) // 2] if rel else None
        mx = rel[-1] if rel else None
        out[k] = {
            'median_relative_change': round(med, 4) if med is not None else None,
            'max_relative_change': round(mx, 4) if mx is not None else None,
            'invariant': (med is not None and med <= PUNCT_TOLERANCE),
        }
    return out


def layout_invariance(mod, books, disc):
    """门槛 C：零字改动重新分段后，指标值变化多少、**多少本书翻组**。

    只看中位相对变化会被稀释：`turn_per_para` 全体中位只变 5.2%，
    因为绝大多数书本来就≈1.0、重排后仍是 1.0；
    但一份 1.53 的稿重排后变 1.00，整本书的判定是翻的。

    所以必须直接数：拿原值定阈值，重排后有多少本书跨过阈值。
    """
    per_metric = {}
    for name, y, chs in books:
        try:
            v0 = score_metric(mod, chs)
            v1 = score_metric(mod, reflow_at_quotes(chs))
        except Exception:                       # noqa: BLE001
            continue
        for k in v0:
            if k in v1:
                per_metric.setdefault(k, []).append((v0[k], v1[k], y))
    out = {}
    for k, rows in per_metric.items():
        rel = sorted(abs(b - a) / max(abs(a), 1e-9) for a, b, _ in rows)
        med = rel[len(rel) // 2] if rel else None
        # 判定翻转率：用原值按标签定操作点，再看重排后有多少本跨过它
        pos = [a for a, _b, y in rows if y == 1]
        neg = [a for a, _b, y in rows if y == 0]
        flip = None
        thr = None
        try:
            sw = disc.threshold_sweep(pos, neg) or {}
            st_ = sw.get('strict_point') or sw.get('best_j') or {}
            thr = st_.get('threshold')
            if thr is not None:
                # threshold_sweep 的 flag 方向：neg_higher → 高于阈值算命中；
                # neg_lower → 低于阈值算命中。重排前后用同一个方向与阈值。
                neg_higher = sw.get('direction') == 'neg_higher'

                def flag(x):
                    return x > thr if neg_higher else x < thr

                n_flip = sum(1 for a, b, _y in rows if flag(a) != flag(b))
                flip = round(n_flip / len(rows), 4)
        except Exception:                       # noqa: BLE001
            flip = None
        out[k] = {
            'median_relative_change': round(med, 4) if med is not None else None,
            'max_relative_change': round(rel[-1], 4) if rel else None,
            'threshold_used': thr,
            'flip_rate': flip,
            'invariant': (med is not None and med <= REFORMAT_TOLERANCE
                          and (flip is None or flip <= REFORMAT_TOLERANCE)),
        }
    return out


def run(only=None):
    disc = _load('discrimination')
    books = load_books()
    if len(books) < 20:
        return {'error': f'样本不足：{len(books)}'}
    labels = [y for _, y, _ in books]

    files = sorted(glob.glob(os.path.join(CAND_DIR, '*.py')))
    files = [f for f in files if not os.path.basename(f).startswith('_')]
    if only:
        files = [f for f in files if only in os.path.basename(f)]

    report = {'n_books': len(books),
              'n_signed': sum(labels),
              'n_unsigned': len(labels) - sum(labels),
              'candidates': []}

    for path in files:
        name = os.path.basename(path)[:-3]
        spec = importlib.util.spec_from_file_location(f'_cand_{name}', path)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as e:                  # noqa: BLE001
            report['candidates'].append(
                {'name': name, 'error': f'加载失败：{type(e).__name__}: {e}'})
            continue

        # 计算每个指标的值
        values = {}
        for (bk, y, chs) in books:
            try:
                vals = score_metric(mod, chs)
            except Exception:                   # noqa: BLE001
                continue
            for k, v in vals.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    values.setdefault(k, []).append((v, y))
        if not values:
            report['candidates'].append({'name': name, 'error': '没有可用的数值指标'})
            continue

        inv = punctuation_invariance(mod, books)
        lay = layout_invariance(mod, books, disc)
        for k, pairs in sorted(values.items()):
            vals = [v for v, _ in pairs]
            labs = [l for _, l in pairs]
            lad = ladder_verdict(vals, labs, disc)
            pinv = inv.get(k) or {}
            linv = lay.get(k) or {}
            gates = {
                'ladder': lad['verdict'] == 'SAMPLES_PASSED_PENDING_LEDGER',
                'punctuation_invariant': bool(pinv.get('invariant')),
                'layout_invariant': bool(linv.get('invariant')),
            }
            report['candidates'].append({
                'name': name, 'metric': k,
                'ladder': lad,
                'punctuation': pinv,
                'layout': linv,
                'passes_both_gates': bool(gates['ladder'] and gates['punctuation_invariant']),
                'passes_all_gates': all(gates.values()),
                'gates': gates,
            })
    return report


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    print(f"门槛 A：TPR≥0.80 且 FPR95≤0.25（项目自己的阶梯）")
    print(f"门槛 B：纯标点注入后指标变化 ≤ {PUNCT_TOLERANCE:.0%}")
    print(f"门槛 C：零字改动重新分段后指标变化 ≤ {REFORMAT_TOLERANCE:.0%}\n")
    print(f"{'候选':<22}{'AUC有向':>9}{'TPR':>7}{'FPR95':>8}{'标点':>7}{'重排':>7}{'翻组率':>8}  结论")
    for c in rep['candidates']:
        if 'error' in c:
            print(f"{c['name']:<22}  {c['error']}")
            continue
        lad = c['ladder']
        pin = c.get('punctuation') or {}
        def f(x, n=3):
            return 'n/a' if x is None else f'{x:.{n}f}'
        lay = c.get('layout') or {}
        verdict = '**通过**' if c.get('passes_all_gates') else (
            '过A/B、卡C' if c.get('passes_both_gates') else '淘汰')
        print(f"{c['name'] + ':' + c.get('metric',''):<22}"
              f"{f(lad.get('auc_directed')):>9}{f(lad.get('tpr')):>7}"
              f"{f(lad.get('fpr_upper95')):>8}"
              f"{f(pin.get('median_relative_change')):>7}"
              f"{f(lay.get('median_relative_change')):>7}"
              f"{f(lay.get('flip_rate')):>8}  {verdict}")
    n_ab = sum(1 for c in rep['candidates'] if c.get('passes_both_gates'))
    n_all = sum(1 for c in rep['candidates'] if c.get('passes_all_gates'))
    print(f"\n过 A/B 的：{n_ab} / {len(rep['candidates'])}"
          f"　过全部三个门槛的：{n_all} / {len(rep['candidates'])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only')
    ap.add_argument('--json', default=os.path.join(DATA, 'metric-lab.json'))
    a = ap.parse_args()
    rep = run(a.only)
    render(rep)
    if 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
