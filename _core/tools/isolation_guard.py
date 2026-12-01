#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""isolation_guard.py — R1 平台隔离自动化检查（audit ISO-01）

规则 R1：各平台目录（fanqie/qimao/zongheng）不得引用其他平台仓库的路径，
只允许引用 _core 与自身。此前这条规则只写在文档里，plugin.json 的
verified_path_deps 是手写常量，审计后一天就出现了跨平台引用。

检查内容（对每个平台目录的 *.md/*.json/*.py，corpus 除外）：
  1. 相对引用：../fanqie/ ../qimao/ ../zongheng/（指向非自身平台）
  2. 绝对引用：F:\\小说\\platforms\\<他平台>\\ 及正斜杠变体
  3. 把 plugin.json 的 isolation.verified_path_deps 更新为实测值

用法:
  python isolation_guard.py [--json]
  python isolation_guard.py --selftest   # Prove-It：构造坏样本必须被抓

退出码: 0 无违规 / 1 有违规 / 2 用法错误
"""
import argparse
import glob
import json
import os
import re
import sys

try:
    '·'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORMS_ROOT = os.path.dirname(HERE)
PLATFORMS = ('fanqie', 'qimao', 'zongheng')


def scan_platform(plat):
    """返回违规列表 [{file, line, snippet}]。"""
    root = os.path.join(PLATFORMS_ROOT, plat)
    others = [p for p in PLATFORMS if p != plat]
    # 他平台的相对路径（../other/ 或 ..\other\）与绝对路径两种写法
    pats = []
    for o in others:
        pats.append((re.compile(r'\.\.[/\\]' + o + r'[/\\]'),
                     f'跨平台相对引用 ../{o}/'))
        pats.append((re.compile(r'[Ff]:[/\\]+' + re.escape('小说') + r'[/\\]+platforms[/\\]+' + o + r'[/\\]'),
                     f'跨平台绝对引用 platforms/{o}/'))
    violations = []
    for ext in ('*.md', '*.json', '*.py'):
        for path in glob.glob(os.path.join(root, '**', ext), recursive=True):
            rel = os.path.relpath(path, PLATFORMS_ROOT)
            if rel.startswith(os.path.join(plat, 'corpus')):
                continue                      # 语料不扫（体积大且含外部文本）
            try:
                with open(path, encoding='utf-8', errors='replace') as f:
                    text = f.read()
            except OSError:
                continue
            for i, line in enumerate(text.split('\n'), 1):
                for pat, why in pats:
                    if pat.search(line):
                        violations.append({
                            'file': rel.replace(os.sep, '/'),
                            'line': i,
                            'why': why,
                            'snippet': line.strip()[:80],
                        })
    return violations


def update_plugin_isolation(plat, count):
    """把实测违规数写回 plugin.json，替代手写常量。"""
    p = os.path.join(PLATFORMS_ROOT, plat, 'plugin.json')
    if not os.path.isfile(p):
        return
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    iso = d.setdefault('isolation', {})
    iso['verified_path_deps'] = count
    iso['verified_by'] = 'platforms/_core/tools/isolation_guard.py'
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    all_v = {p: scan_platform(p) for p in PLATFORMS}
    for p, v in all_v.items():
        update_plugin_isolation(p, len(v))

    if a.json:
        print(json.dumps({'violations': all_v,
                          'total': sum(len(v) for v in all_v.values())},
                         ensure_ascii=False, indent=1))
    else:
        total = sum(len(v) for v in all_v.values())
        for p in PLATFORMS:
            v = all_v[p]
            mark = 'PASS' if not v else f'{len(v)} 处违规'
            print(f'[{mark}] {p}')
            for x in v[:5]:
                print(f"  · {x['file']}:{x['line']} {x['why']}")
                print(f"    {x['snippet']}")
            if len(v) > 5:
                print(f'  … 共 {len(v)} 处')
        print('（已把实测值写回各平台 plugin.json 的 isolation.verified_path_deps）')
    return 1 if any(all_v.values()) else 0


def selftest():
    """Prove-It：构造一个含跨平台引用的临时平台目录，必须被抓；
    干净目录必须 0 违规。不碰真实 platforms。"""
    import tempfile
    global PLATFORMS_ROOT
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    with tempfile.TemporaryDirectory() as d:
        # 构造假的 platforms 树：fanqie 干净，qimao 含跨引用
        os.makedirs(os.path.join(d, 'fanqie'))
        os.makedirs(os.path.join(d, 'qimao'))
        os.makedirs(os.path.join(d, 'zongheng'))
        os.makedirs(os.path.join(d, '_core', 'tools'))
        with open(os.path.join(d, 'fanqie', 'note.md'), 'w', encoding='utf-8') as f:
            f.write('干净文件，只提 _core。\n')
        with open(os.path.join(d, 'qimao', 'bad.md'), 'w', encoding='utf-8') as f:
            f.write('跨引用：见 ../fanqie/01_投稿方案.md 与 '
                    'F:/小说/platforms/zongheng/harness/gates.json\n')
        # 语料豁免验证
        os.makedirs(os.path.join(d, 'qimao', 'corpus', 'positive_x'))
        with open(os.path.join(d, 'qimao', 'corpus', 'positive_x', 'c.md'),
                  'w', encoding='utf-8') as f:
            f.write('语料里出现 ../fanqie/ 应被豁免\n')
        old_root = PLATFORMS_ROOT
        PLATFORMS_ROOT = d
        try:
            v = scan_platform('fanqie')
            check(not v, f'干净平台应 0 违规，实际 {v}')
            v = scan_platform('qimao')
            check(len(v) == 2, f'qimao 应抓 2 处（相对+绝对），实际 {len(v)}：{v}')
            check(all('corpus' not in x['file'] for x in v),
                  f'语料文件不应计入：{v}')
        finally:
            PLATFORMS_ROOT = old_root
    if ok:
        print('SELFTEST PASS：坏样本被抓（相对+绝对各 1），干净平台 0 违规，语料豁免生效')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
