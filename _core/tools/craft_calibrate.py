#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_calibrate.py — 把多路独立盲判合并成判据的稳定性与精度报告

为什么要这个工具（2026-11-10）：
  17 条判据里 11 条机器判不了。对这种判据，「精度」无从算起，
  唯一能测的是**判断是否可复现**：同一份判据、同一份稿子，
  独立再判一遍，两次命中的重合度是多少。

  重合度低说明这条判据本身没定义好（不同人看到不同的东西），
  这时把它当改稿依据，改出来的只是审稿人的偏好。

输入（都是 JSON）：
  --blind runs…  一次或多次独立盲判的结果，每次是
                 [{"lane":…, "findings":[{criterion_id, chapter, line, quote, severity, diagnosis}]}]
  --mechanical   机械探测器结果（craft_review.py --json 的输出）
  --verdicts     机械命中的仲裁结果（每条 true_hit / false_positive）

输出：
  craft-review-calibration.json，含每条判据的
    kind            mechanical / manual
    precision       仅 mechanical
    jaccard         仅 manual（多次盲判之间）
    status          USABLE / PARTIAL / RETIRED
  status 规则（写死，不随数据挪）：
    机械：precision ≥ 0.70 → USABLE；0.50–0.70 → PARTIAL；< 0.50 → RETIRED
    人工：jaccard ≥ 0.60 → USABLE；0.30–0.60 → PARTIAL；< 0.30 → RETIRED

用法:
  python craft_calibrate.py --blind a.json b.json --mechanical m.json --verdicts v.json
  python craft_calibrate.py --selftest
