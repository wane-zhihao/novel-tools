#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_calib_report.py — 把双盲复判结果算成每条判据的稳定性

输入：一次 workflow 的返回值（JSON），结构为
  {"passA": [{"pass":"A","chapter":"001","hits":[{cid,q}]}, ...],
   "passB": [...], "total": 18}

输出：每条判据的
  A 命中数 / B 命中数 / 交集 / 并集 / Jaccard / 状态

状态规则（与 craft_calibrate.py 一致，写死）：
  jaccard ≥ 0.60 → USABLE
  0.30–0.60     → PARTIAL
  < 0.30        → RETIRED

为什么要配对而不是只数命中：两次都命中同一处，说明这条判据对「哪一句坏了」
有共识；两次命中的是不同句子，说明判据边界模糊，改稿时各改各的。

用法:
  python craft_calib_report.py --input result.json
  python craft_calib_report.py --selftest
"""
import argparse
import io
import json
import os
import re
import sys

try:
    '·⚠—≥≤→'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
CRITERIA = os.path.join(DATA, 'craft-criteria.json')
OUT = os.path.join(DATA, 'craft-review-calibration.json')

J_PASS = 0.60
J_FAIL = 0.30


def norm_quote(q):
    """比对键：只留汉字。两次审稿人对同一句的引用长度可能不同，
    所以用「短的那个是否为长的子串」来做包含匹配，而不是严格相等。"""
    return re.sub(r'[^一-鿿]', '', q or '')


def fuzzy_match(a, b):
    """两段引用是否指向同一处：短的是长的子串，或重合率 ≥ 0.75。"""
    if not a or not b:
        return False
    if len(a) > len(b):
        a, b = b, a
    if len(a) >= 6 and a in b:
        return True
    # 字符集重合率
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return False
    return len(sa & sb) / len(sa | sb) >= 0.75


def group_by_criterion(runs):
    """{cid: [(chapter, quote), ...]}"""
    out = {}
    for run in runs:
        for f in run.get('hits') or []:
            cid = (f.get('cid') or '').strip()
            if not cid:
                continue
            out.setdefault(cid, []).append(
                (str(run.get('chapter') or '').zfill(3), norm_quote(f.get('q'))))
    return out


def pair_counts(list_a, list_b):
    """配对：A 里每一项在 B 里找到至少一个 fuzzy match 就算命中。"""
    matched_a = set()
    matched_b = set()
    for i, (ch_a, q_a) in enumerate(list_a):
        for j, (ch_b, q_b) in enumerate(list_b):
            if ch_a != ch_b:
                continue
            if fuzzy_match(q_a, q_b):
                matched_a.add(i)
                matched_b.add(j)
    inter = len(matched_a)
    union = len(list_a) + len(list_b) - inter
    return inter, union, len(matched_a), len(matched_b)


def status_for(jac, union=1):
    """状态判定必须区分两种「一致」：

      * 两遍都命中同一处 → 真的可复现（J=1.0，USABLE）
      * 两遍都零命中     → **没有测试过**，不是一致（UNRUN）
                        双方都不说话，不等于双方说法相同。
    """
    if jac is None:
        return 'UNRUN'
    if union == 0:
        return 'UNRUN'      # 零命中：这条判据在这份稿上没被真正检验
    if jac >= J_PASS:
        return 'USABLE'
    if jac >= J_FAIL:
        return 'PARTIAL'
    return 'RETIRED'


def build(result_doc, criteria_path=CRITERIA):
    with io.open(criteria_path, encoding='utf-8') as f:
        crit = json.load(f)

    a_runs = result_doc.get('passA') or []
    b_runs = result_doc.get('passB') or []
    if not a_runs or not b_runs:
        raise ValueError('需要 passA 与 passB 两遍结果')

    by_a = group_by_criterion(a_runs)
    by_b = group_by_criterion(b_runs)

    rows = []
    for c in crit['criteria']:
        cid = c['id']
        if cid == 'adjective-to-object':
            # 这条是机械判据，已由 craft_review 清零，不参与人工双盲
            continue
        la = by_a.get(cid, [])
        lb = by_b.get(cid, [])
        inter, union, na, nb = pair_counts(la, lb)
        jac = (inter / union) if union else None
        rows.append({
            'id': cid, 'name': c['name'], 'layer': c['layer'],
            'a_hits': len(la), 'b_hits': len(lb),
            'matched_a': na, 'matched_b': nb,
            'intersection': inter, 'union': union,
            'jaccard': None if jac is None else round(jac, 3),
            'status': status_for(jac, union),
            'note': ('两遍都零命中：判据未被检验，不能算一致'
                     if union == 0 else ''),
        })

    rows.sort(key=lambda r: ({'USABLE': 0, 'PARTIAL': 1, 'RETIRED': 2,
                              'UNRUN': 3}[r['status']], -(r['jaccard'] or 0)))
    summary = {
        'total': len(rows),
        'usable': [r['id'] for r in rows if r['status'] == 'USABLE'],
        'partial': [r['id'] for r in rows if r['status'] == 'PARTIAL'],
        'retired': [r['id'] for r in rows if r['status'] == 'RETIRED'],
        'unrun': [r['id'] for r in rows if r['status'] == 'UNRUN'],
    }
    return {
        'criteria_file': os.path.abspath(criteria_path),
        'thresholds': {'pass': J_PASS, 'fail': J_FAIL},
        'rows': rows,
        'summary': summary,
        'note': ('Jaccard = 两遍命中同一处的比例，测的是判据的**判断可复现性**，'
                 '不是判据的正确性。零命中记为 UNRUN（未被检验），不是一致。'
                 '本报告不算判别力，不作签约预测。'),
    }


def render(rep):
    s = rep['summary']
    print(f"双盲校准：{s['total']} 条人工判据")
    print(f"  USABLE（两遍命中同一处）  {len(s['usable']):>2} 条")
    print(f"  PARTIAL（部分重合）       {len(s['partial']):>2} 条")
    print(f"  RETIRED（各说各的）       {len(s['retired']):>2} 条")
    print(f"  UNRUN（两遍都零命中）     {len(s['unrun']):>2} 条  ← 未被检验，不是通过")
    print()
    print(f"{'判据':<22}{'A':>3}{'B':>3}{'交集':>5}{'并集':>5}{'J':>7}  状态")
    for r in rep['rows']:
        j = '—' if r['jaccard'] is None else f"{r['jaccard']:.2f}"
        print(f"{r['name']:<22}{r['a_hits']:>3}{r['b_hits']:>3}"
              f"{r['intersection']:>5}{r['union']:>5}{j:>7}  {r['status']}")
    print()
    print('**重要：Jaccard 只测可复现性，不测正确性。**')
    print('两遍命中同一处，只说明两个判断者犯同一个错的方式一致；')
    print('要判真伪，必须逐条回原文人工核对（见 craft-criteria.json 的 calibration 字段）。')
    if s['retired']:
        print()
        print('RETIRED（不得作为改稿依据）：')
        for cid in s['retired']:
            print(f'  {cid}')
    if s['partial']:
        print('PARTIAL（方向对，改稿时需二次确认）：')
        for cid in s['partial']:
            print(f'  {cid}')
    if s['unrun']:
        print('UNRUN（这份稿上没触发，判据本身未经验证）：')
        for cid in s['unrun']:
            print(f'  {cid}')


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    c(fuzzy_match('灯焰晃了一下', '灯焰晃了一下'), '完全相同的引用应匹配')
    c(fuzzy_match('灯焰晃了一下', '灯焰晃了一下又灭了'), '短句是长句子串应匹配')
    c(not fuzzy_match('灯焰晃了一下', '茶碗跳了一下'), '不同引用不应匹配')
    c(fuzzy_match('周敬之把碗盖搁在桌上', '周敬之把碗盖搁在桌上盖沿朝上'),
      '引用长度不同但指向同一处应匹配')
    c(norm_quote('「灯焰。」') == '灯焰', '归一只留汉字')
    c(status_for(0.8) == 'USABLE', '0.8 → USABLE')
    c(status_for(0.45) == 'PARTIAL', '0.45 → PARTIAL')
    c(status_for(0.1) == 'RETIRED', '0.1 → RETIRED')
    inter, union, na, nb = pair_counts(
        [('001', '灯焰晃了一下')], [('001', '灯焰晃了一下')])
    c((inter, union, na, nb) == (1, 1, 1, 1), '两遍同命中应得 J=1')
    inter, union, _, _ = pair_counts(
        [('001', '灯焰晃了一下')], [('002', '灯焰晃了一下')])
    c(inter == 0, '不同章不算同一处')
    if ok:
        print('SELFTEST PASS：引用匹配、章节隔离、状态阈值')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', help='workflow 返回值 JSON（含 passA/passB）')
    ap.add_argument('--criteria', default=CRITERIA)
    ap.add_argument('--json', default=OUT)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.input:
        ap.error('需要 --input 或 --selftest')

    with io.open(a.input, encoding='utf-8') as f:
        doc = json.load(f)
    rep = build(doc, a.criteria)
    render(rep)
    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
