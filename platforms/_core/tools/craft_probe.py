#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_probe.py — 「文笔」的可测量切片（余华/江南工法的机器化）

背景（2026-11-09）：
  用户判断「写得好不好」与能否签约强正相关。这个判断在方向上成立，但要变成
  可执行的东西，必须先把「写得好」拆成能数出来的量。本工具只做这个拆解，
  **不声称自己测到了「文笔」**——它测的是若干可计数的写法习惯。

每条指标都对应一条有出处的工法（见 platforms/_core/data/craft-notes-jiangnan-yuhua.md）：

  psych_tell_per_1000   心理直述词密度（感到/觉得/心里/内心/意识到/明白）
                        余华：「让心脏停止跳动，让眼睛睁开」——情绪最重处一句心理都不写。
                        值越低，越接近「用动作写心理」。

  speech_tag_ratio      带「说/道」标签的对话轮 / 全部对话轮
                        ~1/3 的「他说」应换成动作或神态。值越低越接近。

  bare_speech_tag_ratio 只用「他说/她说」这类裸代词标签的比例
                        连续三次以上「他说」会把读者推出去。

  action_beat_per_1000  动作节拍密度（对话之外、含身体动作动词的分句）
                        与心理直述互为反面。

  simile_per_1000       比喻词密度（像/如同/似/仿佛/好比）
                        余华与江南都用比喻，但用得少而准；滥用是 AI 味特征。

  abstract_per_1000     抽象名词密度（命运/尊严/意义/价值/情绪/人生…）
                        抽象词越多，画面越少。

  para_len_cv           段落长度变异系数
                        长短交替产生节奏；全篇等长是模板感来源。

  sent_len_cv           句长变异系数（与 style_probe 同源，此处独立实现以便单测）

设计约束：
  * 只数，不判。任何阈值都必须由 discrimination.py 在配对样本上算出来，
    本文件不写死任何「合格线」。
  * 分母统一用 CJK 字数，避免标点/空白影响跨书可比性。
  * 每个指标必须能被一句可复述的规则解释，否则不进本文件。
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
DIALOG = re.compile(r'[“"「][^”"」]{1,400}[”"」]')
CHAPTER = re.compile(r'第(\d{1,4})章')

# 心理直述：这些词出现，说明作者在「告诉」读者人物的内心，而不是「让读者看见」
PSYCH_TELL = re.compile(
    r'(感到|觉得|心里(?:一沉|一紧|发紧|发凉|明白|清楚|想)|心中|内心|'
    r'意识到|明白了|恍然大悟|心里想|暗自|不由(?:得)?(?:想)|心头)')

# 对话标签：引号外出现「说」「道」
SPEECH_TAG = re.compile(r'说|道')
# 裸代词标签：他/她/那人 + 说/道，后面直接收尾（不带任何状语、动作、神态）。
# 2026-11-09 修：原正则要求 `(?:。|，|：“|:")` 紧跟，而实际文本是
# `他说：“……”`（冒号后是弯引号，不是 ASCII 引号），旧写法永远匹配不上，
# 导致所有书的这个指标恒为 0 —— 一个恒 0 的指标不能进任何对照。
BARE_TAG = re.compile(r'(?:他|她|那人|对方)(?:说|道)(?:。|，|\s*[：:]\s*[“"])')

# 身体动作（余华式「让眼睛睁开」的载体）
ACTION = re.compile(
    r'(把手|手指|指节|指尖|掌心|拳头|膝盖|额|喉咙|眼睛|眼皮|眼珠|'
    r'抬头|低头|点头|摇头|转头|回头|转身|站起|坐下|蹲|弯下|直起|'
    r'走|跑|退|靠|扶|按|拍|推|拉|抓|握|攥|捏|摸|擦|蹭|扔|丢|'
    r'递|接|翻开|合上|撕|折|抖|抖了抖)')

SIMILE = re.compile(r'(像|如同|好似|仿佛|好比|似的)')

ABSTRACT = re.compile(
    r'(命运|尊严|意义|价值|情绪|人生|灵魂|理想|信念|绝望|孤独|痛苦|'
    r'自由|正义|道德|良心|希望|回忆|宿命|本质|境界)')

SENT_SPLIT = re.compile(r'[。！？…]+')


def read(path):
    return io.open(path, encoding='utf-8', errors='replace').read()


def body_lines(text):
    return [l.strip() for l in text.splitlines()
            if l.strip() and not l.lstrip().startswith('#')]


def outside_quotes(line):
    return DIALOG.sub('', line)


def dialogue_turns(text):
    """说话轮：把 “A，”他说，“B” 合并成一轮（与 mood_probe 同一口径）。
    这里独立实现一份，避免 craft_probe 依赖 mood_probe 的私有函数。"""
    split = re.compile(
        '“([^“”\n]{1,100})([，！？…])”'
        '([^“”\n]{0,18}?)，'
        '“([^“”\n]*?)”')
    merged = split.sub(
        lambda m: '“' + m.group(1) + m.group(2) + m.group(4) + '”' + m.group(3),
        text)
    return DIALOG.findall(merged)


