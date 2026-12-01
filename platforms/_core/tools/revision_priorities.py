#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""revision_priorities.py — 给任意稿件排出「先改哪一维」的优先级清单

为什么需要这个工具（2026-11-09）：
  `separation_model.py` 证明「这些指标合起来能分开签约/未签约」，
  但它给的是**全拟合系数**——文档里反复强调「不能当改稿目标」，
  因为样本一换，系数方向就可能换。于是出现一个空缺：
  **除了全拟合系数，我们没有第二个可执行的东西。**

  本工具补上这一环：
    1. 用留一书本的模型算**反事实效应**——把某一维挪到「另一类的典型值」，
       P(签约) 会变多少；
    2. 再算本稿在这一维上**离签约中位有多远**（按该维离散度归一化）；
    3. 两者相乘 = 优先级。

  与「全拟合系数」的区别：
    * 每个数都来自没见过这本书的模型；
    * 每一行都带**目标值**（该维签约书的典型值），可据此改；
    * 优先级已按效应量加权，不会让无所谓的维度占头名。

**硬边界（必须连同结果一起说）：**
  * 这是 signed vs unsigned 的对照，**不是 signed vs rejected**。
  * 模型 LOBO AUC 0.967 / p=0.0099（49 本 / 69 维），但**尚未通过晋级门槛**，
    注册表 eligible = 0。所以本工具输出的是**定位线索**，不是达标线。
  * 任何按它改稿的动作都必须人工读一遍：模型分不清「真的吵起来了」
    和「把句号改成感叹号」。
  * 本工具只读稿件、只写自己的报告，不改稿。

用法:
  python revision_priorities.py --book works/边镇小吏
  python revision_priorities.py --book ... --json out.json
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import sys

try:
    '·⚠—≥≤Δ'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)
DATA = os.path.join(CORE, 'data')
MODEL_REPORT = os.path.join(DATA, 'separation-model-zongheng.json')


