#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""three_way_compare.py — 三维对照：文学 / 签约网文 / 未签网文

为什么需要第三组（2026-11-09，用户指示「多看看文学作品怎么写的」）：
  在此之前只有两组：签约网文 vs 未签网文。两组共享同一套网文语法，
  所以任何差异只说明「网文内部谁更讨平台喜欢」，说明不了
  「写作水平的高线在哪」。加一组公版文学（鲁迅/老舍/郁达夫/萧红）后，
  才能看出哪些维度是「文学 vs 网文」的分野、哪些是「签约 vs 未签」的分野。

**这两件事会打架。** 实测：文学作品的比喻密度、破折号密度都远高于
签约网文——如果照着文学样本改，在这两个维度上会离签约更远。
所以本工具的核心输出不是「文学最好」，而是三维站位表：
  1. 文学与签约**同向** → 可以作为改稿方向（三组中演示稿最差的那端就是缺口）
  2. 文学与签约**反向** → 不能拿文学当目标，要走网文的路子
  3. 三者接近 → 说明这一维不是分野点

用法:
  python three_way_compare.py --book works/边镇小吏
  python three_way_compare.py --book ... --json out.json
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
    '·⚠—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)

LITERARY = os.path.join(CORE, 'corpus', 'literary_pd_release')
LITERARY_QA = os.path.join(CORE, 'data', 'literary-corpus-qa.json')
POS = os.path.join(PLATFORMS, 'zongheng', 'corpus', 'positive_store')
NEG = os.path.join(PLATFORMS, 'zongheng', 'corpus', 'negative_unsigned')


def gated_literary_root(corpus_root=None, qa_path=None):
    """返回可用于比较的文学语料目录；QA 未通过或与语料不对应时返回 None。

    文学语料若仍含页眉/版权/异文，任何「文学中位数」都在测模板文本。
    所以比较器必须先读独立 QA 报告，且报告必须明确 passed 且指向同一目录。
    """
    corpus_root = corpus_root or LITERARY
    qa_path = qa_path or LITERARY_QA
    if not os.path.isdir(corpus_root) or not os.path.isfile(qa_path):
        return None
    try:
        with io.open(qa_path, encoding='utf-8') as f:
            qa = json.load(f)
    except (OSError, ValueError):
        return None
    if not qa.get('passed'):
        return None
    reported = qa.get('root')
    if reported and os.path.normcase(os.path.abspath(reported)) != \
            os.path.normcase(os.path.abspath(corpus_root)):
        return None
    return corpus_root


