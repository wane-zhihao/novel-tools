#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""info_gap.py — 对白里的**信息不对称**（谁知道什么）

## 为什么想到它

「对白有冲突」的另一种形态是**信息差**：
    A 在试探，B 在藏；A 已经知道，B 以为他不知道。
这种张力不靠标点，也不靠「不行」这种词，靠的是**提问与回避**。

## 子指标（都不依赖标点）

    probe_ratio     含追问/试探词的对白段 / 对白段
    evade_ratio     含回避/含糊词的对白段 / 对白段
    gap_balance     |probe − evade|（两边都有才是拉锯；单边是审问或躲闪）

## 标点不变性

全部是汉字匹配，插感叹号/问号都不改变结果。
"""
import re

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')

# 追问 / 试探
PROBE = re.compile(
    r'谁|什么|哪儿|哪里|哪个|为何|为什么|怎么|多少|几时|什么时候|'
    r'是不是|有没有|能不能|肯不肯|敢不敢|要不要|'
    r'你说|你讲|你告诉我|老实说|说实话|'
    r'查|问|核|对不上|不对劲|蹊跷|奇怪'
)
# 回避 / 含糊
EVADE = re.compile(
    r'不知道|不清楚|不晓得|没听说|没看见|没见过|记不得|忘了|'
    r'不清楚|不好说|说不好|难说|也许|大概|可能吧|'
    r'你别问|少打听|不该问|不该你知道|'
    r'以后再说|再说吧|到时候|看情况|'
    r'这个嘛|那个嘛|嗯|哦|呃'
)


def extract_book(chapters):
    dialog = []
    for ch in chapters:
        for p in ch:
            if any(q in p for q in DIALOG):
                dialog.append(p)
    if not dialog:
        return {'probe_ratio': 0.0, 'evade_ratio': 0.0, 'gap_balance': 0.0}
    probe = evade = 0
    for p in dialog:
        segs = [m.group(1) for m in QUOTED.finditer(p)]
        if any(PROBE.search(s) for s in segs):
            probe += 1
        if any(EVADE.search(s) for s in segs):
            evade += 1
    pr, er = probe / len(dialog), evade / len(dialog)
    return {'probe_ratio': pr, 'evade_ratio': er, 'gap_balance': abs(pr - er)}
