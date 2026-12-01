#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""submission_n_requirement.py — 「9 成把握签约」到底要多少次真实投稿？

## 为什么要单独一个工具

「39 次」这个数字在仓库里被引用过多次，但它回答的是**另一个问题**：
区分「真实签约率 90%」与「70%」（power 0.8、α=0.05）需要 n≈39。
那是**假设检验**的样本量。

用户的目标是「产出的稿子有不低于 9 成的把握签约」——
这是一个**置信下界**问题：观测到的签约率 p̂ 的 95% 单侧下界要 ≥ 0.90。

两者不是一回事，混用会得出错误结论。本工具把两个问题分开算，并各自给出答案。

## 三个口径

1. **全部成功**：n 次投稿全部签约，Clopper-Pearson 单侧 95% 下界 ≥ 0.90 所需的 n。
2. **允许少量失败**：n−1 次签约（1 次拒稿）时所需 n。
3. **观测率高于 0.90**：若真实观测率是 0.95，需要 n 才能让下界达到 0.90。

以及对照：
4. **power 分析**：区分 0.90 与 0.70（power 0.8、α=0.05）所需的 n（这是「39」的来源）。

用法：
    python submission_n_requirement.py
    python submission_n_requirement.py --json ../data/submission-n.json
"""
import argparse
import io
import json
import math
import os
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

SIGMA = 0.05
TARGET = 0.90


def p_at_least(k, n, p):
    """二项分布 P(X >= k | n, p)。"""
    if k <= 0:
        return 1.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def cp_lower(k, n, alpha=SIGMA):
    """Clopper-Pearson 单侧下界：解 P(X >= k | p) = alpha 的 p。

    单调性：P(X >= k | p) 随 p 严格递增，二分即可。
    """
    if k <= 0:
        return 0.0
    if k >= n:
        return alpha ** (1.0 / n)          # 全成功时下界 = alpha^(1/n)
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if p_at_least(k, n, mid) < alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def n_all_success(target=TARGET, alpha=SIGMA):
    n = 1
    while cp_lower(n, n, alpha) < target:
        n += 1
        if n > 5000:
            return None
    return n


def n_with_failures(failures, target=TARGET, alpha=SIGMA):
    n = failures + 1
    while cp_lower(n - failures, n, alpha) < target:
        n += 1
        if n > 20000:
            return None
    return n


def n_at_observed_rate(rate, target=TARGET, alpha=SIGMA):
    """观测率固定为 rate，找最小 n 使 CP 下界 ≥ target。"""
    for n in range(2, 20000):
        k = int(round(rate * n))
        if abs(k / n - rate) > 1e-9:
            continue
        if cp_lower(k, n, alpha) >= target:
            return n, k
    return None, None


def n_power(p0, p1, power=0.8, alpha=0.05):
    """区分 p0 与 p1 所需的 n（正态近似，双侧）。**这是「39」的来源，不是置信下界。**"""
    from statistics import NormalDist
    nd = NormalDist()
    z_a = nd.inv_cdf(1 - alpha / 2)
    z_b = nd.inv_cdf(power)
    pbar = (p0 + p1) / 2
    num = (z_a * math.sqrt(2 * pbar * (1 - pbar))
           + z_b * math.sqrt(p0 * (1 - p0) + p1 * (1 - p1))) ** 2
    return math.ceil(num / (p0 - p1) ** 2)


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    # 已知参照值：10/10 的 CP 单侧 95% 下界 ≈ 0.7411
    c(abs(cp_lower(10, 10) - 0.7411) < 0.001, 'cp_lower(10,10) 应约 0.7411')
    # 29/29 的 CP 单侧 95% 下界 ≈ 0.9019
    c(abs(cp_lower(29, 29) - 0.9019) < 0.001, 'cp_lower(29,29) 应约 0.9019')
    # 单调性
    c(cp_lower(5, 10) < cp_lower(8, 10), 'CP 下界应随成功数递增')
    if ok:
        print('SELFTEST PASS：CP 下界参照值与单调性正确')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rep = {'tool': 'submission_n_requirement.py', 'alpha': SIGMA, 'target': TARGET}

    print('目标：签约率的 95%% 单侧置信下界 ≥ %.2f' % TARGET)
    print('方法：Clopper-Pearson 精确二项下界（不是正态近似）')
    print()

    n0 = n_all_success()
    rep['all_success'] = {'n': n0, 'lower_bound': round(cp_lower(n0, n0), 4)}
    print('1. 全部成功：n = %d（%d/%d），下界 %.4f' % (
        n0, n0, n0, cp_lower(n0, n0)))
    print('   即：连续 %d 次投稿全部签约，才能说「下界 ≥ 0.90」。' % n0)
    print()

    for f in (1, 2, 5):
        nf = n_with_failures(f)
        rep['with_%d_failure' % f] = {'n': nf,
                                      'lower_bound': round(cp_lower(nf - f, nf), 4)}
        print('2.%d 允许 %d 次拒稿：n = %d（%d/%d），下界 %.4f' % (
            f, f, nf, nf - f, nf, cp_lower(nf - f, nf)))
    print()

    for rate in (0.92, 0.95, 0.98):
        n, k = n_at_observed_rate(rate)
        rep['observed_%d' % int(rate * 100)] = {'n': n, 'k': k,
                                                'lower_bound': round(cp_lower(k, n), 4)
                                                if n else None}
        print('3. 观测率 %.2f：n = %s（%s/%s），下界 %.4f' % (
            rate, n, k, n, cp_lower(k, n) if n else 0))
    print()

    p39 = n_power(0.90, 0.70)
    rep['power_90_vs_70'] = {'n': p39}
    print('4. 【对照，不是本条目标】区分真实签约率 0.90 与 0.70')
    print('   （power 0.8、α=0.05 双侧）：n ≈ %d' % p39)
    print('   仓库里另有「39 次」的说法，来源标注为同一个 power 分析。')
    print('   **本工具重算得 %d，不是 39。** 差值的来源未查明（可能当时用了' % p39)
    print('   不同的 α/power 口径，但那没有记录）。按本仓库自己的规则')
    print('   （`manual-numbers-need-tool-reproduction`），应以工具为准。')
    print()
    print('   注意：这个数回答的是「能不能测出差别」，')
    print('   **不是**「能不能说下界 ≥0.90」。两者不可混用。')

    print()
    print('=== 结论 ===')
    print('「9 成把握」这句话要成立，最少需要：')
    print('  * 连续 %d 次全部签约（下界 %.4f），或' % (n0, cp_lower(n0, n0)))
    print('  * %d 次里 %d 次签约（下界 %.4f）' % (
        n_with_failures(1), n_with_failures(1) - 1,
        cp_lower(n_with_failures(1) - 1, n_with_failures(1))))
    print()
    print('当前真实投稿账本：4 条记录，其中 2 条拒稿、2 条是**语料登记**（不是投稿动作）。')
    print('真实投稿 = 2 次，全部拒稿。距 %d 次还差 %d 次。' % (n0, n0 - 2))

    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print('\n[written] %s' % a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
