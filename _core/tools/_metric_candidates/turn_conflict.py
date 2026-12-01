#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""turn_conflict.py — 对白**轮次层面的冲突结构**

## 为什么想到它

emo_d 只看单段的标点。但「对白有没有冲突」是一个**序列**性质：
    A 说一句 → B 顶回去 → A 再压 → B 让步（或不让）
单看任何一段都看不出来。

## 三个子指标

    turn_per_para   每段平均几轮对白（对白碎不碎）
    rebuttal_ratio  带「顶回去」标记的段 / 对白段（与 refuse 类似但更宽）
    question_ratio  问句占对白段的比例（问 = 施压/试探）

## 为什么可能过标点门槛

三个都只数汉字与句号/问号——**问号算不算标点？**

**这里有个陷阱**：`question_ratio` 依赖「？」。插「！」不会新增问号，
所以它在**只注入感叹号**的变换下不变。但若有人注入问号，它会变。

所以本文件**只保留不依赖标点的两个**，把 question_ratio 标为已知风险。
"""
import re

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')

# 顶回去：比 refuse 更宽的冲突标记
REBUT = re.compile(
    r'不行|不能|不给|不批|不签|不准|不许|不干|不认|不去|不做|'
    r'凭什么|谁给|谁准|轮到|管不着|用不着|'
    r'休想|妄想|做梦|没门|免谈|'
    r'不同意|我拒绝|办不到|做不到|不可能|'
    r'少来|别想|别再|不要再|'
    r'你说什么|你说反了|你说错了|胡说|瞎说|放屁|胡扯|'
    r'那又怎样|又如何|关你什么事|与你无关|'
    r'错了|不对|不是这样|不是这么'
)


def _turns(p):
    """段内引号对的数量 = 这一段的「轮」数。"""
    return len(QUOTED.findall(p))


def extract_book(chapters):
    dialog = []
    for ch in chapters:
        for p in ch:
            if any(q in p for q in DIALOG):
                dialog.append(p)
    if not dialog:
        return {'turn_per_para': 0.0, 'rebuttal_ratio': 0.0}
    turns = sum(_turns(p) for p in dialog) / len(dialog)
    rebut = 0
    for p in dialog:
        segs = [m.group(1) for m in QUOTED.finditer(p)]
        if any(REBUT.search(s) for s in segs):
            rebut += 1
    return {
        'turn_per_para': turns,
        'rebuttal_ratio': rebut / len(dialog),
    }