def _load(name):
    path = os.path.join(HERE, f'{name}.py')
    spec = importlib.util.spec_from_file_location(f'_rp_{name}', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def book_values(book_dir, mods):
    """算一本稿子的指标向量（与模型同源）。"""
    sm = mods['separation_model']
    body = os.path.join(book_dir, '正文')
    target = body if os.path.isdir(body) else book_dir
    return sm.book_metrics(target, mods['probes'])


def _detect_book_platform(book_dir):
    st_path = os.path.join(book_dir, '_pipeline', 'state.json')
    if not os.path.isfile(st_path):
        return ''
    try:
        with io.open(st_path, encoding='utf-8') as f:
            st_doc = json.load(f)
        return str(st_doc.get('platform') or '').strip().lower()
    except Exception:
        return ''


def _infer_model_platform(model_report_path, report):
    explicit = str((report or {}).get('platform') or '').strip().lower()
    if explicit:
        return explicit
    base = os.path.basename(model_report_path).lower()
    for cand in ('zongheng', 'qimao', 'fanqie'):
        if cand in base:
            return cand
    return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', required=True, help='稿件目录（含 正文/ 或直接放 .md）')
    ap.add_argument('--model-report', default=MODEL_REPORT,
                    help='separation_model.py 产出的 JSON（含反事实效应）')
    ap.add_argument('--platform', default='',
                    help='显式指定目标书所属平台（默认从 _pipeline/state.json 读取）')
    ap.add_argument('--strict', action='store_true',
                    help='目标书平台与模型训练平台不一致时以退出码 2 阻断')
    ap.add_argument('--top', type=int, default=12, help='列出前 N 维')
    ap.add_argument('--json', help='把结果写到该 JSON 文件')
    a = ap.parse_args()

    if not os.path.isfile(a.model_report):
        print(f'[ERROR] 缺少模型报告：{a.model_report}\n'
              f'        先跑 separation_model.py --perms 100 --json {MODEL_REPORT}',
              file=sys.stderr)
        return 2
    with io.open(a.model_report, encoding='utf-8') as f:
        report = json.load(f)
    effects = report.get('counterfactual_effects')
    if not effects:
        print('[ERROR] 模型报告里没有 counterfactual_effects（请用新版 separation_model.py 重跑）',
              file=sys.stderr)
        return 2
    if any('scale' not in e for e in effects):
        print('[ERROR] counterfactual_effects 缺少 scale 字段，无法归一化差距。\n'
              '        旧版模型报告没有这个字段；请用新版 separation_model.py 重跑模型。',
              file=sys.stderr)
        return 2

    book_platform = (a.platform or _detect_book_platform(a.book) or '').strip().lower()
    model_platform = _infer_model_platform(a.model_report, report)
    cross_platform_warning = ''
    if book_platform and model_platform and book_platform != model_platform:
        cross_platform_warning = (
            f'⚠ 跨平台提示：本模型基于 `{model_platform}` 语料（{os.path.basename(a.model_report)}），'
            f'目标书平台为 `{book_platform}`；跨平台均值与优先级方向仅供参考，'
            f'切勿直接套用（加 `--strict` 可阻断此调用）。'
        )
        if a.strict:
            print(f'[ERROR] {cross_platform_warning}', file=sys.stderr)
            return 2

    sm = _load('separation_model')
    probes = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
              _load('ai_tell_probe'), _load('prose_metrics'))
    mods = {'separation_model': sm, 'probes': probes}

    values = book_values(a.book, mods)
    if not values:
        print(f'[ERROR] 读不到稿件指标：{a.book}', file=sys.stderr)
        return 2

    ranked = sm.revision_priorities(effects, values)

    print(f'=== 改稿优先级：{os.path.basename(os.path.normpath(a.book))} ===')
    if cross_platform_warning:
        print(cross_platform_warning)
    print(f'模型：{report.get("n_books")} 本 / {report.get("n_features")} 维 / '
          f'LOBO AUC {report.get("lobo_auc"):.3f} / 置换 p={report.get("permutation_p"):.4f}')
    print()
    print(f'{"维度":<26}{"当前":>10}{"签约中位":>10}{"归一差距":>10}'
          f'{"效应ΔP":>9}{"优先级":>9}  方向')
    for r in ranked[:a.top]:
        print(f'{r["feature"]:<26}{r["current"]:>10.2f}{r["target"]:>10.2f}'
              f'{r["normalized_gap"]:>10.2f}{r["mean_abs_prob_shift"]:>9.3f}'
              f'{r["priority"]:>9.4f}  {r["direction"]}')

    if not ranked:
        print('（本稿在模型覆盖的维度上没有可比数据）')

    print()
    print('怎么读这份清单：')
    print('  * 「归一差距」= 离签约书典型值有多远（已按该维离散度归一）')
    print('  * 「效应ΔP」= 把这一维挪到未签约典型值时 P(签约) 的平均变化')
    print('  * 「优先级」= 两者相乘 → 先改差距大且影响大的')
    print()
    if cross_platform_warning:
        print(cross_platform_warning)
    print('边界：这是 signed vs unsigned 的定位线索，**不是达标线**；')
    print('      模型尚未通过晋级门槛（注册表 eligible=0），晋级还需真实投稿账本回校与人工批准。')
    print('      改稿后必须人工读一遍——模型分不清「真吵起来」和「把句号改成感叹号」。')

    if a.json:
        out = {
            'book': os.path.basename(os.path.normpath(a.book)),
            'book_platform': book_platform,
            'model_platform': model_platform,
            'cross_platform_warning': cross_platform_warning,
            'model_report': os.path.abspath(a.model_report),
            'model': {
                'n_books': report.get('n_books'),
                'n_features': report.get('n_features'),
                'lobo_auc': report.get('lobo_auc'),
                'permutation_p': report.get('permutation_p'),
            },
            'priorities': ranked,
            'note': ('定位线索，不是达标线。signed vs unsigned 语义；'
                     '模型未通过晋级门槛，晋级需账本回校与人工批准。'),
        }
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
