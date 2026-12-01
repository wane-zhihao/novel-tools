#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""submission_snapshot.py — 投稿前留档：把工具的判断冻结成快照

## 为什么需要这个（2026-11-11）

用户的总目标里有一条是 **G4：Novel Tools 产出的稿子有「不低于 9 成把握签约」**。
这一条**只能靠真实投稿结果证明**，而现在的账本
（`data/submission-outcomes.json`）只有 2 条真实投稿，全是拒稿，
而且**没有记录投稿前工具说了什么**。

没有投稿前的预测，就无法把「工具的判断」与「实际结果」对上。
没有这层对接，工具做得再好也只是「每次都能给出一个说法」，
而不是「它说的准」。

## 这个工具做什么

在**投稿之前**跑一次，把工具的全部判断 + 稿件指纹落盘成快照：

    data/submission-snapshots/<快照id>.json

快照里包含：
  * 稿件内容指纹（每章 sha256 + 全文 sha256）——事后能证明「投的是同一稿」
  * 密度闸门的判定与定位到的章
  * P0/P1/P2 各阶段的结论
  * 稿件的密度指标原始值（便于事后重算）

**投稿结果回来后**，用 `submission_ledger.py` 把结果与快照对上，
就能算出：工具说「E」的书签了几本、说「C」的书签了几本。
这才是校准曲线。

## 关键约束

1. **快照必须不可变**：已存在的快照 id 不覆盖（内容变了要新建一个 id）。
2. **快照里必须写清工具的边界**：signed vs unsigned ≠ 签约预测。
   快照里原样记下闸门的口径说明，防止日后被当成「90% 把握」的证据。
3. **不能自己造结果**：快照只记工具判断，不记投稿结果。

## 用法

    python submission_snapshot.py --book "F:/小说/works/边镇小吏" --platform qimao
    python submission_snapshot.py --book ... --platform zongheng --title "书名"
    python submission_snapshot.py --list
