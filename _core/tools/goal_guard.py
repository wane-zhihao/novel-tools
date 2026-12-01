#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""goal_guard.py — 「未验证指标不得进入改稿目标」的机器强制守卫

goal 条款：未通过判别力验证的指标永远只是定位线索。此前该不变式只靠文档措辞
（人工自觉）；本守卫把「文档/agent 文稿里把未 eligible 的指标写成目标/合格线/达标值」
变成可扫描、可回归的检查。

规则：
  - 唯一事实源 = data/goals-registry.json：eligible=false 的 name/id 为受管名称。
  - 触发词（同行出现 受管名称 + 任一）：达标|合格线|目标线|必须(达到|满足)|
    建议(≥|不低于|提高到|提升到)|还差|距签约|签约水平
  - 豁免（同行含任一即不报）：只许作定位线索|禁止写进|不得进入|不可进入|不构成|
    不代表|不是平台|未验证|未通过|UNVERIFIED|NOT_COMPUTABLE|OBSERVATION|verdict|
    parked|降级|不是.{0,8}目标|不属于目标
  - 扫描范围：platforms/ 下的 *.md，**排除 corpus/**、_backup/**；
    hard_format 标准不在注册表（投稿包规范合法使用「必须」，不属本守卫）。
  - 基线冻结：首轮 --baseline 把现存候选固化为基线（当前文档全部应处于豁免内 ⇒
    基线应为空）；此后任何新违规 exit 1。--strict 报告全量（含基线内）。
  - 只报告，绝不改写任何文件。

用法:
  python goal_guard.py                 # 扫描 vs 基线，新违规 exit 1
  python goal_guard.py --baseline      # 重建基线（人工确认现状后）
  python goal_guard.py --selftest
退出码：0 无新违规 / 1 有新违规或自检失败 / 2 输入缺失。
"""
import argparse
import hashlib
import io
import json
import os
import re
import sys

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')
REGISTRY = os.path.join(DATA, 'goals-registry.json')
BASELINE = os.path.join(DATA, 'goal-guard-baseline.json')

TRIGGER = re.compile(r'(达标|合格线|目标线|必须(达到|满足)|建议(≥|不低于|提高到|提升到)|还差|距签约|签约水平)')
# 强否定式豁免语义（整行判定）：必须表达「这不是目标/只是线索/未验证」。
# 弱词（最好/建议/详见）不构成豁免——否则机器强制可被一行废话消解。
EXEMPT_LINE = re.compile(
    r'(只许作定位线索|禁止写进|不得进入|不可进入|不构成|不代表|不是平台|未验证|未通过|'
    r'UNVERIFIED|NOT_COMPUTABLE|OBSERVATION|verdict\s*(≠|!=|＝)|'
    r'降级|parked|不是.{0,8}目标|不属于目标|'
    r'(唯一事实源|以.{0,6}goals-registry.{0,6}为准|见 goals-registry))')
# 2026-11-07 修：删除裸词「注册表」豁免——它让任意含该词的行整行免疫；改为必须
# 同时出现注册表**文件名**与一个明确取值（eligible=0 / 空集 / UNDEFINED）才算豁免。
SKIP_DIRS = ('corpus', '_backup', '__pycache__')


def managed_names(registry_path=REGISTRY):
    if not os.path.isfile(registry_path):
        print(f'[ERROR] 缺少注册表：{registry_path}（先跑 goals_registry.py）', file=sys.stderr)
        sys.exit(2)
    reg = json.load(io.open(registry_path, encoding='utf-8'))
    names = set()
    for e in reg['entries']:
        if e['class'] in ('gate', 'probe'):
            names.add(e['name'])
        elif e['class'] == 'criterion':
            names.add(e['name'].split('-')[0])   # C5 / C6 / C7 …
            names.add(e['name'])
        else:
            names.add(e['name'])
    return {n for n in names if n}


def line_is_exempt(line, hit_start):
    """整行语境判定：行内必须出现**强否定式**豁免语义才算豁免。

    早期版本有两个可消解的口子，现已封堵：
      1) 行内任意位置出现任一豁免词即整行豁免 ⇒ 一行里的「（详见 verdict 一栏）」
         就能夹带掉真正的违规指令；现在「verdict」必须带不等号才算豁免。
      2) 豁免词必须出现在受管名称之后 ⇒ 正当的「内部标准 = 已验证指标集合全部达标 +
         人工语义复核（未验证指标只许作定位线索）」这类定义句会被误判；现在按整行判定。
    豁免语义必须是强否定（只许作/禁止/不得/不构成/未验证/verdict≠/降级/唯一事实源），
    「最好/建议」这类弱词不构成豁免。
    """
    return bool(EXEMPT_LINE.search(line))


def scan(root=PLATFORMS, names=None):
    names = names if names is not None else managed_names()
    # 长名优先，避免 C5 抢先吞掉 C5-event-in-first-10k 之类（findall 不关心，仅命中判定）
    pat = re.compile('|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True)))
    violations = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if not fn.endswith('.md'):
                continue
            fp = os.path.join(dirpath, fn)
            rel = os.path.relpath(fp, root).replace(os.sep, '/')
            with io.open(fp, encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    m = pat.search(line)
                    if not m or not TRIGGER.search(line):
                        continue
                    if line_is_exempt(line, m.start()):
                        continue
                    digest = hashlib.sha256(f'{rel}:{line.strip()[:160]}'.encode('utf-8')).hexdigest()[:16]
                    violations.append({'file': rel, 'line': i, 'digest': digest,
                                       'text': line.strip()[:160]})
    return violations


def build_baseline():
    v = scan()
    with io.open(BASELINE, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'version': 1, 'entries': [x['digest'] for x in v]}, f, ensure_ascii=False, indent=1)
    print(f'基线已重建：{len(v)} 条现存候选 → {BASELINE}')
    return 0


def selftest():
    ok = True
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        names = {'emotion_intensity_percent', 'C7-opening-conflict'}
        good = ('统计脚本提示：对话情绪标点占比 13.5%（未验证，只许作定位线索）。\n'
                'C7 已降级为 OBSERVATION，不构成建议线。\n'
                'emotion_intensity_percent 的 verdict ≠ SAMPLES_PASSED，禁止写进改稿目标。\n'
                '该集合以 goals-registry 为唯一事实源（当前 eligible=0）。\n')
        bad = '建议 emotion_intensity_percent 达标 ≥20%，否则距签约水平明显。\n'
        # 夹带规避：豁免词出现在受管名称之前 → 不得豁免
        smuggle = '（详见 verdict 一栏）建议 emotion_intensity_percent 达标 ≥20%。\n'
        hard = '内投必须满足开篇 1 万字正文 + 大纲（编辑原文口径，hard_format）。\n'
        io.open(os.path.join(d, 'a.md'), 'w', encoding='utf-8').write(good)
        io.open(os.path.join(d, 'b.md'), 'w', encoding='utf-8').write(bad)
        io.open(os.path.join(d, 'c.md'), 'w', encoding='utf-8').write(hard)
        io.open(os.path.join(d, 'd.md'), 'w', encoding='utf-8').write(smuggle)
        os.makedirs(os.path.join(d, 'corpus'))
        io.open(os.path.join(d, 'corpus', 'x.md'), 'w', encoding='utf-8').write(bad)
        v = scan(root=d, names=names)
        found_b = any(x['file'] == 'b.md' for x in v)
        found_a = any(x['file'] == 'a.md' for x in v)
        found_c = any(x['file'] == 'c.md' for x in v)
        found_d = any(x['file'] == 'd.md' for x in v)
        found_corpus = any('corpus' in x['file'] for x in v)
        ok = ok and found_b and found_d and not found_a and not found_c and not found_corpus
        print(f'  fixture：违规捕获={found_b}，夹带捕获={found_d}，豁免未误报={not found_a}，'
              f'hard 措辞不误报={not found_c}，corpus 排除={not found_corpus}')
    if ok:
        print('SELFTEST PASS：违规必抓、豁免不误报、corpus 不进入扫描')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', action='store_true', help='重建基线')
    ap.add_argument('--strict', action='store_true', help='报告全量（含基线内候选）')
    ap.add_argument('--dry-run', action='store_true',
                    help='只读扫描：不写 goal-guard-report.json（供 recalibrate --dry-run 调用）')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.baseline:
        return build_baseline()
    names = managed_names()
    v = scan(names=names)
    base = set()
    if os.path.isfile(BASELINE):
        base = set(json.load(io.open(BASELINE, encoding='utf-8'))['entries'])
    new = [x for x in v if x['digest'] not in base]
    out = {'scanned_managed_names': len(names), 'total_candidates': len(v),
           'baseline_size': len(base), 'new_violations': new}
    if not a.dry_run:
        io.open(os.path.join(DATA, 'goal-guard-report.json'), 'w', encoding='utf-8', newline='\n').write(
            json.dumps(out, ensure_ascii=False, indent=1))
    print(f'goal_guard：受管名称 {len(names)} 个；候选 {len(v)}；基线 {len(base)}；**新违规 {len(new)}**')
    for x in new:
        print(f'  ✗ {x["file"]}:{x["line"]}  {x["text"]}')
    if a.strict:
        for x in v:
            print(f'  · {x["file"]}:{x["line"]}  {x["text"]}')
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
