#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_ladder_audit.py — 把密度闸门送进项目**自己的**判别力阶梯

## 为什么（2026-11-12 对抗评审 M4）

项目有 `discrimination.py`，定义了四级阶梯：

    NOT_COMPUTABLE_NO_SAMPLES → UNVERIFIED_INSUFFICIENT_INDEPENDENCE
    → NO_SEPARATION → SAMPLES_PASSED_PENDING_LEDGER

但 `density_gate.py` **从来没走这套阶梯**：

    grep -rn "density_gate" discrimination.py goals_registry.py
    → 无结果

闸门自己另立了「留一书 / 留一题材 / 嵌套」三关。
结果：一个指标算不算「可用」，取决于你问哪个文件。

## 本工具做什么

把闸门依赖的两个指标（`emo_d`、`dlg`）当作普通探针，
用 `discrimination.py` 自己的门槛跑一遍，看项目自己的体系给什么判定。

## 已知的预期结果（跑之前就知道，所以这不是「找结论」）

`discrimination.py` 的操作点是 **TPR ≥ 80% 且 FPR 的 95% 上界 ≤ 25%**。
emo_d 的最好 J 点是 TPR 0.807 / FPR 0.254，FPR 上界 **0.378**。
→ **必然是 `NO_SEPARATION`。**

即：**项目自己的认证体系会拒绝这个闸门的主指标。**
本工具的作用是把这个事实**变成可复跑的输出**，而不是靠读代码推断。

用法：
    python gate_ladder_audit.py
    python gate_ladder_audit.py --json out.json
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


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_gla_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def audit_metric(pos, neg, name, disc):
    """用 discrimination.py 自己的函数与门槛判一个指标。"""
    auc = disc.mann_whitney_auc(pos, neg)
    sweep = disc.threshold_sweep(pos, neg)
    strict = sweep.get('strict_point') or {}
    fpr_metric = (strict.get('fpr_upper95') if disc.FPR_UPPER_BOUND_MODE
                  else strict.get('fpr'))

    sep_ok = (auc is not None
              and max(auc, 1 - auc) >= disc.AUC_BAR
              and fpr_metric is not None
              and fpr_metric <= disc.FPR_BAR)
    verdict = 'SAMPLES_PASSED_PENDING_LEDGER' if sep_ok else 'NO_SEPARATION'
    return {
        'metric': name,
        'auc': round(auc, 4) if auc is not None else None,
        'auc_bar': disc.AUC_BAR,
        'best_j': sweep.get('best_j'),
        'strict_point': strict,
        'fpr_bar': disc.FPR_BAR,
        'fpr_upper_bound_mode': bool(disc.FPR_UPPER_BOUND_MODE),
        'verdict_by_project_ladder': verdict,
        'why': ('分离达标且操作点满足 TPR/FPR 门槛'
                if sep_ok else
                f'操作点不过门槛：FPR 95% 上界 {fpr_metric} > {disc.FPR_BAR}'
                if fpr_metric is not None else '无法计算操作点'),
    }


def run():
    disc = _load('discrimination')
    d = json.load(io.open(os.path.join(DATA, 'density-gate-pairing.json'),
                          encoding='utf-8'))
    rows = d['per_book']
    pos_emo = [r['emo_d'] for r in rows if r['label'] == 1]
    neg_emo = [r['emo_d'] for r in rows if r['label'] == 0]
    pos_dlg = [r['dlg'] for r in rows if r['label'] == 1]
    neg_dlg = [r['dlg'] for r in rows if r['label'] == 0]

    out = {
        'date': '2026-11-12',
        'n_signed': len(pos_emo),
        'n_unsigned': len(neg_emo),
        'note': ('把闸门依赖的两个指标当成普通探针，'
                 '送进 discrimination.py **自己的** 门槛。'
                 '这不是另建标准，是检查闸门有没有过项目已有的准入。'),
        'metrics': [
            audit_metric(pos_emo, neg_emo, 'emo_d（闸门主指标）', disc),
            audit_metric(pos_dlg, neg_dlg, 'dlg（闸门次指标）', disc),
        ],
        'governance_gap': {
            'density_gate_in_discrimination': False,
            'detail': ('grep -rn "density_gate" discrimination.py goals_registry.py '
                       '→ 无结果。闸门未接入项目的判别力阶梯，'
                       '也未进 goals-registry 的受管名称。'),
            'consequence': ('一个未过项目自己准入阶梯的指标，'
                            '被写成了「G1/G3 已达成」。'
                            'goals_registry 的机器守卫拦不住这类表述——'
                            '因为受管名称里没有 emo_d/dlg。'),
        },
    }
    out['any_metric_passed'] = any(
        m['verdict_by_project_ladder'] == 'SAMPLES_PASSED_PENDING_LEDGER'
        for m in out['metrics'])
    out['conclusion'] = (
        '项目自己的阶梯**接受**至少一个指标' if out['any_metric_passed']
        else '项目自己的阶梯**拒绝**闸门的全部指标')
    return out


def render(rep):
    print(f"样本：{rep['n_signed']} 签 / {rep['n_unsigned']} 未签\n")
    for m in rep['metrics']:
        print(f"=== {m['metric']}")
        print(f"  AUC {m['auc']}  (门槛 ≥ {m['auc_bar']})")
        st = m.get('strict_point') or {}
        print(f"  操作点：阈值 {st.get('threshold')}  "
              f"TPR {st.get('tpr')}  FPR {st.get('fpr')}  "
              f"FPR 95%上界 {st.get('fpr_upper95')}")
        print(f"  FPR 门槛 {m['fpr_bar']}（用 95% 上界：{m['fpr_upper_bound_mode']}）")
        print(f"  **判定：{m['verdict_by_project_ladder']}**")
        print(f"  {m['why']}\n")
    g = rep['governance_gap']
    print('治理缺口：')
    print(f"  闸门接入 discrimination.py：{g['density_gate_in_discrimination']}")
    print(f"  {g['detail']}")
    print(f"  后果：{g['consequence']}\n")
    print(f"**{rep['conclusion']}**")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'gate-ladder-audit.json'))
    a = ap.parse_args()
    rep = run()
    render(rep)
    with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