"""
import argparse
import glob
import hashlib
import importlib.util
import io
import json
import os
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
SNAP_DIR = os.path.join(DATA, 'submission-snapshots')

# 闸门的语义边界——必须逐字写进快照
GATE_SEMANTICS = (
    '本快照记录的是「按同框签约样本的密度区间，这本书落在范围外/范围内」。'
    '**这不是签约预测**：校准样本的语义是 signed vs unsigned（已签约 vs 已发布未签约），'
    '不是 signed vs rejected（签约 vs 被拒稿）。'
    '未签约 ≠ 被拒（可能未申请、仍在审核或停更）。'
    'E 组只表示「无法进一步定位」，不表示合格。'
)


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_ss_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _book_root(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


def _self_hash():
    """本工具源码的 sha256，用于追溯快照是哪一版工具产出的。"""
    try:
        with io.open(os.path.abspath(__file__), 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ''


def fingerprint(book):
    """稿件指纹：每章 sha256 + 全文 sha256。用于事后证明「投的是同一稿」。"""
    root = _book_root(book)
    files = sorted(glob.glob(os.path.join(root, '*.md')))
    per_chapter = []
    h = hashlib.sha256()
    for f in files:
        raw = io.open(f, encoding='utf-8').read()
        d = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        per_chapter.append({'file': os.path.basename(f), 'sha256': d,
                            'chars': len(raw.replace('\n', '').replace(' ', ''))})
        h.update(os.path.basename(f).encode('utf-8'))
        h.update(d.encode('ascii'))
    return {'chapters': per_chapter, 'n_chapters': len(files),
            'book_sha256': h.hexdigest(),
            'total_chars': sum(c['chars'] for c in per_chapter)}


def collect_tool_output(book, platform='zongheng'):
    """跑一遍工具，把结论抓出来。**任何一步失败都要如实记录**，不能静默跳过。

    `platform` 会传给闸门：非纵横平台会得到**组别不可移植**的警告
    （七猫 14 本签约书 dlg 全 ≤ 0.417，纵横到 0.594，同一稿子两组界会给出不同组别）。
    """
    out = {'ok': True, 'errors': []}

    dg = _load('density_gate')
    try:
        den = dg.book_density(book)
        bounds = dg.signed_bounds()
        if not den:
            out['ok'] = False
            out['errors'].append('密度闸门：读不到稿件')
        elif not bounds:
            out['ok'] = False
            out['errors'].append('密度闸门：校准集不可用')
        else:
            grp, reason = dg.classify(den, bounds)
            out['density_gate'] = {
                'group': grp,
                'reason': reason,
                'density': den,
                'bounds': {'dlg': [round(x, 4) for x in bounds['dlg']],
                           'emo_d': [round(x, 4) for x in bounds['emo_d']],
                           'n_signed': bounds['n_signed'],
                           'trimmed_lower': bounds.get('trimmed_lower')},
                'group_signing_rate': dg.group_signing_rate(grp),
                'platform': platform,
                'platform_warning': dg.evaluate(book, bounds, platform).get('platform_warning'),
                'flagged_chapters': [
                    {'file': c['file'], 'dlg': c['dlg'], 'emo_d': c['emo_d'],
                     'why': c['why']}
                    for c in dg.evaluate(book, bounds, platform).get('flagged_chapters', [])],
            }
    except Exception as e:                       # noqa: BLE001 - 快照必须记录失败
        out['ok'] = False
        out['errors'].append(f'密度闸门异常：{type(e).__name__}: {e}')

    try:
        pl = _load('pipeline')
        rep = pl.run(book)
        out['pipeline'] = {
            'verdict': rep.get('verdict'),
            'stages': [{'stage': s['stage'], 'passed': s.get('passed'),
                        'skipped': s.get('skipped')}
                       for s in rep.get('stages', [])],
        }
    except Exception as e:                       # noqa: BLE001
        out['ok'] = False
        out['errors'].append(f'流水线异常：{type(e).__name__}: {e}')

    return out


def snapshot_id(book, platform, title):
    """快照 id：日期 + 平台 + 书名（去非法字符）。"""
    import re
    name = title or os.path.basename(os.path.normpath(book))
    safe = re.sub(r'[\\/:*?"<>|\s]+', '_', name)[:40]
    return f'{platform}-{safe}'


def build(book, platform, title=None, sid=None):
    fp = fingerprint(book)
    tool = collect_tool_output(book, platform)
    sid = sid or snapshot_id(book, platform, title)
    rec = {
        'snapshot_id': sid,
        'platform': platform,
        'title': title or os.path.basename(os.path.normpath(book)),
        'book_path': os.path.normpath(book),
        'fingerprint': fp,
        'tool_output': tool,
        'gate_semantics': GATE_SEMANTICS,
        # **创建时间**（2026-11-11 验证 SEM-02）：
        # 没有这个字段，就无法判断「快照是不是在投稿之后补建的」。
        # 实际发生过：《顶职》结果日期 2026-10-28，而快照建于 2026-11-11
        # ——那是**事后回填**，不能当「投稿前留档」用。
        'created_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'created_by': {
            'tool': 'submission_snapshot.py',
            # 工具指纹（自身源码 sha256 前 16 位）——工具改过也能追溯
            'tool_sha256': _self_hash()[:16],
        },
        'schema_version': 2,
    }
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--platform', default='qimao', choices=['qimao', 'zongheng', 'fanqie'])
    ap.add_argument('--title')
    ap.add_argument('--snapshot-id')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--dir', default=SNAP_DIR)
    a = ap.parse_args()

    if a.list:
        os.makedirs(a.dir, exist_ok=True)
        files = sorted(glob.glob(os.path.join(a.dir, '*.json')))
        print(f'投稿前快照 {len(files)} 份（{a.dir}）：')
        for f in files:
            try:
                d = json.load(io.open(f, encoding='utf-8'))
            except (OSError, ValueError):
                print(f'  [读不出来] {os.path.basename(f)}')
                continue
            g = (d.get('tool_output') or {}).get('density_gate') or {}
            print(f"  {d.get('snapshot_id'):<34} {d.get('platform'):<9}"
                  f" 密度闸门 {g.get('group', '—')}  指纹 {d.get('fingerprint',{}).get('book_sha256','')[:12]}")
        return 0

    if not a.book:
        ap.error('需要 --book 或 --list')

    rec = build(a.book, a.platform, a.title, a.snapshot_id)
    os.makedirs(a.dir, exist_ok=True)
    path = os.path.join(a.dir, rec['snapshot_id'] + '.json')

    if os.path.isfile(path):
        try:
            old = json.load(io.open(path, encoding='utf-8'))
        except (OSError, ValueError):
            old = None
        if old and old.get('fingerprint', {}).get('book_sha256') == \
                rec['fingerprint']['book_sha256']:
            print(f'快照已存在且稿件未变：{path}')
            if 'created_at' not in (old or {}):
                print('  ⚠ 该快照是 schema 1（无 created_at）——')
                print('    **无法证明它是投稿前留档的还是事后回填的**。')
                print('    如需可追溯，请用新的 --snapshot-id 重建。')
            print('（快照不可变。稿件改了请用新的 --snapshot-id。）')
            return 0
        print(f'快照已存在但稿件已变 —— 不覆盖。')
        print(f'  旧指纹 {old.get("fingerprint",{}).get("book_sha256","")[:12]}')
        print(f'  新指纹 {rec["fingerprint"]["book_sha256"][:12]}')
        print(f'请用新的 --snapshot-id 另存一份。')
        return 2

    with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)

    g = (rec.get('tool_output') or {}).get('density_gate') or {}
    print(f'→ {path}')
    print(f"  稿件：{rec['title']}  {rec['fingerprint']['n_chapters']} 章 "
          f"{rec['fingerprint']['total_chars']} 字")
    print(f"  指纹：{rec['fingerprint']['book_sha256'][:16]}")
    if g:
        print(f"  密度闸门：{g.get('group')} — {g.get('reason')}")
        if g.get('flagged_chapters'):
            print(f"  异常章：{len(g['flagged_chapters'])} 章")
        if g.get('platform_warning'):
            print()
            print(f"  ⚠ {g['platform_warning'][:110]}…")
            print('    **该组别不可移植到本平台**——投稿后请以真实结果为准。')
    else:
        print(f"  密度闸门：未产出（{rec['tool_output'].get('errors')}）")
    print()
    print('  提醒：这是**投稿前**留档。结果回来后用 submission_ledger.py 对上，')
    print('        才有校准曲线。本快照本身不预测签约。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
