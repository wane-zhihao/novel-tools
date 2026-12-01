#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_tell_probe.py — 「AI 味」的可测切片（来自公开工具链的规则，用本地配对样本复核）

来源（2026-11-09 市场调研）：
  * cn-antislop（Yi-111-a）— 四层指纹（L0 字面 n-gram / L1 混合骨架 / L2 POS 模板 / 结构）。
    其 `docs/AI味自检清单.md` 给出 5 条硬指标 + 50 个高频词 + 30 个句式套路。
    https://github.com/Yi-111-a/cn-antislop
  * renwei 人味（MAXCUK）— 71 条规则 + 每万字限额（古风/热血题材自动放宽）。
    https://github.com/MAXCUK/renwei
  * humanize-chinese（AfishInLake）— BERT+XGBoost+Rule 三路融合，HC3 AUROC 0.968。
    https://github.com/AfishInLake/humanize-chinese
  * Gx664/AIGC — 本地离线多引擎检测（GLTR/Fast-DetectGPT/Binoculars）。
    https://github.com/Gx664/AIGC

**本工具与上述项目的区别**：它们都回答「这段像不像 AI 写的」；
本工具回答「这条规则在本平台的签约/未签约书之间有没有区分力」。
规则不是照抄就信——每条都要过 local 配对样本，过不了的降级为观察项。

所以本文件只实现**能数出来、且规则本身可复述**的那些，然后交给
discrimination.py 用同框样本检验。检验不通过 ≠ 规则无效，只说明
「在本平台的这批样本上，它不能区分签约与否」。

指标（全部每万 CJK 字）：
  dash_per_10k        破折号「——」密度。清单称之为「最稳健的单一指标」
  de_very_adj_per_10k 「V 得很 A」句式（拉得很长/压得很低）
  body_part_per_10k   身体局部代整体（指尖/掌心/瞳孔/嘴角）
  vague_simile_per_10k 模糊比喻（像是有什么/像是被/某种古老/像灌了）
  sensory_inward_per_10k 感官内观（听见自己/深吸一口气/细密的汗珠/靠在椅背上）
  slop_adverb_per_10k 副词癖（猛地/骤然/缓缓/深吸/渗出/纹丝不动/咬紧牙关/化作/踉跄）
  sound_rhetoric_per_10k 声响修辞（发出一声/爆发出/空气中弥漫）
  ai_default_name_per_10k 模型默认人名（沈砚/陈默/林默/林渊/楚云/杨墨）
  sentence_len_sd    句长标准差（不是每万字，是绝对值；AI 句长偏均匀）
"""
import glob
import io
import os
import re
import statistics as st
import sys

try:
    '·⚠—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

CJK = re.compile(r'[一-鿿]')
CHAPTER = re.compile(r'第(\d{1,4})章')

RULES = {
    'dash_per_10k': '——',

    'de_very_adj_per_10k':
        r'[一-鿿]得很[^。，！？]{1,4}',

    # 身体局部代整体：AI 极爱用「指尖颤抖」「掌心冷汗」「瞳孔一缩」
    'body_part_per_10k':
        r'(?:指尖|掌心|瞳孔|嘴角)',

    # 模糊比喻：不指向具体物象，只制造「好像有什么」的气氛
    'vague_simile_per_10k':
        r'(?:像是有什么|像是被什么|像是被无形|某种古老|像灌了|像一根紧绷)',

    # 感官内观：主角盯着自己身体看，作为过渡
    'sensory_inward_per_10k':
        r'(?:听见自己的?(?:心跳|呼吸)|深吸了?一口气|细密的汗珠|靠在椅背上|'
        r'低头看着自己的?(?:手|鞋尖|脚尖))',

    # 副词癖
    'slop_adverb_per_10k':
        r'(?:猛地|骤然|缓缓|渗出|纹丝不动|若有若无|咬紧牙关|化作|踉跄|扑面而来)',

    # 声响修辞
    'sound_rhetoric_per_10k':
        r'(?:发出一?[声阵]|爆发出一?[声阵]|空气中弥漫)',

    # 模型默认人名（DeepSeek 等模型的命名癖）
    'ai_default_name_per_10k':
        r'(?:沈砚|陈默|林默|林渊|林越|楚云|楚玄风|杨墨|陆沉|陆清漓)',
}

METRIC_KEYS = tuple(RULES) + ('sentence_len_sd',)


def read(path):
    return io.open(path, encoding='utf-8', errors='replace').read()


def chapter_sort_key(path):
    base = os.path.basename(path)
    m = CHAPTER.search(base)
    if m:
        return (0, int(m.group(1)), base)
    m2 = re.search(r'ch(\d+)', base)
    if m2:
        return (1, int(m2.group(1)), base)
    return (2, 0, base)


def metrics(text):
    n = len(CJK.findall(text))
    if not n:
        return None
    out = {'chars': n}
    for key, pat in RULES.items():
        out[key] = round(len(re.findall(pat, text)) / n * 10000, 2)
    sents = [s for s in re.split(r'[。！？…]+', text) if CJK.search(s)]
    lens = [len(CJK.findall(s)) for s in sents]
    out['sentence_len_sd'] = round(st.pstdev(lens), 2) if len(lens) > 1 else 0.0
    out['sentence_len_mean'] = round(st.mean(lens), 2) if lens else 0.0
    return out


def probe_chapter(book_dir):
    files = sorted(glob.glob(os.path.join(book_dir, '*.md')), key=chapter_sort_key)
    if not files:
        return None
    results = []
    for fp in files:
        m = metrics(read(fp))
        if not m:
            continue
        results.append({'file': os.path.basename(fp), **m})
    if not results:
        return None
    agg = {k: round(st.mean(r[k] for r in results), 3) for k in METRIC_KEYS}
    return {'results': results,
            'totals': {'chapters': len(results),
                       'chars': sum(r['chars'] for r in results), **agg}}


def selftest():
    ok = True

    def check(c, msg):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    a = metrics('他的影子拉得很长。')
    check(a['de_very_adj_per_10k'] > 0, '「拉得很长」应命中 V得很A')

    b = metrics('他缓缓转过身。')
    check(b['slop_adverb_per_10k'] > 0, '「缓缓」应命中副词癖')

    c = metrics('他的指尖在发抖。')
    check(c['body_part_per_10k'] > 0, '「指尖」应命中身体局部')

    d = metrics('像是有什么东西在暗处看着他。')
    check(d['vague_simile_per_10k'] > 0, '模糊比喻应命中')

    e = metrics('这账不对。')
    check(e['dash_per_10k'] == 0, f'无破折号应为 0：{e["dash_per_10k"]}')
    f = metrics('他说——这账不对。')
    check(f['dash_per_10k'] > 0, '破折号应命中')

    g = metrics('沈砚走进来。')
    check(g['ai_default_name_per_10k'] > 0, '默认人名应命中')

    h = metrics('他走了。他来了。他坐着。')
    check(h['sentence_len_sd'] == 0.0, f'等长句 sd 应为 0：{h["sentence_len_sd"]}')

    check(metrics('  \n')is None, '空文本应返回 None')

    if ok:
        print('SELFTEST PASS：8 条 AI 味规则 + 句长标准差')
        return 0
    return 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('dirs', nargs='*')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.dirs:
        ap.error('需要目录或 --selftest')
    for d in a.dirs:
        r = probe_chapter(d)
        if not r:
            print(f'[WARN] 无章节：{d}')
            continue
        print(f'== {d}  （{r["totals"]["chars"]} 字）')
        for k in METRIC_KEYS:
            print(f'  {k:<24}{r["totals"][k]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