def metrics(text):
    n = len(CJK.findall(text))
    if not n:
        return None

    lines = body_lines(text)
    turns = dialogue_turns(text)
    n_turns = len(turns)

    # 带叙述标签的轮：引号外含 说/道
    tagged = 0
    bare = 0
    for line in lines:
        if not DIALOG.search(line):
            continue
        outside = outside_quotes(line)
        # 排除「知道」「道理」等含「道」的词
        cleaned = re.sub(r'知道|道理|道路|难道|味道', '', outside)
        if SPEECH_TAG.search(cleaned):
            tagged += 1
            if BARE_TAG.search(outside):
                bare += 1

    # 动作节拍：非对话行中出现的动作动词分句数
    action_beats = 0
    for line in lines:
        if DIALOG.search(line) and not outside_quotes(line).strip():
            continue                     # 纯对白行，不算叙述节拍
        narr = outside_quotes(line)
        action_beats += len(ACTION.findall(narr))

    paras = [l for l in lines if CJK.findall(l)]
    plens = [len(CJK.findall(p)) for p in paras]
    sents = [s for s in SENT_SPLIT.split(text) if CJK.findall(s)]
    slens = [len(CJK.findall(s)) for s in sents]

    def per1000(count):
        return round(count / n * 10000, 2)

    return {
        'chars': n,
        'dialogue_turns': n_turns,
        'psych_tell_per_1000': per1000(len(PSYCH_TELL.findall(text))),
        'speech_tag_ratio': round(tagged / n_turns, 3) if n_turns else 0.0,
        'bare_speech_tag_ratio': round(bare / tagged, 3) if tagged else 0.0,
        'action_beat_per_1000': per1000(action_beats),
        'simile_per_1000': per1000(len(SIMILE.findall(text))),
        'abstract_per_1000': per1000(len(ABSTRACT.findall(text))),
        'para_len_cv': round(st.pstdev(plens) / st.mean(plens), 3)
                       if len(plens) > 1 and st.mean(plens) else 0.0,
        'sent_len_cv': round(st.pstdev(slens) / st.mean(slens), 3)
                       if len(slens) > 1 and st.mean(slens) else 0.0,
    }


def chapter_sort_key(path):
    base = os.path.basename(path)
    m = CHAPTER.search(base)
    if m:
        return (0, int(m.group(1)), base)
    m2 = re.search(r'ch(\d+)', base)
    if m2:
        return (1, int(m2.group(1)), base)
    return (2, 0, base)


METRIC_KEYS = ('psych_tell_per_1000', 'speech_tag_ratio', 'bare_speech_tag_ratio',
               'action_beat_per_1000', 'simile_per_1000', 'abstract_per_1000',
               'para_len_cv', 'sent_len_cv')


def probe_chapter(book_dir):
    """一本书 → 逐章指标（与 mood_probe.probe_chapter 同构，供 discrimination 复用）。"""
    files = sorted([f for f in glob.glob(os.path.join(book_dir, '*.md'))],
                   key=chapter_sort_key)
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

    # 心理直述：有「感到」应被数到，有「动作」不应
    a = metrics('他感到很累。')
    check(a['psych_tell_per_1000'] > 0, '「感到」应计为心理直述')
    b = metrics('他把手按在桌上。')
    check(b['psych_tell_per_1000'] == 0, '纯动作句不应有心理直述')
    check(b['action_beat_per_1000'] > 0, '动作句应计为动作节拍')

    # 对话标签：纯动作标签不应计入 speech_tag
    c = metrics('“走。”沈括把册子合上。')
    check(c['speech_tag_ratio'] == 0, f'动作标签不该算 speech tag：{c["speech_tag_ratio"]}')
    d = metrics('“走。”沈括说。')
    check(d['speech_tag_ratio'] == 1.0, f'「沈括说」应算 speech tag：{d["speech_tag_ratio"]}')

    # 「知道」里的道不算标签
    e = metrics('“我知道。”沈括。')
    check(e['speech_tag_ratio'] == 0.0, f'「知道」不应触发：{e["speech_tag_ratio"]}')

    # 轮次级：分割式算 1 轮
    f = metrics('“这账不对，”他说，“我看了三遍。”')
    check(f['dialogue_turns'] == 1, f'分割式应为 1 轮：{f["dialogue_turns"]}')

    # 段落/句长变异：全等长 → cv=0
    g = metrics('他走了。他来了。他坐着。')
    check(g['sent_len_cv'] == 0.0, f'等长句 cv 应为 0：{g["sent_len_cv"]}')

    # 比喻
    h = metrics('他像一块石头。')
    check(h['simile_per_1000'] > 0, '「像」应计为比喻')

    # 抽象词
    i = metrics('命运和尊严都很重。')
    check(i['abstract_per_1000'] >= 2, f'抽象词应被数到：{i["abstract_per_1000"]}')

    if ok:
        print('SELFTEST PASS：心理直述、动作节拍、标签分类、轮次级、变异系数、比喻、抽象词')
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
        print(f'== {d}')
        for x in r['results']:
            print('  ' + '  '.join(f'{k}={x[k]}' for k in METRIC_KEYS))
        print('  均值: ' + '  '.join(f'{k}={r["totals"][k]}' for k in METRIC_KEYS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
