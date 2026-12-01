#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chapter_targets.py — 把「哪一章」细化成「哪几段对白」的可执行清单

## 为什么需要这个（2026-11-11）

用户的目标是「**人只进行投稿操作**」。但流水线停在 P3：
工具能说「第003章 emo_d 0.114 偏低」，**说不出该改哪一段**，
于是人必须自己读完整章去找。

本工具把最后这一步也变成算术：

    emo_d = 带「！？」的对白段数 / 对白段数

所以「要把这一章的 emo_d 提到下界」，只需要知道
**`ceil(下界 × 对白段数) − 现有带标记段数` 段**被改动。
本工具列出那些**当前没有「！？」的对白段**，逐条给出 file:line，
并算出「改这一段会把本章 emo_d 从 X 推到 Y」。

## 它**不**声称什么（极重要）

1. **不声称「改这几段就能签约」。** 段落级归因已被证伪：
   删一段的最大 ΔP 是 0.0501，低于噪声地板 0.13（见
   `passage-attribution-findings.md`）。
2. **不声称「加了感叹号就是好对白」。** 它只做**算术**：
   把这一章的比值推过下界需要几段。改不改、怎么改，是作者的事。
3. **不评价文学质量。** 句子层 17 条判据在退稿稿与存稿上的命中密度
   比值是 1.04，两遍共同命中的 6 处全是误报——机器判「写得好不好」
   会稳定地判错（见 `craft-recall-dingzhi-2026-11-10.md`）。

## 输出

每条目标：章节 + 行号 + 原文 + 「本章 emo_d X → Y（改这一段）」。
以及一个**必须做几步**的汇总：要过下界，最少要改几段。

用法：
    python chapter_targets.py --book "F:/小说/works/顶职"
    python chapter_targets.py --book ... --json out.json --top 12
    python chapter_targets.py --selftest
