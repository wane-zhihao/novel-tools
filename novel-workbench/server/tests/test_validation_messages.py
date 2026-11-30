#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_validation_messages.py — 校验失败必须说清「哪个值错了、该改成什么」

**为什么要有**（2026-11-29 实测）：

我准备一个「把 `last_committed_chapter` 改小但没同步清理
`context.recent_chapters`」的测试场景，`storyctl` 报：

```
storyctl 复检硬失败（CHECK_FAILED）：
context.recent_chapters cannot include future chapters
```

**不说哪个章号越界、当前 last_chapter 是多少、该删到几。**
我盯着这句看了很久——`recent_chapters` 里可能有三条，
越界的是哪条？`last_chapter` 是 0 还是 1？

同类还有两句：

```
context.recent_chapters must be ordered
context.recent_chapters contains duplicates
```

都只报症状、不给值。

### 修法

`tracking_commit.py` 的三条 `require` 全部带上实际值与修法：

```
context.recent_chapters 含越界章号 [7, 8, 9]，但当前
last_committed_chapter=0。修法：把 recent_chapters 里 chapter > 0
的条目删掉（通常是回滚或改小 last_committed_chapter 后没同步清理）。
```

### 这是「报错可诊断性」的第四次

| 节 | 报错问题 |
|---|---|
| 五十二 | `N17 未成功` —— 说了症状，不说下一步 |
| 五十二 | `quote_check_failed` —— 不说正确结构 |
| 五十八 | `output: ""` —— 什么都不说 |
| **八十** | **`cannot include future chapters` —— 不说哪个值** |

### 本夹具断言

① 三条校验的错误信息都含**实际值**（不是只有定性描述）；
② 含「修法」字样（可执行）；
③ 源码里不再有裸的 `must be ordered` / `contains duplicates` /
   `cannot include future chapters` 作为**唯一**信息。

跑法：
  python -X utf8 server/tests/test_validation_messages.py
  → 全过打印 VALIDATION_MSG_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()



CANDIDATES = [
    Path(r"C:\Users\Wane-\.qoder\skills\story-long-write\scripts\tracking_commit.py"),
    Path(r"C:\Users\Wane-\.config\magpie\library\skills\story-long-write\scripts\tracking_commit.py"),
]


def main() -> int:
    print("== 校验失败必须说清哪个值错了 ==")
    src_path = next((p for p in CANDIDATES if p.is_file()), None)
    if src_path is None:
        print("  SKIP [找不到 tracking_commit.py]")
        print("VALIDATION_MSG_OK")
        return 0

    src = src_path.read_text(encoding="utf-8", errors="replace")
    print(f"  检查 {src_path}")

    # ① 三条旧文案不得作为**唯一**信息（应已被带值的版本取代）
    bare = {
        "cannot include future chapters": "越界章号",
        "must be ordered": "未按章号升序",
        "contains duplicates": "有重复章号",
    }
    for old, new_marker in bare.items():
        # 旧文案可能出现在注释里（记录历史），但**代码行**里不应只剩它
        code_lines = [ln for ln in src.splitlines()
                      if not ln.strip().startswith("#")]
        has_old_in_code = any(old in ln for ln in code_lines)
        has_new = new_marker in src
        check(f"「{old}」已被带值的版本取代",
              has_new and not has_old_in_code,
              f"新文案={has_new} 旧文案仍在代码={has_old_in_code}")

    # ② 新文案含实际值与修法
    check("越界错误含具体章号列表", "含越界章号" in src, "缺")
    check("越界错误含 last_committed_chapter 值",
          "last_committed_chapter={last_chapter}" in src, "缺")
    check("越界错误含「修法」", "修法：" in src, "缺")
    check("升序错误含实际值与期望值",
          "实际 {recent_numbers}" in src and "应为 {sorted(recent_numbers)}" in src,
          "缺")
    check("重复错误含具体重复值", "有重复章号 {_dups}" in src, "缺")

    # ③ `recent_numbers` 在使用前已定义（防止我之前踩的空引用）
    idx_def = src.find("recent_numbers = [item")
    idx_use = src.find("_bad_future = [c for c in recent_numbers")
    check("recent_numbers 在使用前已定义",
          idx_def >= 0 and idx_use > idx_def,
          f"定义@{idx_def} 使用@{idx_use}")

    # ④ **wordcount_core 的三条也要带值**（2026-11-29 第二轮）
    #
    # 旧文案「wordcount status does not match target and actual」——
    # 不说 status 是什么、应该是什么、actual 与 author_range 谁越界。
    # 实测《退婚神选》第 1 章：actual=2972、author_range={2000,2400}、
    # status="internal_pass"——actual 明显超上限，status 却说通过。
    wc_candidates = [
        Path(r"C:\Users\Wane-\.qoder\skills\story-long-write\scripts\wordcount_core.py"),
        Path(r"C:\Users\Wane-\.config\magpie\library\skills\story-long-write\scripts\wordcount_core.py"),
    ]
    wc_path = next((p for p in wc_candidates if p.is_file()), None)
    if wc_path is None:
        print("  SKIP [找不到 wordcount_core.py]")
    else:
        wc = wc_path.read_text(encoding="utf-8", errors="replace")
        check("wordcount status 报错含实际值",
              "status={value.get('status')!r}" in wc, "缺")
        check("wordcount status 报错含 actual/target/range",
              "actual={actual}" in wc and "target={target}" in wc
              and "author_range={_ar}" in wc, "缺")
        check("wordcount status 报错含「应为」",
              "应为 {expected['status']!r}" in wc, "缺")
        check("wordcount resolution 报错含具体值",
              "resolution={resolution!r}" in wc, "缺")
        # **只查非注释行**：注释里保留旧文案是为了记录这个 bug 长什么样。
        # 第 64/78 节都踩过「注释里留了历史说明，夹具误报」的坑。
        wc_code = [ln for ln in wc.splitlines() if not ln.strip().startswith("#")]
        check("旧文案「does not match target and actual」已从代码消失",
              not any("does not match target and actual" in ln for ln in wc_code),
              "仍在代码行里")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("VALIDATION_MSG_FAILED")
        return 1
    print("VALIDATION_MSG_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
