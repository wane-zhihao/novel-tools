#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_candidate.py — 一个候选闸门（**已证伪，不可用；留作反面教材**）

## ⛔ 2026-11-13 状态：**过不了门槛 C，两个指标都是排版指标**

它当初的成绩（过门槛 A 与 B）是真的，但现在知道那不够：

    同一批字，只把段落按引号边界重排（零字符改动，只加回车）：
        顶职     0.1731 → 0.3822   NOT_LIKE_SIGNED → LIKE_SIGNED
        边镇小吏  0.0327 → 0.3956   NOT_LIKE_SIGNED → LIKE_SIGNED

    校准集 116 本里，重排后判定翻转 21 本（18.1%）。

拆开看：
    turn_per_para   在「引号边界归一」后 AUC 0.818 → 0.546（判别力消失）
    very_long_ratio 在「一句一段归一」后 AUC 0.867 → 0.585（判别力消失）

即：两个指标都在数**段落边界落在哪**，不是数内容。
改回车比改任何一句话都便宜，所以这个分数不能用来指导改稿。

详见：
    tools/gate_c_layout_audit.py     复跑翻组实验
    data/metric-lab-round1-2026-11-12.md §九

## 原始设计（以下保留，供审计）

    score = 0.9 × (very_long_ratio 的标准化值，方向取反)
          + 0.1 × (turn_per_para  的标准化值，方向取反)

    very_long_ratio = ≥100 字的段 / 全部段
    turn_per_para   = 每段平均引号对数（每段几轮对白）

## 它**不能**说什么

1. **不是签约预测**。校准集是纵横 `signed vs unsigned`，不是 `signed vs rejected`。
2. **没说改法有效**。没有任何干预实验证明「减少长段 → 签约率上升」。
3. **只在纵横校准过**。七猫稿不适用（平台分布形状不同）。
4. **不测内容**。见文件头：零字改动重排即可翻组。

## 用法

    python gate_candidate.py --selftest
    python gate_candidate.py --book "F:/小说/works/顶职"
"""
import argparse
import glob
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

W_VERY_LONG = 0.9
W_TURN = 0.1
SHORT_LONG = 100


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_gc_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def book_root(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


def paragraphs(book):
    out = []
    for path in sorted(glob.glob(os.path.join(book_root(book), '*.md'))):
        with io.open(path, encoding='utf-8') as f:
            for line in f:
                s = line.strip()
                if s and not s.startswith('#'):
                    out.append(s)
    return out


def raw_features(ps):
    """两个原始指标。"""
    n = len(ps)
    vl = sum(1 for p in ps if len(p) >= SHORT_LONG) / n if n else 0.0
    import re
    QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
    DIALOG = ('“', '「', '"')
    dialog = [p for p in ps if any(q in p for q in DIALOG)]
    tp = (sum(len(QUOTED.findall(p)) for p in dialog) / len(dialog)) if dialog else 0.0
    return {'very_long_ratio': vl, 'turn_per_para': tp}


def calibration():
    """从校准集算标准化参数与方向。每次现算，不写死。"""
    sm = _load('separation_model')
    rows = []
    for name, d, y in sm.load_samples():
        f = raw_features(paragraphs(d))
        rows.append({'y': y, **f})
    pos = [r for r in rows if r['y'] == 1]
    neg = [r for r in rows if r['y'] == 0]
    if len(pos) < 10 or len(neg) < 10:
        return None
    out = {'n_signed': len(pos), 'n_unsigned': len(neg)}
    for k in ('very_long_ratio', 'turn_per_para'):
        vals = [r[k] for r in rows]
        m = st.mean(vals)
        sd = st.pstdev(vals) or 1.0
        mp = st.mean(r[k] for r in pos)
        mn = st.mean(r[k] for r in neg)
        # 方向：签约均值更高的 → +1；否则 -1
        out[k] = {'mean': m, 'sd': sd, 'signed_mean': mp,
                  'unsigned_mean': mn, 'direction': 1 if mp >= mn else -1}
    return out


def score(raw, cal):
    s = 0.0
    for k, w in (('very_long_ratio', W_VERY_LONG), ('turn_per_para', W_TURN)):
        c = cal[k]
        s += w * c['direction'] * ((raw[k] - c['mean']) / c['sd'])
    return s


def evaluate(book, cal=None):
    cal = cal or calibration()
    if not cal:
        return {'error': '校准集不可用'}
    ps = paragraphs(book)
    if not ps:
        return {'error': '读不到稿件'}
    raw = raw_features(ps)
    return {
        'book': os.path.basename(os.path.normpath(book)),
        'raw': raw,
        'score': round(score(raw, cal), 4),
        'calibration': {'n_signed': cal['n_signed'],
                        'n_unsigned': cal['n_unsigned'],
                        'directions': {k: cal[k]['direction']
                                       for k in ('very_long_ratio', 'turn_per_para')}},
        'note': ('本分数**不是签约概率**。校准集是纵横 signed vs unsigned。'
                 '没有任何干预实验证明「减少长段 → 签约率上升」。'),
    }


def render(rep):
    if 'error' in rep:
        print(f"  错误：{rep['error']}")
        return
    r = rep['raw']
    print(f"=== 候选闸门：{rep['book']} ===")
    print(f"  very_long_ratio = {r['very_long_ratio']:.4f}"
          f"（≥{SHORT_LONG} 字的段占比，权重 {W_VERY_LONG}）")
    print(f"  turn_per_para   = {r['turn_per_para']:.4f}"
          f"（每段平均引号对，权重 {W_TURN}）")
    print(f"  组合分数 = {rep['score']:.4f}")
    print()
    print('  ⛔ 本候选已证伪：零字改动重排即可翻组（见文件头 2026-11-13 记录）。')
    print('     这个分数**不可用于指导改稿**，只保留用于复算与审计。')
    print()
    d = rep['calibration']['directions']
    print(f"  方向：very_long_ratio {'越高越好' if d['very_long_ratio']==1 else '越低越好'}；"
          f"turn_per_para {'越高越好' if d['turn_per_para']==1 else '越低越好'}")
    print(f"  校准：{rep['calibration']['n_signed']} 签 / "
          f"{rep['calibration']['n_unsigned']} 未签")
    print()
    print(f"  边界：{rep['note']}")


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    ps = ['短句。'] * 10 + ['长' * 120] * 2
    f = raw_features(ps)
    c(abs(f['very_long_ratio'] - 2 / 12) < 1e-6, 'very_long_ratio 算错')
    ps2 = ['“一。”两句。'] * 4
    f2 = raw_features(ps2)
    c(f2['very_long_ratio'] == 0.0, '无长段应为 0')
    c(abs(f2['turn_per_para'] - 1.0) < 1e-6, '每段 1 对引号应为 1.0')
    cal = calibration()
    c(cal is not None and cal['n_signed'] >= 50, '校准集应可用')
    c(abs(W_VERY_LONG + W_TURN - 1.0) < 1e-9, '权重应和为 1')

    if ok:
        print('SELFTEST PASS：两个指标计算正确、校准集可用、权重和为 1')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')
    rep = evaluate(a.book)
    render(rep)
    if a.json and 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