def _load(name):
    spec = importlib.util.spec_from_file_location(f'_tw_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def measure(book_dir, mods):
    cp, ap, pm = mods
    # 稿件通常把章节放在 正文/ 下，探针按「目录里直接有 .md」实现；
    # 传给探针前先解析正文目录，否则 --book 指向书目录时会读不到。
    body = os.path.join(book_dir, '正文')
    target = body if os.path.isdir(body) else book_dir
    c = cp.probe_chapter(target)
    a = ap.probe_chapter(target)
    p = pm.book_metrics(target)
    if not c or not a:
        return None
    return {
        'psych_tell_per_1000': c['totals']['psych_tell_per_1000'],
        'simile_per_1000': c['totals']['simile_per_1000'],
        'action_beat_per_1000': c['totals']['action_beat_per_1000'],
        'abstract_per_1000': c['totals']['abstract_per_1000'],
        'speech_tag_ratio': c['totals']['speech_tag_ratio'],
        'bare_speech_tag_ratio': c['totals']['bare_speech_tag_ratio'],
        'dash_per_10k': a['totals']['dash_per_10k'],
        'de_very_adj_per_10k': a['totals']['de_very_adj_per_10k'],
        'sentence_len_sd': a['totals']['sentence_len_sd'],
        'body_part_per_10k': a['totals']['body_part_per_10k'],
        'dialog_pct': p['dialog_pct'] if p else 0.0,
        'max_dialog_run': p['max_dialog_run'] if p else 0,
        'tag_rate': p['tag_rate'] if p else 0.0,
        'short_para_pct': p['short_para_pct'] if p else 0.0,
    }


def group(root, mods):
    out = []
    for d in sorted(glob.glob(os.path.join(root, '*'))):
        if os.path.isdir(d):
            m = measure(d, mods)
            if m:
                out.append((os.path.basename(d), m))
    return out


def direction(lit, signed, unsigned):
    """判定这一维：文学站哪一边。

    唯一有标签的一侧是签约，所以问题只有一个：
    **文学作品的这一维，离签约更近还是离未签约更近？**

      FLAT           签约与未签本身差距 < 基准 15% → 这一维不区分签约与否
      SIGNED_SIDE    文学离签约更近 → 文学可作方向参照
      LITERARY_SIDE  文学离未签更近 → **不要照文学改这一维**

    2026-11-09 两次修正：
      第一版用「文学与签约差 > 未签与签约差」判反了方向；
      第二版按「谁在签约的哪一侧」判，遇到文学和未签同侧但距离不同时仍出错。
      现在的判据只用**距离比**，不含侧向推断。
    """
    base = max(abs(lit), abs(signed), abs(unsigned)) or 1.0
    if abs(signed - unsigned) / base < 0.15:
        return 'FLAT'
    d_signed = abs(lit - signed)
    d_unsigned = abs(lit - unsigned)
    return 'SIGNED_SIDE' if d_signed <= d_unsigned else 'LITERARY_SIDE'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', required=True)
    ap.add_argument('--literary-root',
                    help='已通过 literary_corpus_qa.py 的文学语料目录（默认读 QA 报告放行）')
    ap.add_argument('--json')
    a = ap.parse_args()

    mods = (_load('craft_probe'), _load('ai_tell_probe'), _load('prose_metrics'))
    lit_root = a.literary_root or gated_literary_root()
    if lit_root:
        LIT = group(lit_root, mods)
    else:
        LIT = []
    P = group(POS, mods)
    N = group(NEG, mods)
    D = measure(a.book, mods)
    if not D:
        print(f'[ERROR] 读不到稿件：{a.book}', file=sys.stderr)
        return 2
    if not LIT:
        print('[WARN] 文学语料未通过 QA 或不存在：先跑 literary_corpus_qa.py 放行',
              file=sys.stderr)

    keys = list(D.keys())
    rows = []
    print(f'== 三维对照：文学 {len(LIT)} 部 / 签约 {len(P)} 本 / 未签 {len(N)} 本 / 本稿 1 部 ==')
    print(f"{'指标':<24}{'文学':<10}{'签约':<10}{'未签':<10}{'本稿':<10}{'关系':<14}{'本稿站位'}")
    for k in keys:
        lv = st.median([m[k] for _, m in LIT]) if LIT else 0.0
        pv = st.median([m[k] for _, m in P]) if P else 0.0
        nv = st.median([m[k] for _, m in N]) if N else 0.0
        dv = D[k]
        rel = direction(lv, pv, nv)
        # 本稿离哪边更近
        dp, dn = abs(dv - pv), abs(dv - nv)
        pos_txt = '签约侧' if dp < dn else ('未签侧' if dn < dp else '中间')
        print(f'{k:<24}{lv:<10.2f}{pv:<10.2f}{nv:<10.2f}{dv:<10.2f}{rel:<14}{pos_txt}')
        rows.append({'metric': k, 'literary': round(lv, 3), 'signed': round(pv, 3),
                     'unsigned': round(nv, 3), 'book': round(dv, 3),
                     'relation': rel, 'book_position': pos_txt})

    print()
    print('关系释义（全部为描述性距离，不是改稿建议）：')
    print('  SIGNED_SIDE   文学中位数离签约中位数更近')
    print('  LITERARY_SIDE 文学中位数离未签中位数更近')
    print('  FLAT          签约与未签两组中位数本身差距 < 基准 15%，这一维不区分')
    print()
    print('注意：本工具只做三维站位，不判定「哪一边是好的」，也不产生改稿方向。')
    print('      文学参照组不是签约标签，禁止并入 discrimination 的正例。')
    print('      中位数未做作者层 bootstrap；单个作者占比可在 QA 报告 summary 查看。')

    if a.json:
        io.open(a.json, 'w', encoding='utf-8').write(json.dumps({
            'book': os.path.basename(os.path.normpath(a.book)),
            'n_literary': len(LIT), 'n_signed': len(P), 'n_unsigned': len(N),
            'rows': rows,
            'note': ('文学参照组（鲁迅/老舍/郁达夫/萧红，公版）不是签约标签；'
                     '它只用来判断「这一维上文学与网文的走向是否一致」。'),
        }, ensure_ascii=False, indent=1))
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
