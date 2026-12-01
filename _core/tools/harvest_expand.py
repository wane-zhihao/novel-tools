#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harvest_expand.py — 按题材扩「同框正例」的抓取驱动器（可复跑）

为什么要有这个（2026-11-11）：
密度闸门在**留一题材**口径下误伤率 27.3% > 逐本留一 17.6%，
说明「签约书的取值区间」被题材牵着走。根因是校准集题材失衡：
    签约 20 本：都市 11 / 玄幻奇幻 4 / 历史 4 / 武侠仙侠 1
    未签 29 本：都市 9 / 历史 7 / 武侠仙侠 5 / 玄幻奇幻 3 / 科幻 2 / 奇闻异事 2 / 游戏 1
留掉「都市」时，区间由剩下 9 本历史/玄幻/武侠的签约书决定，
于是都市签约书有 5 本落在区间外——这不是闸门坏，是**区间样本太少**。

解法不是更聪明的阈值，是**同题材的签约样本**。本脚本把抓取计划写成
可复跑的清单，每个条目一个独立子进程（各自遵守 label_harvest 的
MAX_REQUESTS=200 预算与 MIN_INTERVAL=1.5s 限速）。

用法：
    python harvest_expand.py --plan plans/expand-2026-11-11.json
    python harvest_expand.py --plan ... --dry-run

产出：
    zongheng/corpus/positive_store/_index.json     （签约正例，幂等合并）
    zongheng/corpus/negative_unsigned/_index.json   （未签负例，幂等合并）
    _core/data/harvest-expanded-manifest.json       （本次新增了哪些 book_id）
