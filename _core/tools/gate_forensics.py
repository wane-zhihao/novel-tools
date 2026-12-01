#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_forensics.py — 诊断：现行闸门在真实拒稿样本上的表现，以及「让它命中这一本」要付多大代价

目的：把「闸门识别不出被退稿稿」这件事拆成可复算的两问：
  1. 现行区间的实际表现（误杀率 / 命中率）是多少？
  2. 若强行让某一闸门 100% 命中这份拒稿稿，阈值必须收到多窄、正例（签约样本）会被误杀多少？
     —— 这衡量的是「改闸门来认这一本」是不是过拟合。

判别力结论本身由 discrimination.py 给出；本脚本只做取证与代价核算，不改任何判定。

用法:
  python gate_forensics.py --platform qimao
  python gate_forensics.py --platform qimao --selftest
退出码: 0 正常；1 自检失败；2 用法/样本错误。
"""
import argparse
import json
import os
import sys

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
REPO_ROOT = os.path.dirname(PLATFORMS_ROOT)
SAMPLES_JSON = os.path.join(CORE, 'data', 'samples.json')


def load_report(platform):
    path = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'discrimination-report.json')
    if not os.path.isfile(path):
        return None, path
    with open(path, encoding='utf-8') as f:
        return json.load(f), path


def forensics(platform):
    report, path = load_report(platform)
    if report is None:
        print(f'找不到报告：{path}；先跑 discrimination.py --platform {platform}', file=sys.stderr)
        return 2
    cfg_path = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'gates.json')
    with open(cfg_path, encoding='utf-8') as f:
        gates_cfg = json.load(f)
    gates = {g['id']: g for g in gates_cfg.get('gates', [])}

    rows = report['chapter_values']
    pos = [r for r in rows if r['role'] == 'positive']
    neg = [r for r in rows if r['role'] == 'negative']
    print(f"=== {platform} 闸门取证（正 {len(pos)} 章 / 负 {len(neg)} 章）===")
    print(f"来源报告：{path}\n")

    header = (f"{'闸门':<7}{'指标':<24}{'现行区间':<18}{'误杀':>7}{'命中':>7}"
              f"{'100%命中所需阈值':<22}{'该阈值误杀':>10}")
    print(header)
    print('-' * len(header.encode('gbk', errors='replace')))

    out = []
    for m in report['metrics']:
        if m.get('kind') != 'gate':
            continue
        gid = m['gate_id']
        g = gates.get(gid, {})
        key = m['metric']
        pos_vals = [r['values'].get(key) for r in pos if r['values'].get(key) is not None]
        neg_vals = [r['values'].get(key) for r in neg if r['values'].get(key) is not None]
        cb = m.get('current_behavior') or {}
        fpr = cb.get('pos_false_kill_rate')
        tpr = cb.get('neg_hit_rate')

        # 「强制 100% 命中这一本」的最宽阈值：取反例极值与正例分布的最近分界点。
        # 方向由反例相对正例的中位数决定（与 discrimination.py 的方向判定一致）。
        thr, cost, direction = None, None, None
        if pos_vals and neg_vals:
            import statistics as st
            if st.median(neg_vals) < st.median(pos_vals):
                direction = 'neg_lower'
                # 反例全部 < thr <= 正例全部  →  thr 取 max(neg) 与 min(pos) 之间
                if max(neg_vals) < min(pos_vals):
                    thr = (max(neg_vals) + min(pos_vals)) / 2
                    cost = 0.0
                else:
                    # 有重叠：需要 thr 略高于 max(neg)，代价是吃掉部分正例
                    thr = max(neg_vals)
                    cost = sum(1 for v in pos_vals if v <= thr) / len(pos_vals)
            else:
                direction = 'neg_higher'
                if min(neg_vals) > max(pos_vals):
                    thr = (min(neg_vals) + max(pos_vals)) / 2
                    cost = 0.0
                else:
                    thr = min(neg_vals)
                    cost = sum(1 for v in pos_vals if v >= thr) / len(pos_vals)
        rng = g.get('range') or [g.get('min'), g.get('max')]
        rng_s = f"[{rng[0]},{rng[1]}]"
        thr_s = ('不可行（分布重叠）' if thr is None else f"{thr:.3g} ({direction})")
        cost_s = '-' if cost is None else f"{cost:.1%}"
        print(f"{gid:<7}{key:<24}{rng_s:<18}{_s(fpr):>7}{_s(tpr):>7}{thr_s:<22}{cost_s:>10}")
        out.append({'gate_id': gid, 'metric': key, 'current_range': rng,
                    'pos_false_kill_rate': fpr, 'neg_hit_rate': tpr,
                    'direction': direction, 'threshold_for_100pct_hit': thr,
                    'pos_false_kill_rate_at_that_threshold': cost})

    # 结论
    print()
    achievable = [o for o in out if o['pos_false_kill_rate_at_that_threshold'] is not None
                  and o['pos_false_kill_rate_at_that_threshold'] <= 0.10]
    cheap = [o for o in out if o['pos_false_kill_rate_at_that_threshold'] is not None
             and o['pos_false_kill_rate_at_that_threshold'] <= 0.30]
    zero_cost = [o for o in out if o['pos_false_kill_rate_at_that_threshold'] == 0.0]
    print(f'能 100% 命中这份拒稿稿、且签约样本误杀 ≤10% 的闸门：'
          f'{[o["gate_id"] for o in achievable] or "无"}')
    print(f'能 100% 命中、但签约样本误杀 ≤30% 的闸门：'
          f'{[o["gate_id"] for o in cheap] or "无"}')
    print(f'能 100% 命中且完全不误杀签约样本的闸门：'
          f'{[o["gate_id"] for o in zero_cost] or "无"}')
    print()
    print('读法：反例只有 1 本时，任何闸门都能靠「阈值收到刚好卡住这 9 章」做到 100% 命中；')
    print('上表第二列「该阈值误杀」就是代价。误杀率越高，说明这条闸门是在背样本而不是在测东西——')
    print('它对下一个样本没有任何预测力，也不能算作闸门的改进。')
    return {'platform': platform, 'rows': out,
            'achievable_under_10pct': [o['gate_id'] for o in achievable],
            'zero_cost': [o['gate_id'] for o in zero_cost]}


def _s(v):
    return '-' if v is None else f'{v:.3f}'


def selftest():
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    report, _ = load_report('qimao')
    check(report is not None, 'qimao 报告不存在')
    if report:
        res = forensics('qimao')
        check(res['platform'] == 'qimao', 'forensics 返回的平台不对')
        check(len(res['rows']) > 0, '没有输出任何闸门行')
        for r in res['rows']:
            check(r['pos_false_kill_rate'] is None or 0.0 <= r['pos_false_kill_rate'] <= 1.0,
                  f"{r['gate_id']} 误杀率越界")
            check(r['neg_hit_rate'] is None or 0.0 <= r['neg_hit_rate'] <= 1.0,
                  f"{r['gate_id']} 命中率越界")
    if ok:
        print('SELFTEST PASS：闸门取证输出可复算，比例在合法域内')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=['qimao', 'fanqie', 'zongheng'])
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.platform:
        print('需要 --platform 或 --selftest', file=sys.stderr)
        return 2
    forensics(a.platform)
    return 0          # 2026-11-07 修：原实现直接 return dict → sys.exit(dict) 恒非 0


if __name__ == '__main__':
    sys.exit(main())
