#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verified_metrics.py — 把「已通过判别力阶梯」的指标接到任意稿子上

为什么需要这个工具（2026-11-09）：
  判别力报告回答的是「这个指标能不能区分签约/未签约」，但它不回答
  「我手上这本稿子在这条指标上处在什么位置」。以前要靠人工去翻 JSON
  抄阈值、再去跑探针、再心算——三步都可能抄错，而且抄错了没人发现。

  本工具只做一件事：读 goals-registry / discrimination-report 里
  verdict == SAMPLES_PASSED_PENDING_LEDGER 的条目，把它们的操作点
  原样搬过来，对目标稿件逐章算值并给出站位。**它不作签约判断**，
  也不给「合格/不合格」——只报「低于/高于某条已验证操作点」这一事实。

设计约束（写死）：
  1. 只读：不写报告、不改注册表。
  2. 阈值来源必须是报告里的 strict_point，不得在代码里另写常量。
  3. 每条指标必须同时打印它的 validity_threats（若报告里有）——
     没有威胁说明的指标，视为未说明，明确报出来。
  4. 退出码永远是 0（这是测量工具，不是闸门）；判定由人做。

用法:
  python -X utf8 verified_metrics.py --book works/边镇小吏
  python -X utf8 verified_metrics.py --book works/顶职 --json out.json
  python -X utf8 verified_metrics.py --book ... --platform zongheng
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import statistics as st
import sys

try:
    '⚠·—≥≤'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')
REGISTRY = os.path.join(DATA, 'goals-registry.json')
PASSED = 'SAMPLES_PASSED_PENDING_LEDGER'

# 指标名 → 探针模块 + 调用方式。新增指标必须在这里显式登记，
# 不允许「猜一个模块名」——猜错会静默算出 None。
WIRING = {
    'emotion_intensity_percent': {'module': 'mood_probe', 'fn': 'probe_chapter'},
    'tail_burst': {'module': 'mood_probe', 'fn': 'probe_chapter'},
    'rhetorical_questions': {'module': 'mood_probe', 'fn': 'probe_chapter'},
    'short_ratio_at_chapter_end': {'module': 'mood_probe', 'fn': 'probe_chapter'},
}


def load_module(name):
    path = os.path.join(HERE, f'{name}.py')
    spec = importlib.util.spec_from_file_location(f'_vm_{name}', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def passed_metrics(platform=None):
    """从注册表取「已过阶梯」的条目，并回查到报告里拿操作点与威胁说明。"""
    if not os.path.isfile(REGISTRY):
        print(f'[ERROR] 缺少注册表：{REGISTRY}', file=sys.stderr)
        return []
    reg = json.load(io.open(REGISTRY, encoding='utf-8'))
    out = []
    for e in reg.get('entries', []):
        if e.get('verdict') != PASSED:
            continue
        if platform and e.get('platform') != platform:
            continue
        rep_path = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                                e['platform'], 'harness', 'discrimination-report.json')
        rep_path = os.path.join(PLATFORMS_ROOT, e['platform'], 'harness',
                                'discrimination-report.json')
        rep = json.load(io.open(rep_path, encoding='utf-8')) if os.path.isfile(rep_path) else {}
        m = next((x for x in rep.get('metrics', []) if x['metric'] == e['name']), None)
        if not m:
            continue
        # 与注册表同口径：有同框子集就以同框为准
        eff = m.get('same_frame_subset') or m
        pt = (eff.get('threshold_candidates') or {}).get('strict_point')
        if not pt:
            continue
        out.append({
            'id': e['id'], 'platform': e['platform'], 'name': e['name'],
            'direction': (eff.get('threshold_candidates') or {}).get('direction'),
            'threshold': pt['threshold'], 'tpr': pt.get('tpr'), 'fpr': pt.get('fpr'),
            'fpr_upper95': pt.get('fpr_upper95'),
            'same_frame': e.get('same_frame'),
            'validity_threats': m.get('validity_threats') or [],
            'blockers': e.get('blockers') or [],
        })
    return out


