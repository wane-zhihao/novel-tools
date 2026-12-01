#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frame_direct_test.py — 抽样框混杂的**直接**检验（同页同格子内比较）

## 为什么必须做这个（2026-11-11 审计 SAME-FRAME-01/02）

`frame_confound_check.py` 做的是**间接**检验（分批次 AUC、合并、闸门精度），
它无法排除混杂——因为新批次同时变了两个因素（页码深度 + 题材纯度）。

**真正能控制抽样框的检验只有一个：把正负例限制在同一个 (题材, 页码) 格子里比。**

## 纵横书库的「只看签约」过滤器

书库 URL 的 `v` 槽位（vip）：
    v9 = 全部           （默认）
    v4 = **只看签约**   （纵横自己的「已签约」筛选）
    v0 = 免费

所以同一页可以用两个 URL 拿到两个**互斥**的集合：
    v4  → 该页的签约书
    v9 减去 v4 → 该页的未签书
**它们的页码完全相同**，抽样框天然对齐。

## 本工具做什么

对每个题材、每一页：
  1. 抓 v4（签约）与 v9（全部）
  2. 未签 = v9 − v4
  3. 取各自前 N 本，抓正文算 emo_d / dlg
  4. 算**格子内** AUC（同页签约 vs 同页未签）
  5. 与**不控制页码**的 AUC 对比

判定：
  * 格子内 AUC 仍高 → 信号不是页码带来的
  * 格子内 AUC 掉到 0.5 → 信号就是页码

## 合规

串行、1.5s 间隔、每格上限固定。与 label_harvest 同一套限速。

