#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""refuse.py — 对白内的「拒绝/否定」密度

## 为什么想到它

现行 emo_d 测的是「引号里有没有！？」——插标点就能刷。
真正让一段对白有张力的，不是标点，是**有人说"不行"**。

本指标只看对白**说了什么**，不看标点：

    refuse_ratio = 含拒绝/否定表述的对白段 / 对白段

拒绝词表刻意选「对话里真的会用来顶回去」的词，
不含「不」这个字（太泛，会把「不知道」「不过」全算进来）。

## 它为什么可能过「纯标点」门槛

词表匹配的是汉字串。插「！」不会新增任何汉字，
所以 refuse_ratio 在标点注入下**严格不变**。
"""
import re

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')

# 拒绝 / 否定 / 顶回去 —— 只收**对话里用来拒绝**的表述
REFUSE = re.compile(
    r'不行|不成|不可以|不能|不给|不批|不签|不准|不许|不用了|不必|'
    r'不干|不认|不去|不做|不卖|不改|不换|不借|不还|'
    r'休想|休要|妄想|做梦|想都别想|没门|没得商量|'
    r'凭什么|谁给你|谁准你|轮不到|管不着|用不着|'
    r'我不同意|我拒绝|免谈|另请|请回|滚|出去|'
    r'办不到|做不到|不可能|绝不可能|'
    r'别想|别再|不要再|少来'
)


def extract_book(chapters):
    dialog = []
    for ch in chapters:
        for p in ch:
            if any(q in p for q in DIALOG):
                dialog.append(p)
    if not dialog:
        return {'refuse_ratio': 0.0}
    hits = 0
    for p in dialog:
        segs = [m.group(1) for m in QUOTED.finditer(p)]
        if any(REFUSE.search(s) for s in segs):
            hits += 1
    return {'refuse_ratio': hits / len(dialog)}
