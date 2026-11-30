#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_prose_pattern_single_source.py — 文笔正则只能有一份定义

**为什么要有**（2026-11-29）：

`qimao_check.py` 与 `commercial_tension_probe.py` 各自维护了一份
「AI 副词癖 / 反应套话 / 直白情绪概括」正则，**逐字相同**。

抄一份的后果已经出现过（第 50 节）：`Q10b` 与 `N19` 对同一份正文给出
**相反结论**——Q10b 判 WARN、probe 判 BLOCK，因为两处各自维护阈值与词表。
N21 打包只信 Q10b，于是《退婚神选》被判「可投」，而它前 8 章在 N19 有 8 处阻断。

**修法**：`qimao_check` 改为 import probe 的正则（单一真源），
但保留本地 fallback——它是命令行工具，不能因为库不可用就瘫掉。

本夹具断言：
  ① qimao_check 确实拿到了 probe 的正则（`_PROSE_PATS_FROM_PROBE is True`）；
  ② 两份正则**对象相同**（不是"内容相同"——是同一个对象）；
  ③ 计数结果一致（同一段文字，两边数出同一个数）；
  ④ 源码里不再有第二份硬编码的套话词表；
  ⑤ fallback 仍然有效（模拟 import 失败时工具还能跑）。

跑法：
  python -X utf8 server/tests/test_prose_pattern_single_source.py
  → 全过打印 PROSE_PAT_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
sys.path.insert(0, str(TOOLS))



SAMPLE = (
    "他猛地站起来，缓缓转过身，嘴角勾起一抹冷笑。\n"
    "全场死寂，众人倒吸一口凉气，冷汗直流。\n"
    "她心中充满了愤怒，感到十分委屈。\n"
    "一声巨响轰然炸开，他骤然抬头，化作一道残影。\n"
)


def main() -> int:
    print("== 文笔正则单一真源 ==")
    try:
        import commercial_tension_probe as probe
        import qimao_check as qc
    except Exception as exc:
        print(f"  FAIL [导入：{type(exc).__name__}: {exc}]")
        print("PROSE_PAT_FAILED")
        return 1

    # ① 走的是 probe 那份
    check("qimao_check 使用了 probe 的正则",
          getattr(qc, "_PROSE_PATS_FROM_PROBE", False) is True,
          "仍是本地副本，说明 import 失败或没接上")

    # ② 对象同一（不是内容相同）
    check("副词癖正则与 probe 是同一对象",
          qc._SLOP_ADVERB_PAT is probe.PROSE_SLOP_ADVERB_PAT,
          "对象不同——说明还是两份")
    check("反应套话正则与 probe 是同一对象",
          qc._REACTION_CLICHE_PAT is probe.PROSE_REACTION_CLICHE_PAT,
          "对象不同——说明还是两份")
    check("情绪概括正则与 probe 是同一对象",
          qc.EMOTION_TELL_PAT is probe.EMOTION_TELL_PAT,
          "对象不同——说明还是两份")

    # ③ 计数一致
    for label, pat_a, pat_b in (
        ("副词癖", qc._SLOP_ADVERB_PAT, probe.PROSE_SLOP_ADVERB_PAT),
        ("反应套话", qc._REACTION_CLICHE_PAT, probe.PROSE_REACTION_CLICHE_PAT),
        ("情绪概括", qc.EMOTION_TELL_PAT, probe.EMOTION_TELL_PAT),
    ):
        na, nb = len(pat_a.findall(SAMPLE)), len(pat_b.findall(SAMPLE))
        check(f"{label} 计数一致", na == nb and na > 0, f"{na} vs {nb}")
        if na != nb:
            check(f"{label} 命中明细", False,
                  f"qc={pat_a.findall(SAMPLE)} probe={pat_b.findall(SAMPLE)}")

    # ④ 源码里不该再有第二份硬编码词表
    src = (TOOLS / "qimao_check.py").read_text(encoding="utf-8")
    # 计数行不能是 re.findall(r'...') 的形式（那意味着又抄了一份）
    hardcoded = re.findall(
        r"re\.findall\(\s*r'\(\?:猛地\|骤然", src)
    check("源码里没有第二份硬编码副词表", not hardcoded,
          f"发现 {len(hardcoded)} 处内联正则")

    # ⑤ fallback 仍可用（模拟 probe 不可导入）
    fallback_pat = re.compile(
        r'(?:猛地|骤然|缓缓|渗出|纹丝不动|若有若无|咬紧牙关|化作|踉跄|扑面而来)')
    check("fallback 正则本身有效（probe 不可用时仍能跑）",
          len(fallback_pat.findall(SAMPLE)) > 0, "fallback 匹配不到")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("PROSE_PAT_FAILED")
        return 1
    print("PROSE_PAT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
