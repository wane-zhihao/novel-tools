#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py — 历史回归脚本（已失效，仅作冒烟检查）

原始设计断言：
  1. 全部签约作品（正例）不得被 BLOCK  —— 零误杀
  2. 全部被拒稿（反例）必须被 BLOCK      —— 全命中

**当前不可用原因（2026-10-26 审计）**：
  - 三个平台的 gates.json 均为全 advisory、blocking_gates_remaining=0，
    因此任何负例都不会被判为 BLOCK，断言 2 在本配置下必然失败；
  - 七猫可用的"负例"实际是纵横驳回文本，不是七猫拒稿样本；
  - 不传 --neg 时本脚本只做指标计算冒烟，不能证明质量或签约区分力。

输出已改为区分「冒烟通过」与「回归通过」，不再用单一 ✅ 掩盖空转。
退出码：0 = 本脚本执行的检查都通过；1 = 有失败项；2 = 用法/样本问题。
"""
import json, os, sys, glob, argparse, subprocess

# 本脚本含 ✓✗ 等字符，cp936 控制台直接 print 会 UnicodeEncodeError。
# 检测到无法编码时切 UTF-8 输出（TEST-01 修复的一部分）。
try:
    '✓'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, 'gate_runner.py')


def run(platform, files, genre=None):
    cmd = [sys.executable, RUNNER, '--platform', platform, '--json']
    if genre:
        cmd += ['--genre', genre]
    cmd += files
    # TEST-01：Windows 管道默认 cp936，必须强制子进程输出 UTF-8，
    # 否则 reader 线程 UnicodeDecodeError → stdout=None → json.loads(None) 崩溃
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    out = subprocess.run(cmd, capture_output=True, text=True,
                         encoding='utf-8', errors='replace', env=env)
    if out.returncode not in (0, 1):
        print('闸门执行失败:', out.stderr[:300])
        return None
    if not out.stdout:
        print('闸门无输出（stdout 为空）:', out.stderr[:300])
        return None
    return json.loads(out.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', required=True)
    ap.add_argument('--neg', nargs='*', default=[])
    ap.add_argument('--genre', default=None)
    a = ap.parse_args()

    # 指定题材时，只取该题材的正例（positive_<genre> 目录）；否则取全部
    if a.genre:
        pos = sorted(glob.glob(os.path.join(a.platform, 'corpus', f'positive_{a.genre}', '**', '*.md'), recursive=True))
        if not pos:  # 目录名不匹配时退回全部
            pos = sorted(glob.glob(os.path.join(a.platform, 'corpus', 'positive*', '**', '*.md'), recursive=True))
    else:
        pos = sorted(glob.glob(os.path.join(a.platform, 'corpus', 'positive*', '**', '*.md'), recursive=True))
    if not pos:
        print('没有正例样本'); return 2
    if not a.neg:
        print('没有反例样本：本次只做指标计算冒烟，不验证签约/拒稿区分力')

    ok = True
    print(f'正例 {len(pos)} 章 / 反例 {len(a.neg)} 章' + (f' / genre={a.genre}' if a.genre else ''))

    # 1) 正例不得被 BLOCK
    res = run(a.platform, pos, a.genre)
    if res is None:
        return 2
    blocked = [x for x in res if x.get('status') == 'blocked']
    rate = (len(res) - len(blocked)) / len(res)
    print(f'\n[1] 零误杀检查：正例未被 BLOCK 的比例 {rate:.1%}（{len(res)-len(blocked)}/{len(res)}）')
    for x in blocked[:5]:
        bs = [f"{f['id']}={f['actual']}" for f in x['findings'] if f['level'] == 'B']
        print(f'    ✗ {x["file"][:40]}  {bs}')
    if blocked:
        ok = False
        print(f'    → 失败：{len(blocked)} 章被本地配置判为 BLOCK')
    else:
        print('    → 通过（注意：全 advisory 配置下本项恒通过，不构成质量证据）')

    # 2) 反例必须被 BLOCK
    if a.neg:
        res2 = run(a.platform, a.neg, a.genre)
        if res2 is None:
            return 2
        hit = [x for x in res2 if x.get('status') == 'blocked']
        print(f'\n[2] 全命中检查：反例被判 BLOCK 的比例 {len(hit)}/{len(res2)}')
        for x in res2:
            bs = [f["id"] for f in x['findings'] if f['level'] == 'B']
            mark = '✓' if x.get('status') == 'blocked' else '✗'
            print(f'    {mark} {x["file"][:40]}  {x.get("status")}  {bs}')
        if len(hit) != len(res2):
            ok = False
            print('    → 未命中：当前配置没有任何 B 级闸门，因此该断言在现行配置下无法满足')
            print('      这不是文本质量问题，而是配置已全部改为 advisory 的必然结果')
        else:
            print('    → 通过')

    if a.neg:
        print('\n' + ('✅ 回归检查通过' if ok else '❌ 有失败项（见上）'))
    else:
        print('\n✅ 冒烟检查完成（未传 --neg，未验证区分力；不可作为质量保证或投稿条件）')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
