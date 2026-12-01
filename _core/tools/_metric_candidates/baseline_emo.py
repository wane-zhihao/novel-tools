#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对照组：现行 emo_d。**预期被门槛 B 淘汰**（它就是标点计数）。"""
import re

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')
E = re.compile(r'[！？]')


def extract_book(chapters):
    dialog = []
    for ch in chapters:
        for p in ch:
            if any(q in p for q in DIALOG):
                dialog.append(p)
    if not dialog:
        return {'emo_d': 0.0}
    marked = sum(1 for p in dialog if any(E.search(m.group(1)) for m in QUOTED.finditer(p)))
    return {'emo_d': marked / len(dialog)}
