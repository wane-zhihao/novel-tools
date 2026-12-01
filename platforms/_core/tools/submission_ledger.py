#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""submission_ledger.py — 把「投稿前快照」与「真实投稿结果」对上，算校准曲线

## 这是 G4 的唯一出路（2026-11-11）

G4 = 「Novel Tools 产出的稿子有**不低于 9 成把握签约**」。
这条只能靠**真实投稿结果**证明，而且需要**投稿前就留档工具的判断**。

现在的状况：
  * `data/submission-outcomes.json` 有 2 条真实投稿，**全是拒稿**；
  * 但**没有投稿前的工具判断** → 无法把「工具说的」和「实际发生的」对上；
  * 所以现在**任何「9 成」都是估算，不是证据**。

本工具把两边接上：
  1. 读 `data/submission-snapshots/*.json`（投稿前留档）
  2. 读 `data/submission-outcomes.json`（真实结果）
  3. 按稿件指纹 + 书名匹配
  4. 按闸门分组算**实际签约率** = 校准曲线

## 校准曲线怎么读

```
组    样本   实际签约率
A     n₁     r₁
B     n₂     r₂
C     n₃     r₃     ← 《顶职》在这组，实测 1/16 = 6%
E     n₄     r₄     ← E 组 67%（旧批次），不表示合格
```

**校准曲线 = 工具说的组 ↔ 实际签约率。**
如果「工具说异常」的那组实际签约率明显低于「工具说在范围内」的那组，
且样本量够，这条判断才**有证据支持**。

## 硬约束（不能因为想凑结论而放松）

1. **样本量 < 10 的组不报率**，只报「样本不足」。
2. **每条结论都要标 n**。不许只给百分比。
3. **负类样本为主时**（现在 2 条拒稿、0 条签约），
   只能算「工具在这 2 本上说了什么」，**不能算校准曲线**。
4. **不预测未发生的投稿**：本工具只统计已有结果。