"""
import argparse
import io
import json
import os
import re
import sys
from collections import defaultdict

try:
    '⚠·—≥≤→'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
CRITERIA = os.path.join(DATA, 'craft-criteria.json')
OUT = os.path.join(DATA, 'craft-review-calibration.json')

P_BAR_PASS = 0.70
P_BAR_FAIL = 0.50
J_BAR_PASS = 0.60
J_BAR_FAIL = 0.30

CHAPTER_RE = re.compile(r'(第\d{3}章)')


def norm_chapter(value):
    """把「第008章_少一只耳朵.md」和「第008章」统一成「第008章」。"""
    m = CHAPTER_RE.search(value or '')
    return m.group(1) if m else (value or '').strip()


def norm_quote(quote):
    """比对键：去掉标点空白，只留字。"""
    return re.sub(r'[\s，。！？、“”「」：；…—\-]', '', quote or '')


def finding_key(f):
    return (f['criterion_id'], norm_chapter(f.get('chapter')), norm_quote(f.get('quote')))


def flatten_blind(doc):
    """盲判结果可能是 [{lane, findings}] 也可能是单独一个 lane 的对象。"""
    if isinstance(doc, dict):
        doc = [doc]
    out = []
    for lane in doc:
        out.extend(lane.get('findings') or [])
    return out


def jaccard(keys_a, keys_b):
    a, b = set(keys_a), set(keys_b)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def manual_status(jac):
    if jac is None:
        return 'UNRUN'
    if jac >= J_BAR_PASS:
        return 'USABLE'
    if jac >= J_BAR_FAIL:
        return 'PARTIAL'
    return 'RETIRED'


def mechanical_status(p):
    if p is None:
        return 'UNRUN'
    if p >= P_BAR_PASS:
        return 'USABLE'
    if p >= P_BAR_FAIL:
        return 'PARTIAL'
    return 'RETIRED'


def build(criteria_path=CRITERIA, blind_runs=None, mechanical=None, verdicts=None):
    with io.open(criteria_path, encoding='utf-8') as f:
        doc = json.load(f)

    per_crit = {}
    for c in doc['criteria']:
        per_crit[c['id']] = {
            'id': c['id'], 'name': c['name'], 'layer': c['layer'],
            'mechanizable': c['mechanizable'],
            'kind': 'mechanical' if c['mechanizable'] == 'yes' else 'manual',
            'blind_hits': [], 'precision': None, 'jaccard': None,
            'status': 'UNRUN', 'notes': [],
        }

    # ---- 人工判据：多次盲判之间的 Jaccard ----
    runs = []
    for path in (blind_runs or []):
        with io.open(path, encoding='utf-8') as f:
            runs.append(flatten_blind(json.load(f)))

    if runs:
        keys_per_run = [set(finding_key(f) for f in run) for run in runs]
        for cid, entry in per_crit.items():
            if entry['kind'] != 'manual':
                continue
            hits = [len([k for k in ks if k[0] == cid]) for ks in keys_per_run]
            entry['blind_hits'] = hits
            if len(keys_per_run) >= 2:
                jacs = []
                for i in range(len(keys_per_run)):
                    for j in range(i + 1, len(keys_per_run)):
                        a = {k for k in keys_per_run[i] if k[0] == cid}
                        b = {k for k in keys_per_run[j] if k[0] == cid}
                        jacs.append(jaccard(a, b))
                entry['jaccard'] = round(sum(jacs) / len(jacs), 4)
            entry['status'] = manual_status(entry['jaccard'])
            if entry['jaccard'] is not None and entry['status'] == 'RETIRED':
                entry['notes'].append(
                    '两次独立盲判几乎不重合：这条判据对不同审稿人指向不同句子，'
                    '边界没定义清楚，不得作为改稿依据。')

    # ---- 机械判据：仲裁后的 precision ----
    if mechanical and verdicts:
        with io.open(mechanical, encoding='utf-8') as f:
            mech = json.load(f)
        with io.open(verdicts, encoding='utf-8') as f:
            verd = json.load(f)

        vmap = {}
        for v in (verd.get('verdicts') or []):
            key = (v.get('criterion_id'), norm_chapter(v.get('chapter')),
                   norm_quote(v.get('quote')))
            vmap[key] = v.get('verdict')

        counts = defaultdict(lambda: {'hit': 0, 'false': 0, 'unknown': 0})
        for f in mech.get('findings') or []:
            cid = f.get('criterion')
            if cid not in per_crit or per_crit[cid]['kind'] != 'mechanical':
                continue
            key = (cid, norm_chapter(f.get('chapter')), norm_quote(f.get('sentence')))
            verdict = vmap.get(key)
            if verdict == 'true_hit':
                counts[cid]['hit'] += 1
            elif verdict == 'false_positive':
                counts[cid]['false'] += 1
            else:
                counts[cid]['unknown'] += 1

        for cid, entry in per_crit.items():
            if entry['kind'] != 'mechanical':
                continue
            n = counts[cid]
            judged = n['hit'] + n['false']
            entry['blind_hits'] = [n['hit'] + n['false']]
            if judged:
                entry['precision'] = round(n['hit'] / judged, 4)
                entry['mechanical_counts'] = dict(n)
            entry['status'] = mechanical_status(entry['precision'])
            if n['unknown']:
                entry['notes'].append(
                    f"{n['unknown']} 条命中未获仲裁，未计入 precision。")

    retirable = [e['id'] for e in per_crit.values()
                 if e['status'] in ('USABLE', 'PARTIAL')]
    dead = [e['id'] for e in per_crit.values() if e['status'] == 'RETIRED']
    unrun = [e['id'] for e in per_crit.values() if e['status'] == 'UNRUN']

    return {
        'criteria_file': os.path.abspath(criteria_path),
        'blind_runs': [os.path.abspath(p) for p in (blind_runs or [])],
        'thresholds': {
            'precision': {'pass': P_BAR_PASS, 'fail': P_BAR_FAIL},
            'jaccard': {'pass': J_BAR_PASS, 'fail': J_BAR_FAIL},
        },
        'criteria': [per_crit[c['id']] for c in doc['criteria']],
        'summary': {
            'total': len(per_crit),
            'usable_or_partial': retirable,
            'retired': dead,
            'unrun': unrun,
        },
        'note': ('本校准只回答两件事：机械判据的命中是真是假、'
                 '人工判据的判断可否复现。它不计算判别力，不做签约预测。'),
    }


def render(rep):
    s = rep['summary']
    print(f"判据校准：{s['total']} 条")
    print(f"  可用/部分可用 {len(s['usable_or_partial'])} 条：{', '.join(s['usable_or_partial']) or '—'}")
    print(f"  应退役      {len(s['retired'])} 条：{', '.join(s['retired']) or '—'}")
    print(f"  未运行      {len(s['unrun'])} 条：{', '.join(s['unrun']) or '—'}")
    print()
    print(f"{'判据':<22}{'类型':<12}{'precision':>10}{'jaccard':>9}{'状态':>10}")
    for e in rep['criteria']:
        p = '—' if e['precision'] is None else f"{e['precision']:.2f}"
        j = '—' if e['jaccard'] is None else f"{e['jaccard']:.2f}"
        print(f"{e['name']:<22}{e['kind']:<12}{p:>10}{j:>9}{e['status']:>10}")
    print()
    for e in rep['criteria']:
        for n in e['notes']:
            print(f"  [{e['name']}] {n}")


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    # 章节名归一
    c(norm_chapter('第008章_少一只耳朵.md') == '第008章', '章节名归一失败')
    c(norm_chapter('第008章') == '第008章', '已是短名时不应改动')
    c(norm_chapter('') == '', '空值应返回空串')
    # 引文归一：标点差异不应影响重合判定
    c(norm_quote('“沈粮曹，”') == norm_quote('沈粮曹'), '引文归一未去引号')
    # Jaccard
    c(jaccard([], []) == 1.0, '两个空集应记为完全重合')
    c(jaccard(['a'], []) == 0.0, '一边为空应记 0')
    c(abs(jaccard(['a', 'b'], ['b', 'c']) - 1 / 3) < 1e-9, 'Jaccard 计算错误')
    # 状态阈值
    c(manual_status(0.8) == 'USABLE', 'jaccard 0.8 应 USABLE')
    c(manual_status(0.45) == 'PARTIAL', 'jaccard 0.45 应 PARTIAL')
    c(manual_status(0.1) == 'RETIRED', 'jaccard 0.1 应 RETIRED')
    c(manual_status(None) == 'UNRUN', '未运行应 UNRUN')
    c(mechanical_status(0.75) == 'USABLE', 'precision 0.75 应 USABLE')
    c(mechanical_status(0.4) == 'RETIRED', 'precision 0.4 应 RETIRED')

    if ok:
        print('SELFTEST PASS：归一化、Jaccard、状态阈值')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blind', nargs='*', default=[], help='独立盲判结果（可多份）')
    ap.add_argument('--mechanical', help='craft_review.py 的 --json 输出')
    ap.add_argument('--verdicts', help='机械命中的仲裁结果')
    ap.add_argument('--criteria', default=CRITERIA)
    ap.add_argument('--json', default=OUT)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    rep = build(a.criteria, a.blind, a.mechanical, a.verdicts)
    render(rep)
    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
