#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""calibrate.py — 用正例样本校准文风区间，并检验闸门区分力
用法: python calibrate.py --platform <平台目录> [--neg <反例文件>...]
输出: <platform>/harness/calibration-report.json + 控制台报告
"""
import json, os, sys, glob, argparse, importlib.util, statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
METRICS = ['paragraphs_per_1000', 'sent_len_median', 'sent_len_p90', 'dialog_ratio',
           'de_per_1000', 'long_sent_ratio', 'short_para_ratio', 'c_short_chain_max',
           'sent_len_cv', 'classical_per_1000',
           # clarity_org_probe 的组织层指标——2026-10-25 补。
           # 缺这几项时，G8/G9/G9-b 的区间无法从语料反推，只能手填。
           'causal_per_1000', 'narration_action_density', 'question_per_1000',
           'action_chain_max']


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sp = _load('style_probe')
cp = _load('clarity_probe')
op = _load('clarity_org_probe')


def collect(path):
    s = sp.probe(path)
    c = cp.probe(path)
    o = op.probe(path)
    m = dict(s)
    for k, v in c.items():
        if k in ('file', 'visible', 'paras'):
            continue
        m['c_' + k] = v
    # clarity_org 的指标名与 METRICS 一致，直接并入（不加前缀）
    for k in ('causal_per_1000', 'narration_action_density', 'question_per_1000',
              'action_chain_max', 'number_per_1000', 'multi_actor_sent_ratio'):
        if k in o:
            m[k] = o[k]
    m['paragraphs_per_1000'] = round(1000 / s['para_len_mean'], 1) if s['para_len_mean'] else 0
    return m


def pct(vals, q):
    if not vals:
        return None
    v = sorted(vals)
    i = min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))
    return v[i]


def judge_gate_verdict(g, pos, neg):
    """单一闸门的区分力判定（纯函数，供 main 与回归测试共用）。

    2026-11-07 修复方向反转：`catches_all_negatives=True` 表示「反例全部落在区间外
    （= 被抓到）」。旧实现写 `rate>=0.8 and not neg_ok → GOOD`，即"漏掉反例才 GOOD"，
    与同行的 `catches_negative` 打印自相矛盾。
    """
    k = g['metric']
    lo, hi = (g['range'][0], g['range'][1]) if 'range' in g else (g.get('min'), g.get('max'))

    def outside(m):
        x = m.get(k)
        if x is None:
            return None
        return (lo is not None and x < lo) or (hi is not None and x > hi)

    judged_pos = [m for m in pos if outside(m) is not None]
    if not judged_pos:
        return 'NO_SAMPLES'
    rate = round(sum(1 for m in judged_pos if not outside(m)) / len(judged_pos), 3)
    judged_neg = [m for m in neg if outside(m) is not None]
    if not judged_neg:
        return 'NO_NEGATIVE_SAMPLES'
    catches_all_negatives = all(outside(m) for m in judged_neg)
    if rate < 0.8:
        return 'TOO_STRICT'
    return 'GOOD' if catches_all_negatives else 'NO_DISCRIMINATION'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', required=True)
    ap.add_argument('--group-by', action='store_true',
                    help='按 corpus/positive_<组>/ 的子目录名分组输出（纵横按题材分组用）')
    ap.add_argument('--neg', nargs='*', default=[])
    a = ap.parse_args()

    # positive* 必须带通配：语料按题材分目录（positive 爽文 / positive_niandai 年代），
    # 只写 'positive' 会漏掉一半样本（2026-10-24 修）
    pos_files = sorted(glob.glob(os.path.join(a.platform, 'corpus', 'positive*', '**', '*.md'), recursive=True))
    if not pos_files:
        print('没有正例样本', file=sys.stderr)
        return 2
    pos = [collect(f) for f in pos_files]
    neg = [collect(f) for f in a.neg] if a.neg else []

    gates_path = os.path.join(a.platform, 'harness', 'gates.json')
    with open(gates_path, encoding='utf-8') as f:
        gates = json.load(f)['gates']

    print(f'正例 {len(pos)} 章 / 反例 {len(neg)} 章\n')
    print(f'{"指标":<22}{"正例 5%":>9}{"正例 中位":>10}{"正例 95%":>9}{"正例 min":>9}{"正例 max":>9}{"反例":>10}')
    print('-' * 88)
    report = {'positive_count': len(pos), 'negative_count': len(neg), 'metrics': {}}
    for k in METRICS:
        v = [m[k] for m in pos if k in m and m[k] is not None]
        if not v:
            continue
        row = {
            'p05': round(pct(v, 0.05), 2), 'median': round(st.median(v), 2),
            'p95': round(pct(v, 0.95), 2), 'min': round(min(v), 2), 'max': round(max(v), 2),
            'mean': round(st.mean(v), 2), 'stdev': round(st.pstdev(v), 2) if len(v) > 1 else 0,
        }
        if neg:
            nv = [m[k] for m in neg if k in m]
            row['negative'] = [round(x, 2) for x in nv]
        report['metrics'][k] = row
        negstr = ','.join(str(x) for x in row.get('negative', [])) or '-'
        print(f'{k:<22}{row["p05"]:>9}{row["median"]:>10}{row["p95"]:>9}{row["min"]:>9}{row["max"]:>9}{negstr:>10}')

    # 区分力检验：现有闸门能否放过正例
    print('\n=== 区分力检验：现有闸门对正例的通过率 ===')
    disc = []
    for g in gates:
        k = g['metric']
        if k not in report['metrics']:
            continue
        lo, hi = (g['range'][0], g['range'][1]) if 'range' in g else (g.get('min'), g.get('max'))
        fail = 0
        for m in pos:
            x = m.get(k)
            if x is None:
                continue
            if (lo is not None and x < lo) or (hi is not None and x > hi):
                fail += 1
        rate = round((len(pos) - fail) / len(pos), 3)
        has_neg = bool(neg)
        catches_negative = True
        for m in neg:
            x = m.get(k)
            if x is None:
                continue
            if not ((lo is not None and x < lo) or (hi is not None and x > hi)):
                catches_negative = False
        verdict = judge_gate_verdict(g, pos, neg)      # 2026-11-07：方向反转已修，见纯函数
        entry = {'id': g['id'], 'metric': k, 'current': [lo, hi], 'positive_pass_rate': rate}
        if has_neg:
            entry['catches_negative'] = catches_negative
        else:
            entry['catches_negative'] = None
            entry['note'] = 'no negative samples; discrimination cannot be assessed'
        entry['verdict'] = verdict
        disc.append(entry)
        print(f'  {g["id"]:<7}{k:<22}当前 [{lo},{hi}]  正例通过 {rate:.0%}  '
              f'抓到反例 {catches_negative if has_neg else "n/a"}  → {verdict}')

    # 建议区间：正例 5%–95% 分位
    print('\n=== 建议区间（正例 5%–95% 分位）===')
    suggest = {}
    for k in ('paragraphs_per_1000', 'sent_len_median', 'dialog_ratio', 'de_per_1000'):
        if k in report['metrics']:
            r = report['metrics'][k]
            suggest[k] = [r['p05'], r['p95']]
            print(f'  {k:<22}[{r["p05"]}, {r["p95"]}]')

    if neg:
        report['discrimination'] = disc
    else:
        # 零负例：不给区分力结论，避免把「正例全通过」误读为「闸门有效」。
        report['discrimination'] = None
        report['discrimination_status'] = 'no_negative_samples'
        report['discrimination_note'] = (
            'No negative samples were supplied. positive_pass_rate only describes how the '
            'current range responds to the positive corpus; it is not evidence of '
            'discrimination, quality, or platform outcome.'
        )
    report['suggested_ranges'] = suggest
    out = os.path.join(a.platform, 'harness', 'calibration-report.json')
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f'\n报告已写入 {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