"""
import argparse
import io
import json
import os
import subprocess
import sys
import time

try:
    '·—≥⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')
CORPUS = os.path.join(PLATFORMS_ROOT, 'zongheng', 'corpus')


def index_books(sub):
    idx = os.path.join(CORPUS, sub, '_index.json')
    if not os.path.isfile(idx):
        return {}
    try:
        return {b.get('dir') or b.get('book_id'): b
                for b in json.load(io.open(idx, encoding='utf-8')).get('books', [])}
    except (OSError, ValueError):
        return {}


def run_entry(entry, dry=False, request_budget=None):
    """跑一个抓取条目。返回 {'sub','added','total','rc'}。

    request_budget（2026-11-11 审计 HARVEST-01）：**整个计划共享的请求预算**。

    旧行为：`label_harvest.MAX_REQUESTS=200` 是**模块级全局**，每个子进程
    重新计数 → 一个 8 条目的计划实际可发 **8×200 = 1600** 次请求，
    而 `label_harvest.py` 的 docstring 写的是「单次运行请求上限 200」。
    这是对站点的不守约，也是对「合规（写死在代码里）」这句话的自我违背。

    现在：`main()` 先按 `MAX_REQUESTS` 给每个条目分配配额，
    每个子进程带 `--max-requests <配额>`，**合计不超过 200**。
    """
    sub = entry.get('out_sub') or ('negative_unsigned' if entry['want'] == 'unsigned'
                                   else 'positive_store')
    before = index_books(sub)
    cmd = [sys.executable, '-X', 'utf8', os.path.join(HERE, 'label_harvest.py'),
           '--harvest-unsigned',
           '--pages', str(entry['pages']),
           '--limit', str(entry['limit']),
           '--want', entry['want'],
           '--channel', entry.get('channel', 'c0'),
           '--category', entry.get('category', '全部'),
           '--out-sub', sub]
    if request_budget is not None:
        cmd += ['--max-requests', str(request_budget)]
    label = f"{entry['want']:<8} {entry.get('category','全部'):<6} p={entry['pages']:<8} → {sub}"
    if request_budget is not None:
        label += f"  (预算 {request_budget} 请求)"
    if dry:
        print(f'[dry] {label}\n       {" ".join(cmd[3:])}')
        return {'sub': sub, 'added': [], 'total': len(before), 'rc': 0, 'dry': True,
                'budget': request_budget}
    print(f'[run ] {label}', flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    for line in (p.stdout or '').splitlines():
        print('       ' + line)
    if p.returncode not in (0, 1):
        print('       [stderr] ' + (p.stderr or '')[-600:], flush=True)
    after = index_books(sub)
    added = [k for k in after if k not in before]
    print(f'       → 新增 {len(added)} 本 / 该目录累计 {len(after)} 本'
          f'（{time.time() - t0:.0f}s, rc={p.returncode}）', flush=True)
    return {'sub': sub, 'added': sorted(added), 'total': len(after),
            'rc': p.returncode, 'entries': after, 'budget': request_budget}


def _merge_added(results):
    """按子目录**合并**新增书清单（不是覆盖）。

    2026-11-11 审计 MANIFEST-01：一个计划里同一 sub 有多个条目
    （positive_store × 4、negative_unsigned × 4），
    `{r['sub']: r['added'] for r in results}` 会让后者覆盖前者，
    manifest 只记下 16 本而实际新增 64 本。
    """
    out = {}
    for r in results:
        out.setdefault(r['sub'], []).extend(r.get('added') or [])
    for k in out:
        out[k] = sorted(set(out[k]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plan', required=True,
                    help='抓取计划 JSON：{"entries":[{"category","pages","limit","want","out_sub"}]}')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--max-requests', type=int, default=200,
                    help='**整个计划**的请求上限（默认 200，与 label_harvest 的'
                         'docstring 承诺一致）。按条目数均分给各子进程。')
    ap.add_argument('--manifest', default=os.path.join(DATA, 'harvest-expanded-manifest.json'))
    a = ap.parse_args()

    with io.open(a.plan, encoding='utf-8') as f:
        plan = json.load(f)
    entries = plan['entries']
    print(f'计划 {os.path.basename(a.plan)}：{len(entries)} 个条目，'
          f'说明：{plan.get("why", "")}\n')

    results = []
    # 审计 HARVEST-01：预算**整个计划共享**，不是每子进程 200。
    total_budget = a.max_requests
    per_entry = max(20, total_budget // max(1, len(entries)))
    print(f'请求预算：全计划 {total_budget} 次，'
          f'每条目约 {per_entry} 次（{len(entries)} 条目）\n')
    for e in entries:
        results.append(run_entry(e, a.dry_run, request_budget=per_entry))
        print()

    manifest = {
        'date': time.strftime('%Y-%m-%d'),
        'plan_file': os.path.basename(a.plan),
        'plan_why': plan.get('why'),
        'entries': entries,
        'results': [{k: v for k, v in r.items() if k != 'entries'} for r in results],
        # **按子目录合并，不能直接 {sub: added}**
        # 2026-11-11 审计 MANIFEST-01：同一个 sub 有 4 个条目
        # （positive_store 有 4 条、negative_unsigned 有 4 条），
        # 字典推导会**后者覆盖前者**，manifest 只记下 16 本（实际 64 本）。
        # 而 manifest 的 note 告诉读者「用它复现 49 本基线」——它做不到。
        'added_books': _merge_added(results),
        'added_books_total': sum(len(r['added']) for r in results),
        'note': ('本次抓取的**目录名**清单（不是 book_id）。用于 A/B：'
                 '从校准集里排除这批书，即回到扩样前的基线。'
                 'added_books 按子目录合并；added_books_total 是去重前总数。'),
    }
    # **dry-run 绝不能写 manifest**（2026-11-11 验证 REPRO-01-MANIFEST-DRYRUN）：
    # dry 条目的 `added` 是空列表，写下去会把已记录 64 本的清单**清零**。
    # 这个 bug 实际发生过一次（manifest 被 dry-run 重写成 added_books_total=0）。
    if a.dry_run:
        print(f'[dry-run] 未写 manifest（{a.manifest} 保持原样）')
        print('          added_books 预计：'
              + str({k: len(v) for k, v in manifest['added_books'].items()}))
        return 0
    with io.open(a.manifest, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f'→ {a.manifest}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