def chapter_files(book):
    body = os.path.join(book, '正文')
    d = body if os.path.isdir(body) else book
    return sorted(glob.glob(os.path.join(d, '*.md')))


def measure(book, spec):
    fn = load_module(spec['module'])
    d = os.path.join(book, '正文')
    target = d if os.path.isdir(d) else book
    probe = getattr(fn, spec['fn'])
    r = probe(target)
    if not r:
        return None
    vals = [(x['file'], x[spec['name']]) for x in r['results'] if x.get(spec['name']) is not None]
    if not vals:
        return None
    return vals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', required=True, help='稿件目录（含 正文/ 或直接放 .md）')
    ap.add_argument('--platform', help='只看某平台的指标')
    ap.add_argument('--json', help='把结果写到该 JSON 文件')
    a = ap.parse_args()

    specs = passed_metrics(a.platform)
    result = {'book': os.path.basename(os.path.normpath(a.book)),
              'measured': [], 'note': ('本工具只报「相对已验证操作点的站位」，'
                                       '不作签约判断，也不判合格。')}
    if not specs:
        print('没有已通过判别力阶梯的指标（goals-registry 里 verdict 全不是 '
              + PASSED + '）。这不是错误，是当前事实。')
        return 0

    print(f'=== {result["book"]}：对照已验证指标 ===')
    for spec in specs:
        if spec['name'] not in WIRING:
            print(f'  [跳过] {spec["name"]}：未在本工具的 WIRING 表登记探针')
            continue
        vals = measure(a.book, WIRING[spec['name']] | {'name': spec['name']})
        if vals is None:
            print(f'  [跳过] {spec["name"]}：探针无输出')
            continue
        mean = st.mean(v for _, v in vals)
        lo = sum(1 for _, v in vals if v < spec['threshold'])
        direction = spec['direction']
        if direction == 'neg_lower':
            below = lo
            verdict_line = ('低于门槛的章节：' +
                            (f'{below}/{len(vals)}' if below else '0'))
        else:
            below = len(vals) - lo
            verdict_line = (f'高于门槛的章节：{below}/{len(vals)}')
        print(f'\n  -- {spec["name"]}（{spec["platform"]}，'
              f'{"同框 " + spec["same_frame"] if spec["same_frame"] else "全样本"}）')
        print(f'     操作点：{"低于" if direction == "neg_lower" else "高于"} '
              f'{spec["threshold"]} 判「命中」；TPR {spec["tpr"]} / '
              f'FPR {spec["fpr"]}（95% 上界 {spec["fpr_upper95"]}）')
        print(f'     本稿：{len(vals)} 章，均值 {mean:.1f}，{verdict_line}')
        for f, v in vals:
            mark = '↓' if (v < spec['threshold']) == (direction == 'neg_lower') else ' '
            print(f'        {mark} {f[:26]:<28}{v:>7.1f}')
        for t in spec['validity_threats']:
            print(f'     ⚠ {t}')
        if not spec['validity_threats']:
            print('     ⚠ 报告未给出该指标的有效性威胁说明——按未知风险处理')
        if spec['blockers']:
            print(f'     [] 注册表 blockers：{"；".join(spec["blockers"])}')
        result['measured'].append({
            'metric': spec['name'], 'platform': spec['platform'],
            'threshold': spec['threshold'], 'direction': direction,
            'chapters': len(vals), 'mean': round(mean, 2),
            'below_threshold': below, 'per_chapter': [{'file': f, 'value': v} for f, v in vals],
            'validity_threats': spec['validity_threats'], 'blockers': spec['blockers'],
        })

    print('\n注意：以上是相对已通过统计检验的操作点的站位，不是签约预测。'
          '\n      该指标可被表面改写刷高，按它改稿必须同时人工读一遍。')
    if a.json:
        io.open(a.json, 'w', encoding='utf-8').write(
            json.dumps(result, ensure_ascii=False, indent=1))
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