输出：data/submission-calibration.json
"""
import argparse
import glob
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
SNAP_DIR = os.path.join(DATA, 'submission-snapshots')
OUTCOMES = os.path.join(DATA, 'submission-outcomes.json')

MIN_N_FOR_RATE = 10


def load_snapshots():
    out = []
    for f in sorted(glob.glob(os.path.join(SNAP_DIR, '*.json'))):
        try:
            d = json.load(io.open(f, encoding='utf-8'))
        except (OSError, ValueError):
            continue
        d['_file'] = os.path.basename(f)
        out.append(d)
    return out


def load_outcomes():
    if not os.path.isfile(OUTCOMES):
        return []
    try:
        d = json.load(io.open(OUTCOMES, encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return d.get('outcomes', [])


def match(snapshots, outcomes):
    """把快照与结果对上。

    匹配键：**稿件指纹**优先（最硬），退而用书名（模糊）。
    指纹只存在于快照里，outcome 那边没有 → 所以第一轮只能靠书名，
    但要在报告里标出「匹配依据」，让读者知道这条配对有多可靠。
    """
    pairs = []
    unmatched_snapshots = []
    used = set()
    for o in outcomes:
        work = (o.get('work') or '').strip()
        if work.startswith('（'):          # 语料批次，不是单本投稿
            continue
        cands = [s for s in snapshots
                 if s.get('title') == work
                 or os.path.basename(os.path.normpath(s.get('book_path', ''))) == work]
        if not cands:
            pairs.append({'outcome_id': o.get('id'), 'work': work,
                          'result': o.get('result'),
                          'platform': o.get('platform'),
                          'snapshot_id': None, 'snapshot_file': None,
                          'match_basis': 'NONE',
                          'note': '没有对应的投稿前快照'})
            continue
        s = cands[0]
        used.add(s['_file'])
        # **时间序检查**（2026-11-11 验证 SEM-02）：
        # 快照必须是**投稿之前**建的，否则它是事后回填，不能当预测用。
        # 实际案例：《顶职》结果日期 2026-10-28，快照却建于 2026-11-11。
        created = (s.get('created_at') or '')[:10]
        odate = str(o.get('date') or '')
        import re as _re
        m = _re.match(r'(\d{4}-\d{2}-\d{2})', odate)
        outcome_day = m.group(1) if m else None
        after_outcome = None
        if created and outcome_day:
            after_outcome = created >= outcome_day
        g = (s.get('tool_output') or {}).get('density_gate') or {}
        pairs.append({
            'outcome_id': o.get('id'),
            'work': work,
            'platform': o.get('platform'),
            'date': o.get('date'),
            'result': o.get('result'),
            'editor_reason_verbatim': o.get('editor_reason_verbatim'),
            'snapshot_id': s.get('snapshot_id'),
            'snapshot_file': s['_file'],
            'match_basis': 'TITLE',
            'tool_group': g.get('group'),
            'tool_reason': g.get('reason'),
            'tool_density': g.get('density'),
            'tool_bounds': g.get('bounds'),
            'flagged_chapters': [c['file'] for c in (g.get('flagged_chapters') or [])],
            'book_sha256': (s.get('fingerprint') or {}).get('book_sha256'),
            'snapshot_created_at': created or None,
            'outcome_date': outcome_day,
            'snapshot_created_after_outcome': after_outcome,
        })
    for s in snapshots:
        if s['_file'] not in used:
            unmatched_snapshots.append({
                'snapshot_id': s.get('snapshot_id'),
                'title': s.get('title'),
                'platform': s.get('platform'),
                'tool_group': ((s.get('tool_output') or {}).get('density_gate') or {}).get('group'),
                'note': '尚无对应的真实投稿结果',
            })
    return pairs, unmatched_snapshots


def calibration(pairs, n_signed_global=None):
    """按闸门分组算实际签约率。**样本量不足的组不报率。**

    2026-11-11 验证 SEM-03：旧实现里，如果某个组 **n≥10 但 signed=0**，
    会打印 `→ 0%`——那个 0% 不是「实测签约率」，是「这批里没有签约样本」。
    现在：全局签约结果为 0 时，**所有组强制 `signed_rate=None`**。
    """
    from collections import defaultdict
    g = defaultdict(lambda: {'n': 0, 'signed': 0, 'rejected': 0, 'other': 0})
    for p in pairs:
        if not p.get('tool_group'):
            continue
        grp = p['tool_group']
        g[grp]['n'] += 1
        r = p.get('result')
        if r == 'signed':
            g[grp]['signed'] += 1
        elif r == 'rejected':
            g[grp]['rejected'] += 1
        else:
            g[grp]['other'] += 1
    out = {}
    for k, v in sorted(g.items()):
        rec = dict(v)
        no_positives = (n_signed_global == 0)
        rec['signed_rate'] = (None if (no_positives or v['n'] < MIN_N_FOR_RATE)
                              else round(v['signed'] / v['n'], 4))
        if no_positives:
            rec['signed_rate_note'] = '全局无签约结果 → 无法计算签约率'
        elif v['n'] < MIN_N_FOR_RATE:
            rec['signed_rate_note'] = f'样本不足（n={v["n"]} < {MIN_N_FOR_RATE}），不报率'
        else:
            rec['signed_rate_note'] = None
        out[k] = rec
    return out


def run():
    snapshots = load_snapshots()
    outcomes = load_outcomes()
    pairs, unmatched = match(snapshots, outcomes)

    # 只统计**配对成功**的条目（有快照 = 有工具判断可比）
    paired = [p for p in pairs if p.get('snapshot_id')]
    n_signed = sum(1 for p in paired if p.get('result') == 'signed')
    n_rejected = sum(1 for p in paired if p.get('result') == 'rejected')
    n_matched = len(paired)

    cal = calibration(pairs, n_signed_global=n_signed)

    # 能不能算校准曲线？
    #
    # 2026-11-11 验证 SEM-07：旧实现只看「账本里有几条签约」，
    # 不看「其中几条有投稿前快照」。实测：10 条 signed 但 0 条匹配，
    # 旧代码仍判 COMPUTABLE——那算出来的「校准曲线」是空的。
    if n_matched == 0:
        verdict = ('NO_MATCHED_PAIRS',
                   '账本里有结果，但**没有一条能对上投稿前快照** → '
                   '没有工具判断可比，无法算校准曲线。'
                   '投稿前必须跑 submission_snapshot.py。')
    elif n_signed == 0:
        verdict = ('NO_POSITIVE_OUTCOMES',
                   f'配对成功的 {n_matched} 条里，没有一条是真实**签约** → '
                   '无法算校准曲线。现在只能报告「工具在这几条拒稿上说了什么」，'
                   '不能说工具有预测力。')
    elif n_signed + n_rejected < MIN_N_FOR_RATE:
        verdict = ('INSUFFICIENT_OUTCOMES',
                   f'配对成功的真实投稿结果只有 {n_signed + n_rejected} 条 '
                   f'（< {MIN_N_FOR_RATE}），不足以算校准曲线。')
    else:
        verdict = ('COMPUTABLE',
                   f'有 {n_signed} 条签约 + {n_rejected} 条拒稿（均配对成功），'
                   '可以算校准曲线。')

    return {
        'date': '2026-11-11',
        'n_snapshots': len(snapshots),
        'n_outcomes': len(outcomes),
        'n_matched_pairs': n_matched,
        'n_signed_outcomes': n_signed,
        'n_rejected_outcomes': n_rejected,
        'pairs': pairs,
        'unmatched_snapshots': unmatched,
        'calibration_by_group': cal,
        'verdict': {'status': verdict[0], 'note': verdict[1]},
        'hard_limits': [
            '校准样本量 < 10 的组不报率，只报「样本不足」。',
            '匹配依据写在每条配对的 match_basis 里（目前只有 TITLE，'
            '因为 outcome 那边没有记录稿件指纹）。',
            '本工具只统计已有结果，不预测未发生的投稿。',
            '闸门语义是 signed vs unsigned，不是 signed vs rejected。',
        ],
        'next_step': ('投稿时必须用 `submission_snapshot.py` 留档，'
                      '结果回来后用本工具对上。≥30 次投稿、混合题材与编辑后，'
                      '才有资格谈「9 成」。'),
    }


def render(rep):
    print(f"投稿前快照 {rep['n_snapshots']} 份；账本结果 {rep['n_outcomes']} 条；"
          f"配对成功 {rep['n_matched_pairs']} 条")
    print(f"其中真实签约 {rep['n_signed_outcomes']} 条 / 拒稿 {rep['n_rejected_outcomes']} 条")
    print()
    if rep['pairs']:
        print('配对明细：')
        for p in rep['pairs']:
            # 匹配成功的判据是 snapshot_id（配对成功的条目有它）
            if p.get('snapshot_id'):
                plat = p.get('platform') or ''
                grp = p.get('tool_group')
                # 2026-11-12：非纵横平台的组别来自跨平台套用，不可当结论
                grp_note = (f'{grp}**（跨平台未校准）**'
                            if plat and plat != 'zongheng' and grp else grp)
                print(f"  {p['work'][:20]:<22} {plat:<9} "
                      f"{p.get('result',''):<10} 工具判 {grp_note}  "
                      f"异常章 {len(p.get('flagged_chapters') or [])} 章  "
                      f"匹配依据 {p.get('match_basis')}")
                if p.get('tool_reason'):
                    print(f"      {p['tool_reason']}")
                if p.get('editor_reason_verbatim'):
                    print(f"      编辑原话：{p['editor_reason_verbatim']}")
                if p.get('snapshot_created_after_outcome'):
                    print('      ⚠ **快照晚于结果日期**——这是事后回填，'
                          '不能当「投稿前预测」用')
                elif p.get('snapshot_created_at') is None:
                    print('      ⚠ 快照无 created_at——**无法证明是投稿前留档**')
            else:
                print(f"  {p['work'][:20]:<22} {p.get('result',''):<10} "
                      f"**无投稿前快照** — {p.get('note')}")
        print()
    if rep['unmatched_snapshots']:
        print('尚无结果的快照：')
        for s in rep['unmatched_snapshots']:
            print(f"  {s['snapshot_id'][:36]:<38} 工具判 {s.get('tool_group')}")
        print()
    print('分组实际签约率：')
    for g, v in rep['calibration_by_group'].items():
        rate = (f"{v['signed_rate']*100:.0f}%" if v['signed_rate'] is not None
                else v['signed_rate_note'])
        print(f"  {g}  n={v['n']}  签约 {v['signed']}  拒稿 {v['rejected']}  "
              f"其他 {v['other']}  → {rate}")
    print()
    print(f"判定：**{rep['verdict']['status']}**")
    print(f"  {rep['verdict']['note']}")
    print()
    print('硬约束：')
    for h in rep['hard_limits']:
        print(f'  · {h}')


def main():
    ap = argparse.ArgumentParser(
        description='投稿台账与校准报告（默认只打印，不写盘）')
    ap.add_argument('--json', default=None,
                    help='把报告写到指定路径；省略则只打印（默认行为）')
    ap.add_argument('--write-default', action='store_true',
                    help='写到 data/submission-calibration.json'
                         '（**会破坏 integrity 自证**，仅在人工确认后使用）')
    a = ap.parse_args()
    rep = run()
    render(rep)

    # **默认不写盘**（2026-11-29 修）。
    #
    # 旧实现无条件写 `data/submission-calibration.json`，而
    # `recalibrate.py` 把该文件列为**受完整性保护**的文件。
    # 于是「跑一次台账工具」就会让 integrity 检查失败：
    #
    #     [✗] 8) integrity（与已登记清单比对） — rc=1
    #         变化 ['platforms/_core/data/submission-calibration.json']
    #
    # 两个工具对同一个文件的所有权认知冲突：一个说要保护，一个说随便写。
    # 实测：我在抽验工具时跑了一次 `submission_ledger.py`，
    # 立刻把 integrity 弄红了。
    #
    # 现在：默认只打印（报告本身是给人看的，不落盘也能用）；
    # 要写盘必须显式给 `--json <路径>` 或 `--write-default`。
    out = a.json
    if out is None and a.write_default:
        out = os.path.join(DATA, 'submission-calibration.json')
    if out:
        with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {out}')
        # **提示要跟着机制走**（2026-11-29 修）：`recalibrate.is_generated()`
        # 已把 `submission-calibration.json` 识别为「工具产物」，
        # 写它不再让 integrity 变红，因此不需要再重建基线。
        # 旧提示说「写后需跑 --snapshot-integrity」是错的，会让人做无用功。
        print('  （该文件属工具产物，写它不影响 integrity 自证）')
    else:
        print('\n（未写盘；需要落盘请给 --json <路径> 或 --write-default）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
