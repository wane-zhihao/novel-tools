#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daychain_check.py — 日链一致性校验

**为什么要有**（2026-11-18）：四轮红队挖出的最重一类缺陷是**日期网断裂**，
共 8+ 处——同一份报告的落款日在相隔 3 天的两章里都叫「前天」；
第5章「封条是事故前一天贴的」而第3/4章锁死封条于事故**后**一天；
第9章「这两年…鉴定签字」而签字权 4 天前才拿到。

**这些全部可计算**——把每章钉到绝对日（D0…D7）上，交叉校验就能查出来。
但此前工具查不出，因为账本的 `story_time` 全是「1983年某日」，**没有绝对日锚**。

**基准**：`追踪/时间线/日链.md`——由正文互证推导出的日链表，
每章列出「该章锚句」（逐字）。本脚本按表逐条核对正文。

用法：
  python -X utf8 daychain_check.py --book "F:\\小说\\works\\逆袭从掌控系统开始"

退出码 0 = 全部命中；1 = 有不命中（打印明细）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def _parse_chain(path: Path) -> list[tuple[int, str, str]]:
    """解析 日链.md 的表格 → [(章号, 绝对日标签, 锚句原文)]。

    表格形如：
    | 1 | **D0** | 「主轴带病转了半个月，今天才断」「落款日期那一栏，写的是前两天」 | ...
    """
    rows: list[tuple[int, str, str]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3:
            continue
        m = re.match(r"^(\d+)$", cells[0])
        if not m:
            continue
        ch = int(m.group(1))
        quotes = re.findall(r"[「“]([^」”]{2,})[」”]", cells[2])
        if not quotes:
            continue
        rows.append((ch, cells[1], "".join(quotes)))
    return rows


def check_daychain(book: Path) -> tuple[bool, list[str]]:
    """按 日链.md 逐条核对正文锚句。返回 (是否通过, 明细)。"""
    chain_file = book / "追踪" / "时间线" / "日链.md"
    if not chain_file.is_file():
        return False, [f"缺少日链基准文件：{chain_file}"
                       "（日期一致性无法校验——新书应由 init 自动生成该骨架）"]
    rows = _parse_chain(chain_file)
    if not rows:
        # 骨架模板还没填：这是**正常状态**（新书还没写正文），不是失败。
        # 但要明确说出来，不能静默——静默会让「日期网断裂」对新书完全失效。
        return False, [f"{chain_file} 里还没有可校验的日链行"
                       "（骨架已就位，但还没填入绝对日与逐字锚句）"
                       "——正文写完一章就补一行，日期断裂才能被检出"]

    body_dir = book / "正文"
    if not body_dir.is_dir():
        return False, [f"缺少正文目录：{body_dir}"]

    issues: list[str] = []
    checked = 0
    for ch, day, anchors in rows:
        files = sorted(body_dir.glob(f"第{ch:03d}章_*.md"))
        if not files:
            issues.append(f"第{ch}章（{day}）：正文文件不存在")
            continue
        text = re.sub(r"\s+", "", files[0].read_text(encoding="utf-8"))
        for a in anchors:
            checked += 1
            if re.sub(r"\s+", "", a) not in text:
                issues.append(f"第{ch}章（{day}）：锚句未命中 —— 「{a}」")
    if issues:
        return False, issues
    return True, [f"日链校验通过：{len(rows)} 章、{checked} 条锚句全部命中"]


def main() -> int:
    ap = argparse.ArgumentParser(description="日链一致性校验")
    ap.add_argument("--book", required=True)
    a = ap.parse_args()
    book = Path(a.book).resolve()
    ok, report = check_daychain(book)
    for line in report:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
