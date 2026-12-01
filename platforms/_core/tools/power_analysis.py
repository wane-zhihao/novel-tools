#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""power_analysis.py — 判别力验证的**统计功效**分析：门槛到底要几本？

背景（2026-11-08 审计）：`discrimination.py` 的 `MIN_NEG_BOOKS=3 / MIN_POS_BOOKS=6`
是计划阶段拍下的数字，从未做过统计推导。而同一工具的 `SAMPLES_PASSED_PENDING_LEDGER`
判据要求「按书聚类 bootstrap CI 的分离下界 > 0.5」——在 3 本对 6 本时这个条件
几乎不可能满足。**门槛与判据自相矛盾**，必须量化出来。

方法：Hanley & McNeil (1982) 的 AUC 方差近似 + 正态近似样本量公式。
  Q1 = θ/(2−θ),  Q2 = 2θ²/(1+θ)
  Var(AUC) ≈ [θ(1−θ) + (n1−1)(Q1−θ²) + (n2−1)(Q2−θ²)] / (n1·n2)
  要求 (θ−0.5)/SE ≥ z_{1−α/2} + z_{1−β}
本仓库的独立单元是**书**，不是章，因此 n 就是书数。

用法:
  python power_analysis.py                    # 对当前门槛与目标 AUC 做表
  python power_analysis.py --selftest
退出码 0 正常 / 1 自检失败。
"""
import argparse
import json
import math
import os
import sys

try:
    '⚠·—≥≤'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')


def z_for(p):
    """标准正态分位数（bisect 反解，无 scipy 依赖）。"""
    lo, hi = 0.0, 6.0
    for _ in range(200):
        mid = (lo + hi) / 2
        cdf = 0.5 * (1 + math.erf(mid / math.sqrt(2)))
        if cdf < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def auc_se(theta, n1, n2):
    """Hanley–McNeil AUC 标准误近似。"""
    q1 = theta / (2 - theta)
    q2 = 2 * theta * theta / (1 + theta)
    var = (theta * (1 - theta) + (n1 - 1) * (q1 - theta * theta)
           + (n2 - 1) * (q2 - theta * theta)) / (n1 * n2)
    return math.sqrt(max(var, 1e-12))


def required_n(theta=0.8, alpha=0.05, power=0.8, ratio=1.0):
    """达到目标 AUC 检出所需的每侧书数（ratio = n_neg / n_pos）。返回 (n_pos, n_neg)。"""
    z = z_for(1 - alpha / 2) + z_for(power)
    # 二分搜索 n_pos
    lo, hi = 2, 400
    while lo < hi:
        mid = (lo + hi) // 2
        n_pos = mid
        n_neg = max(2, int(round(mid * ratio)))
        se = auc_se(theta, n_pos, n_neg)
        if (theta - 0.5) / se >= z:
            hi = mid
        else:
            lo = mid + 1
    return lo, max(2, int(round(lo * ratio)))


def achieved_power(theta, n_pos, n_neg, alpha=0.05):
    se = auc_se(theta, n_pos, n_neg)
    z = z_for(1 - alpha / 2)
    return 0.5 * (1 + math.erf(((theta - 0.5) / se - z) / math.sqrt(2)))


def analyse():
    disc = __import__('importlib').import_module('discrimination') if False else None
    sys.path.insert(0, HERE)
    import discrimination as d
    cfg = json.load(open(os.path.join(DATA, 'samples.json'), encoding='utf-8'))
    cur_neg, cur_pos = d.MIN_NEG_BOOKS, d.MIN_POS_BOOKS

    rows = []
    for theta in (0.70, 0.75, 0.80, 0.85, 0.90):
        need_pos, need_neg = required_n(theta)
        pw_now = achieved_power(theta, cur_pos, cur_neg)
        rows.append({'target_auc': theta, 'required_pos_books': need_pos,
                     'required_neg_books': need_neg,
                     'power_at_current_minimum': round(pw_now, 3)})

    # 现有样本（每侧实际书数）
    inv = {}
    for p, pc in cfg['platforms'].items():
        inv[p] = {
            'pos_books': sum(g.get('books') or 0 for g in pc.get('positive_groups') or []),
            'neg_books': len(pc.get('negative_groups') or []),
        }

    out = {
        'tool': 'power_analysis.py', 'version': 1,
        'method': 'Hanley–McNeil AUC variance + normal approximation; independent unit = book',
        'alpha': 0.05, 'power': 0.80,
        'current_thresholds': {'min_neg_books': cur_neg, 'min_pos_books': cur_pos},
        'table': rows,
        'inventory': inv,
        'consistency_check': {
            'issue': ('SAMPLES_PASSED_PENDING_LEDGER 要求按书聚类 CI 分离下界 > 0.5，'
                      f'而 MIN_NEG_BOOKS={cur_neg}/MIN_POS_BOOKS={cur_pos} 在该 AUC 下'
                      f'只有约 {achieved_power(0.8, cur_pos, cur_neg):.0%} 把握检出真效应'),
            'verdict': 'THRESHOLDS_TOO_LOW',
            'recommendation': (f'检出 AUC=0.80 需每侧约 {required_n(0.8)[0]} 本；'
                               '当前门槛只够检出 AUC≈0.9 以上的极强效应'),
        },
        'note': ('本分析只回答「要几本才能验证」，不改变任何指标结论；'
                 '所有指标仍为 UNVERIFIED，内部标准仍按定义为未定义。'),
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    out = analyse()
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    print('=== 统计功效：验证一项指标需要多少本书（独立单元=书）===')
    print(f"当前门槛：拒稿书 ≥{out['current_thresholds']['min_neg_books']}、"
          f"签约书 ≥{out['current_thresholds']['min_pos_books']}\n")
    print(f"{'目标AUC':<10}{'需要拒稿书':<12}{'需要签约书':<12}{'当前门槛下的功效':<16}")
    for r in out['table']:
        print(f"{r['target_auc']:<10}{r['required_neg_books']:<12}"
              f"{r['required_pos_books']:<12}{r['power_at_current_minimum']:<16.0%}")
    print('\n=== 现有库存 ===')
    for p, v in out['inventory'].items():
        print(f"  {p:<10}签约书 {v['pos_books']} 本 / 拒稿书 {v['neg_books']} 本")
    print('\n' + out['consistency_check']['issue'])
    print(out['consistency_check']['recommendation'])
    out_path = os.path.join(DATA, 'power-analysis.json')
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f'\n报告已写入 {out_path}')
    return 0


def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    # 单调性：目标 AUC 越高，需要样本越少
    a = required_n(0.95)[0]
    b = required_n(0.80)[0]
    c = required_n(0.65)[0]
    check(a < b < c, f'所需样本应随 AUC 提高而下降：0.95→{a}, 0.80→{b}, 0.65→{c}')
    # 已知量级：AUC=0.8、α=.05、power=.8 大致需要每侧 8–14 本（Hanley–McNeil 常见区间）
    check(6 <= b <= 16, f'AUC=0.80 的所需样本应在 6–16 之间，实际 {b}')
    # 功效随样本增加
    check(achieved_power(0.8, 30, 30) > achieved_power(0.8, 6, 3),
          '样本增加后功效应提高')
    # 与 discrimination 门槛的关系
    sys.path.insert(0, HERE)
    import discrimination as d
    check(achieved_power(0.8, d.MIN_POS_BOOKS, d.MIN_NEG_BOOKS) < 0.8,
          '当前门槛下 AUC=0.80 的功效应不足 80%（这正是要暴露的矛盾）')
    if ok:
        print('SELFTEST PASS：样本量随效应量单调、量级正确、门槛功效不足已暴露')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