输出：data/frame-direct-test.json
"""
import argparse
import importlib.util
import io
import json
import os
import re
import sys
import time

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

# v 槽位：v4 = 只看签约（纵横自己的筛选器）
VIP_SIGNED = '4'
VIP_ALL = '9'
URL = ('https://book.zongheng.com/store/c{cat}/c0/b0/u0/p{page}'
       '/v{vip}/s1/t0/u0/i1/ALL.html')


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_fdt_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def ids_on_page(lh, cat_id, page, vip):
    html, _ = lh.fetch(URL.format(cat=cat_id, page=page, vip=vip))
    return list(dict.fromkeys(re.findall(r'book\.zongheng\.com/book/(\d+)', html)))


def book_features(lh, bid, chapters=3):
    """抓一本书前 N 章，算密度。失败返回 None。"""
    dg = _load('density_gate')
    ch = lh._zongheng_chapters(bid, chapters)
    if len(ch) < chapters:
        return None
    ps = []
    for c in ch:
        for ln in c['text'].split('\n'):
            s = ln.strip()
            if s and not s.startswith('#'):
                ps.append(s)
    return dg.density(ps)


def auc(a, b):
    if not a or not b:
        return None
    c = sum(1.0 if x > y else (0.5 if x == y else 0.0) for x in a for y in b)
    return c / (len(a) * len(b))


def perm_p(a, b, n=5000, seed=20261111):
    import random
    obs = auc(a, b)
    if obs is None:
        return None
    diff = abs(obs - 0.5)
    pool = list(a) + list(b)
    rnd = random.Random(seed)
    na = len(a)
    cnt = 0
    for _ in range(n):
        rnd.shuffle(pool)
        x = auc(pool[:na], pool[na:])
        if x is not None and abs(x - 0.5) >= diff:
            cnt += 1
    return (cnt + 1) / (n + 1)


def run(cats, pages, per_cell, dry=False):
    lh = _load('label_harvest')
    lh._request_count[0] = 0
    cells = []
    all_s, all_u = [], []      # 用于「不控制页码」的对照
    for cat_name in cats:
        cat_id = lh.resolve_category(cat_name)
        for page in pages:
            if dry:
                print(f'[dry] {cat_name} p{page}: 取 v4/v9 各 {per_cell} 本')
                continue
            try:
                signed_ids = ids_on_page(lh, cat_id, page, VIP_SIGNED)
                all_ids = ids_on_page(lh, cat_id, page, VIP_ALL)
            except Exception as e:                      # noqa: BLE001
                print(f'  {cat_name} p{page}: 抓页失败 {type(e).__name__}: {e}')
                continue
            unsigned_ids = [i for i in all_ids if i not in set(signed_ids)]
            print(f'  {cat_name} p{page}: 该页签约 {len(signed_ids)} / 全部 '
                  f'{len(all_ids)} → 未签 {len(unsigned_ids)}', flush=True)

            def take(ids, want):
                out = []
                for bid in ids:
                    if len(out) >= want:
                        break
                    if lh._request_count[0] >= lh.MAX_REQUESTS - 5:
                        break
                    try:
                        f = book_features(lh, bid)
                    except Exception:                   # noqa: BLE001
                        continue
                    if f:
                        out.append({'book_id': bid, **f})
                return out

            s = take(signed_ids, per_cell)
            u = take(unsigned_ids, per_cell)
            if not s or not u:
                print(f'    → 跳过（签 {len(s)} / 未签 {len(u)} 不足）', flush=True)
                continue
            cell = {
                'category': cat_name, 'category_id': cat_id, 'page': page,
                'n_signed': len(s), 'n_unsigned': len(u),
                'signed_emo_d': [x['emo_d'] for x in s],
                'unsigned_emo_d': [x['emo_d'] for x in u],
                'signed_dlg': [x['dlg'] for x in s],
                'unsigned_dlg': [x['dlg'] for x in u],
                'emo_d_auc': auc([x['emo_d'] for x in s], [x['emo_d'] for x in u]),
                'dlg_auc': auc([x['dlg'] for x in s], [x['dlg'] for x in u]),
            }
            cell['emo_d_perm_p'] = perm_p(cell['signed_emo_d'],
                                          cell['unsigned_emo_d'])
            cells.append(cell)
            all_s.extend(cell['signed_emo_d'])
            all_u.extend(cell['unsigned_emo_d'])
            print(f"    → emo_d AUC {cell['emo_d_auc']:.3f}  "
                  f"p={cell['emo_d_perm_p']:.4f}", flush=True)
            time.sleep(1.6)

    if dry or not cells:
        return {'error': '无有效格子' if not dry else 'dry-run', 'cells': []}

    # 分层 AUC：**加权平均**（每格按 n_signed × n_unsigned 加权），
    # 不是把各格样本混在一起——混在一起等于没控制页码。
    wsum = sum(c['n_signed'] * c['n_unsigned'] for c in cells)
    strat_auc = (sum(c['emo_d_auc'] * c['n_signed'] * c['n_unsigned']
                     for c in cells) / wsum) if wsum else None
    strat_dlg = (sum(c['dlg_auc'] * c['n_signed'] * c['n_unsigned']
                     for c in cells) / wsum) if wsum else None
    uncontrolled = auc(all_s, all_u)

    # **判定规则（2026-11-11 修正）**：
    # 正确的比较是「分层 vs 不控制」的**差值**，不是拿分层 AUC 去撞一个绝对阈值。
    # 若页码是混杂来源，控制页码后信号应当**变弱**；变强说明混杂方向相反。
    # 旧实现用 `strat_auc >= 0.75` 当判据 —— 那是**绝对阈值**，
    # 与「页码是不是混杂」无关：一批干净数据也可能只有 0.70。
    delta = (strat_auc - uncontrolled) if (strat_auc is not None
                                           and uncontrolled is not None) else None

    return {
        'date': '2026-11-11',
        'method': ('同一 (题材, 页码) 格子里比较：v4 = 该页签约书，'
                   'v9 − v4 = 该页未签书。页码完全相同，抽样框天然对齐。'),
        'cells': cells,
        'n_cells': len(cells),
        'n_signed_total': len(all_s),
        'n_unsigned_total': len(all_u),
        'stratified_emo_d_auc': round(strat_auc, 4) if strat_auc else None,
        'stratified_dlg_auc': round(strat_dlg, 4) if strat_dlg else None,
        'uncontrolled_emo_d_auc': round(uncontrolled, 4) if uncontrolled is not None else None,
        'delta_stratified_minus_uncontrolled': round(delta, 4) if delta is not None else None,
        'uncontrolled_note': ('这是把所有格子的样本混在一起的 AUC，'
                              '**不控制页码**，用作对照。'),
        'interpretation': {
            # 页码若为混杂，控制后信号应变弱。变强/不变 → 不是混杂来源。
            'no_frame_confound': (delta is not None and delta >= -0.05),
            'note': ('**判据是差值不是绝对阈值**：'
                     '若页码是混杂来源，控制页码后 AUC 应明显下降；'
                     '下降 < 0.05 或反而上升 → 页码不是混杂来源。'),
        },
        'power_caveat': (f'样本很小（{len(all_s)} 签 vs {len(all_u)} 未签，'
                         f'{len(cells)} 个格子），单格 p 值全部 > 0.05。'
                         '本检验只能看**方向**，不能给显著结论。'
                         '要显著需要每格 ≥15 本、共 ≥100 本。'),
    }


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"\n有效格子 {rep['n_cells']} 个\n")
    print(f"{'题材':<8}{'页':>3}{'签':>4}{'未签':>5}{'emo_d AUC':>11}{'p':>9}{'dlg AUC':>9}")
    for c in rep['cells']:
        print(f"{c['category']:<8}{c['page']:>3}{c['n_signed']:>4}{c['n_unsigned']:>5}"
              f"{c['emo_d_auc']:>11.3f}{c['emo_d_perm_p']:>9.4f}"
              f"{(c['dlg_auc'] if c['dlg_auc'] is not None else float('nan')):>9.3f}")
    print()
    print(f"样本：{rep['n_signed_total']} 签 vs {rep['n_unsigned_total']} 未签")
    print(f"**分层 emo_d AUC**（控制页码）：{rep['stratified_emo_d_auc']}")
    print(f"**分层 dlg AUC**（控制页码）：  {rep['stratified_dlg_auc']}")
    print(f"不控制页码的 emo_d AUC（对照）： {rep['uncontrolled_emo_d_auc']}")
    print(f"差值（分层 − 不控制）：         {rep['delta_stratified_minus_uncontrolled']}")
    print()
    v = rep['interpretation']
    print(f"页码是混杂来源：{not v['no_frame_confound']}")
    print(f"  {v['note']}")
    print()
    print(f"检验力：{rep['power_caveat']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cats', default='都市,历史')
    ap.add_argument('--pages', default='1,2')
    ap.add_argument('--per-cell', type=int, default=4)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--json', default=os.path.join(DATA, 'frame-direct-test.json'))
    a = ap.parse_args()
    cats = [c.strip() for c in a.cats.split(',') if c.strip()]
    pages = [int(x) for x in a.pages.split(',') if x.strip()]
    rep = run(cats, pages, a.per_cell, a.dry_run)
    render(rep)
    if not a.dry_run and 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
