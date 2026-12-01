#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""para_shape.py — 段落**形状**指标（完全不含标点）

## 为什么（2026-11-12 指标换血第二轮）

第一轮最接近通过门槛的是 `turn_per_para`（AUC 0.818、标点变化 0.000），
但 FPR95 = 0.483，远高于 0.25。诊断：它只数「一段里有几对引号」，
信息量太薄。

这一轮试**段落形状**——中文叙事里「一句顶一段」的可见标志：

    short_ratio      ≤12 字的段 / 全部段（短打密度）
    len_cv           段落长度的变异系数（越小越齐整）
    short_run        连续短段的最大长度（一口气砸下来）
    mean_para_len    段落平均长度
    very_long_ratio  ≥100 字的段占比（说明文式长段）

## 为什么它们可能过「纯标点」门槛

全部基于**字符数**。插「！」会让每段多 1 个字符，
但 12 字阈值 vs 段落长度量级（中位 20–40 字）相比，
影响不足以跨档；CV 与均值的相对变化也很小。
**这条要用试验台实测，不能靠推理。**
"""
import statistics as _st

SHORT = 12
LONG = 100


def short_ratio(paragraphs):
    if not paragraphs:
        return 0.0
    return sum(1 for p in paragraphs if len(p) <= SHORT) / len(paragraphs)


def len_cv(paragraphs):
    if len(paragraphs) < 3:
        return 0.0
    lens = [len(p) for p in paragraphs]
    m = _st.mean(lens)
    return (_st.pstdev(lens) / m) if m else 0.0


def short_run(paragraphs):
    best = cur = 0
    for p in paragraphs:
        if len(p) <= SHORT:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return float(best)


def very_long_ratio(paragraphs):
    if not paragraphs:
        return 0.0
    return sum(1 for p in paragraphs if len(p) >= LONG) / len(paragraphs)


def extract(paragraphs):
    if not paragraphs:
        return {'short_ratio': 0.0, 'len_cv': 0.0, 'short_run': 0.0,
                'mean_para_len': 0.0, 'very_long_ratio': 0.0}
    return {
        'short_ratio': short_ratio(paragraphs),
        'len_cv': len_cv(paragraphs),
        'short_run': short_run(paragraphs),
        'mean_para_len': _st.mean(len(p) for p in paragraphs),
        'very_long_ratio': very_long_ratio(paragraphs),
    }


def extract_book(chapters):
    return extract([p for ch in chapters for p in ch])