"""
import argparse
import glob
import importlib.util
import io
import json
import math
import os
import re
import sys

try:
    '·—≥≤→←⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

EMOTION = re.compile(r'[！？]')
DIALOG = ('“', '「', '"')


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_ct_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _book_root(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')


def is_dialog(p):
    return any(q in p for q in DIALOG)


def is_label_only(p):
    """这一段是不是**只在引号里放了短标签**（没有真台词）。

    2026-11-11 验证 F-07：`chapter_targets` 的清单里有 3/45 条是
    `“…压在『十月十四日』上”` 这种**纯叙述引用**。
    给它加「！」只会提高 emo_d，不改任何台词——把它标出来，
    免得作者照着清单干这种傻事。
    """
    segs = [m.group(1).strip() for m in QUOTED.finditer(p)]
    if not segs:
        return False
    return all(len(s) <= 6 and not re.search(r'[。！？，…]', s) for s in segs)


def chapter_paragraphs(path):
    """[(lineno, text)]，跳过空行与标题。行号 = 文件真实行号（1-based）。"""
    out = []
    with io.open(path, encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            out.append((i, s))
    return out


def analyze_chapter(path):
    """一章的对白段统计 + 可改目标。"""
    paras = chapter_paragraphs(path)
    dialog = [(ln, t) for ln, t in paras if is_dialog(t)]
    marked = [(ln, t) for ln, t in dialog if EMOTION.search(t)]
    plain = [(ln, t) for ln, t in dialog if not EMOTION.search(t)]
    n = len(dialog)
    return {
        'file': os.path.basename(path),
        'paragraphs': len(paras),
        'dialog_paragraphs': n,
        'marked': len(marked),
        'emo_d': round(len(marked) / n, 4) if n else 0.0,
        'plain_dialog': [{'line': ln, 'text': t} for ln, t in plain],
    }


def targets_for(book, lower_bound, top=12):
    """列出**该改哪几段**。

    挑选顺序（透明、可复现，不含主观判断）：
      1. 章节 emo_d 越低，先改那一章
      2. 章内按**行号顺序**（不做「哪句更好」的排序——那是文学判断）
      每段给出：加上一个标记后，本章 emo_d 变成多少。
    """
    root = _book_root(book)
    chapters = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        info = analyze_chapter(path)
        if info['dialog_paragraphs']:
            info['gap'] = round(max(0.0, lower_bound - info['emo_d']), 4)
            chapters.append(info)

    chapters.sort(key=lambda c: (-c['gap'], c['file']))
    out = []
    for ch in chapters:
        if ch['gap'] <= 0:
            continue
        n = ch['dialog_paragraphs']
        need = max(0, math.ceil(lower_bound * n) - ch['marked'])
        if need <= 0:
            continue
        out.append({
            'chapter': ch['file'],
            'emo_d': ch['emo_d'],
            'gap': ch['gap'],
            'dialog_paragraphs': n,
            'marked': ch['marked'],
            'paragraphs_needed': need,
            'targets': [],
        })
        marked = ch['marked']
        for item in ch['plain_dialog']:
            if len(out[-1]['targets']) >= need:
                break
            marked += 1
            out[-1]['targets'].append({
                'line': item['line'],
                'text': item['text'],
                # **算术**，不是预测：改这一段后本章比值的精确值
                'emo_d_after': round(marked / n, 4),
                # 这一段是不是只在引号里放了短标签（加标点没用，得真加台词）
                'label_only': is_label_only(item['text']),
            })
    return out[:top], chapters


def evaluate_book(book, top=12):
    dg = _load('density_gate')
    bounds = dg.signed_bounds()
    if not bounds:
        return {'error': '校准集不可用'}
    den = dg.book_density(book)
    if not den:
        return {'error': '读不到稿件'}
    group, reason = dg.classify(den, bounds)
    elo = bounds['emo_d'][0]

    out = {
        'book': os.path.basename(os.path.normpath(book)),
        'group': group,
        'reason': reason,
        'density': den,
        'lower_bound': round(elo, 4),
        'bounds_n_signed': bounds['n_signed'],
        'actionable': group in ('C',),
        'chapters': [],
        'note': ('本清单只做**算术**：把某章的对白比值推过下界需要改几段。'
                 '它不评价这些段写得好不好，也不声称改了就一定能签约。'
                 '段落级归因已被证伪（ΔP 0.0501 < 噪声地板 0.13）。'),
    }
    if group != 'C':
        if group == 'E':
            why = '在区间内，没有要改的。'
        elif group == 'A':
            why = ('A 组是「对白过密」（dlg 高于上界）。**这一侧没有机械目标**：'
                   '要降 dlg 得把对白段并进叙述或删掉，那是**结构性重写**，'
                   '不是加标点能解决的。工具在此止步——它不能替你决定删哪段戏。')
        elif group == 'B':
            why = ('B 组是「对白过疏」（dlg 低于下界）。同样没有机械目标：'
                   '要提 dlg 得新增对白段或把叙述改写成对话，'
                   '那是**补写**，工具不能替你编台词。')
        else:
            why = '本工具只覆盖 C 组。'
        out['why_not_actionable'] = f'当前判定 {group}——{why}'
        # A/B 组仍然可以给出「差多少」，只是不给「改哪段」
        if group in ('A', 'B'):
            dlo, dhi = bounds['dlg']
            target = dhi if group == 'A' else dlo
            n = den['paragraphs']
            have = den['dialog_paragraphs']
            # 算术：要越过 target，对白段数需要变成多少
            want = (math.floor(target * n) if group == 'A'
                    else math.ceil(target * n))
            out['quantified_gap'] = {
                'metric': 'dlg',
                'current': round(den['dlg'], 4),
                'target': round(target, 4),
                'paragraphs_total': n,
                'dialog_paragraphs_now': have,
                'dialog_paragraphs_needed': want,
                'delta_paragraphs': want - have,
                'note': ('这是**算术**：要让 dlg 越过目标值，对白段数需要变成多少。'
                         '怎么改（并段/拆段/删戏/补台词）不在本工具能力内。'),
            }
        return out

    chs, all_ch = targets_for(book, elo, top)
    out['chapters'] = chs
    # `all_ch` 是**所有**章（含未低于下界的），它没有 paragraphs_needed 字段；
    # 需要改动的段数只在 `chs`（低于下界且算出了目标的那几章）里。
    out['total_threshold_paragraphs'] = sum(c['paragraphs_needed'] for c in chs)
    out['chapter_count_below'] = len(chs)
    return out


def render(rep):
    if 'error' in rep:
        print(f"  错误：{rep['error']}")
        return
    d = rep['density']
    print(f"=== 可改目标：{rep['book']} ===")
    print(f"  dlg={d['dlg']:.3f}  emo_d={d['emo_d']:.3f}  判定 {rep['group']}")
    print(f"  下界（签约书 emo_d 最小值，去极值后）：{rep['lower_bound']}"
          f"（{rep['bounds_n_signed']} 本签约书）")
    print()
    if not rep['actionable']:
        print(f"  {rep.get('why_not_actionable', '')}")
        q = rep.get('quantified_gap')
        if q:
            print()
            print(f"  dlg {q['current']:.4f} → 目标 {q['target']:.4f}"
                  f"（{q['paragraphs_total']} 段中现有 {q['dialog_paragraphs_now']} 段对白）")
            print(f"  要让 dlg 越过目标，对白段需要变成 "
                  f"**{q['dialog_paragraphs_needed']} 段**（{q['delta_paragraphs']:+d}）")
            print(f"  {q['note']}")
        return
    print(f"  低于下界的章：{rep['chapter_count_below']} 章")
    print(f"  要全部推过下界，最少需改动："
          f"**{rep['total_threshold_paragraphs']} 段对白**")
    print()
    for ch in rep['chapters']:
        if not ch['targets']:
            continue
        print(f"  {ch['chapter']}  emo_d={ch['emo_d']:.3f}"
              f"（差 {ch['gap']:.3f}）  对白 {ch['dialog_paragraphs']} 段"
              f"  需改 {ch['paragraphs_needed']} 段")
        for t in ch['targets']:
            tag = '  ⚠纯标签段（加标点没用，得真加台词）' if t.get('label_only') else ''
            print(f"    L{t['line']:<5} 「{t['text'][:46]}」{tag}")
            print(f"           改这一段 → 本章 emo_d {ch['emo_d']:.3f} → {t['emo_d_after']:.3f}")
        print()
    print('  ⚠ **纯标点即可翻组**（实测，2026-11-12）：在引号内插入 40 个「！」'
          '（零字改动）就能把《顶职》从 C 推过下界到 E。')
    print('    所以下面这份清单如果被机械执行（只加标点），'
          '判定会变好而稿件不会变好。')
    print('    **本工具无法区分「真改台词」与「加标点」**——'
          '需要在提交前用 diff 校验拒绝纯标点改动。')
    print()
    print('    对照：59 本签约书里只有 1 本 emo_d 低于下界'
          '（《我有一座随身农场》0.040，比第二低的低 6.6 倍），'
          '而它下一本就回到 0.266——真正签下来的书靠的是对白本身有冲突，不是标点。')
    print()
    print('  边界：')
    for line in rep['note'].split('。'):
        if line.strip():
            print(f'    {line.strip()}。')


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    # 对白判定
    c(is_dialog('“一。”'), '全角引号应对白')
    c(is_dialog('他说“好”。'), '段中引号应对白')
    c(is_dialog('「一」'), '直角引号应对白')
    c(is_dialog('他说"好"'), '半角引号应对白')
    c(not is_dialog('两句。'), '无引号不算对白')

    # 标记判定
    c(bool(EMOTION.search('“好！”')), '感叹号应算标记')
    c(bool(EMOTION.search('“好？”')), '问号应算标记')
    c(not EMOTION.search('“好。”'), '句号不算标记')

    # 算术：8 段对白、2 段带标记，下界 0.5 → 需要 ceil(4)-2 = 2 段
    n, marked, lo = 8, 2, 0.5
    need = max(0, math.ceil(lo * n) - marked)
    c(need == 2, f'需要改的段数应是 2，实际 {need}')
    c(round((marked + need) / n, 4) >= lo, '改完之后应达到下界')
    c(round((marked + need - 1) / n, 4) < lo, '少改一段应达不到下界')

    if ok:
        print('SELFTEST PASS：对白/标记判定、达标段数算术')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--json')
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')

    rep = evaluate_book(a.book, a.top)
    render(rep)
    if a.json and 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
