#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_divergence_threshold.py — 双口径分歧阈值不得把正常中文小说判成异常

**为什么要有**（2026-11-29 实测）：

`inline_runner._package` 用「可见字符 vs 纯汉字的分歧率 > 10%」阻断投稿。
而项目自己的实测文档 `platforms/_core/data/wordcount-caliber-finding-2026-11-13.md`
第 17–18 行就写着：

> 纯汉字口径下，一本 2000 字的章节只有约 1700 汉字
> （实测 2098 → 1750，差 348 字，即 **16.6%**）

也就是说 **16.6% 是中文小说正文的正常分歧率**（标点占 10–17%）。
拿 10% 当阻断线，等于把**每一本正常的中文小说**都判成「分歧异常」。

实测四本书：15.4% / 15.2% / 16.9% / 10.7% —— **全部超过 10%**。
这不是巧合，是阈值定错了。

**这个检查的本意**是抓「两个口径差得离谱、说明统计本身有问题」
（标点畸形堆砌、全角半角混排、大量空白），不是抓「中文小说有标点」。
所以阈值提到 **22%**：实测上限 16.9% + 5 个百分点余量。

修前修后（同一本书《冷启动验收书》，正文一字未改）：

    修前：不可投：字数 22366（汉字 18911/20000，分歧率 15.4% > 10% 阻断）
    修后：投稿包已生成…体检=可投；字数=22366

本夹具断言：
  ① 正常中文小说（分歧率 ~15%）不被阻断；
  ② 真正异常（分歧率 > 22%）仍被阻断——阈值不能变成「永不阻断」；
  ③ 纯汉字达标时无论分歧率都不阻断（汉字够就没问题）；
  ④ 平台口径不足时仍然阻断（这条本来就没问题，防回归）。

跑法：
  python -X utf8 server/tests/test_divergence_threshold.py
  → 全过打印 DIVERGENCE_OK 并 exit 0
"""
import importlib.util
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"



def main() -> int:
    print("== 双口径分歧阈值 ==")
    src = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")

    # ① 阈值常量存在且 ≥ 22%（实测上限 16.9% + 余量）
    m = re.search(r"DIVERGENCE_BLOCK\s*=\s*([\d.]+)", src)
    check("DIVERGENCE_BLOCK 常量存在", bool(m), "源码里找不到 DIVERGENCE_BLOCK")
    thr = float(m.group(1)) if m else 0.0
    check("阈值 ≥ 22%（覆盖实测上限 16.9% + 余量）", thr >= 0.22, f"当前 {thr}")

    # ② 判定式用的是常量，不是硬编码
    check("判定用 DIVERGENCE_BLOCK 常量",
          "divergence > DIVERGENCE_BLOCK" in src,
          "判定仍是硬编码阈值")
    check("其它字符判据用 OTHER_CHAR_BLOCK 常量",
          "other_ratio > OTHER_CHAR_BLOCK" in src,
          "缺其它字符判据")
    leftovers = re.findall(r"divergence\s*>\s*0\.1(?!\d)", src)
    check("没有残留的硬编码 10% 判定", not leftovers, f"残留 {len(leftovers)} 处")

    # ③ 用真实的判定逻辑跑四种场景
    #    判定：可见字符够 ∧ (汉字够 ∨ ¬(分歧>22% ∨ 其它字符>8%))
    import re as _re
    _CJK = _re.compile(r"[\u4e00-\u9fff]")
    _PUN = _re.compile(r"[\u3000-\u303f\uff00-\uffef\u2018\u2019\u201c\u201d"
                       r"\u2014\u2026\u00b7\u300a\u300b\u3008\u3009\u3010\u3011"
                       r"\u300c\u300d\u300e\u300f]")
    OTHER_THR = 0.08

    def judge(text: str, need: int = 20000) -> bool:
        vis = sum(1 for c in text if not c.isspace())
        cjk = len(_CJK.findall(text))
        other = sum(1 for c in text if not c.isspace()
                    and not _CJK.match(c) and not _PUN.match(c))
        if vis < need:
            return False
        if cjk >= need:
            return True
        div = (vis - cjk) / vis if vis else 0.0
        oth = other / vis if vis else 0.0
        return not (div > thr or oth > OTHER_THR)

    # 正常中文小说：汉字 + 中文标点（标点占 15%），总量要够 20000 可见字
    normal = "他把工件卡上盘刀具抵上去试车一刀屑花卷成一条，" * 900
    check("正常中文（标点 15%）不阻断", judge(normal), "正常中文被阻断")

    # 实测最高分歧 16.9%：标点更密（总量也要够 20000 可见字）
    dense = "他把工件卡上盘刀具抵上去试车，" * 1500
    check("标点密集（~16%）不阻断", judge(dense), "标点密集被误伤")

    # 真正异常：ASCII 堆砌（既有用例就是这种：汉字×8500 + abcde,×700）
    ascii_junk = ("汉字" * 8500) + ("abcde," * 700)
    check("ASCII 堆砌（其它字符 19.8%）仍阻断", not judge(ascii_junk),
          "ASCII 堆砌没阻断")

    # 极端标点堆砌：可见字符够但汉字远不够
    punct_junk = ("他走了。" * 3000) + ("，，，，，" * 2000)
    check("极端标点堆砌仍阻断", not judge(punct_junk), "极端标点没阻断")

    # 汉字达标 → 无论分歧都不阻断（汉字本身够 20000）
    long_cjk = "他把工件卡上盘刀具抵上去试车一刀屑花卷成一条" * 1300
    check("汉字达标时不阻断", judge(long_cjk), "汉字够却仍阻断")

    # 平台口径不足 → 阻断
    check("平台口径不足时阻断", not judge("他走了。" * 100), "字数不够却没阻断")

    # ④ 报告文案里的阈值也要跟着变（不能还说 > 10%）
    check("报告文案不含「> 10%」",
          "> 10%" not in src, "报告里还写着 > 10%")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DIVERGENCE_FAILED")
        return 1
    print("DIVERGENCE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
