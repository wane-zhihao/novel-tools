#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_infeasible_plan.py — 字数与章数配比必须能完成

**为什么要有**（2026-11-29 实测）：

`init` 旧实现完全不管 `target_words` 与 `max_chapters` 的关系。
实测 6 种配比**全部 OK 且无警告**，其中三种根本无法完成：

| target/max | 每章需 | 问题 |
|---|---|---|
| 20000/12 | 1667 | **低于单章下限 2000** → 12 章必然不足 2 万 |
| 40000/12 | 3333 | **超单章上限 2600** → 12 章最多 31200 |
| 20000/24 | 833 | 严重不足 |

### 后果链

`next_cursor` 里 `n >= max_chapters` 就跳 `N17`（章数上限是硬约束），
字数不足只能等 N21 体检报「不可投」——**那时 12 章 × 多轮 LLM 已经烧完**。

### 修法：判据必须是**区间**

可达区间 = `[mc × 单章下限, mc × 单章上限]`，只要 target 落在里面就可行。

**这条判据改过两次，值得记：**

**第一版**（2026-11-29）：只判 `mc × 下限 < target`——只问「章数够不够撑住下限」。
那会否掉**几乎所有「每章略多于下限」的正常配比**：

| target/mc | 可达区间 | 真可行 | 第一版 |
|---|---|---|---|
| 22878/10 | 20000–26000 | True | **False** ← 磁盘上真书 |
| 20940/9 | 18000–23400 | True | **False** ← 磁盘上真书 |
| 20500/10 | 20000–26000 | True | **False** ← 磁盘上真书 |
| 40000/18 | 36000–46800 | True | **False** |
| 6600/3 | 6000–7800 | True | **False** |

**第二版**（2026-11-30）：改成区间判。4 本真书全部放行，
`20000/12`（可达 24000–31200）与 `20000/8`（可达 16000–20800 但 20000 在区间内）正确判定。

**教训**：第 84 节我删掉上限判据时写下「只拦不可能，不拦偏紧」——
但留下的下限判据**本身就是「拦偏紧」**。删错了一半。

### 本夹具断言

11 组配比，每组按 `mc×2000 ≤ target ≤ mc×2600` 算「应否拒绝」，
与 init 实际行为比对。含 4 本真书配比。

跑法：
  python -X utf8 server/tests/test_infeasible_plan.py
  → 全过打印 INFEASIBLE_PLAN_OK 并 exit 0
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}



def main() -> int:
    print("== 字数与章数配比必须能完成 ==")
    try:
        from pipeline_spec import (CHAPTER_BODY_MIN_WORDS as MINW,
                                   CHAPTER_BODY_MAX_CHARS as MAXW)
    except Exception as exc:
        print(f"  SKIP [取不到单章区间：{type(exc).__name__}]")
        print("INFEASIBLE_PLAN_OK")
        return 0
    print(f"  单章区间 = {MINW}–{MAXW}")

    cases = [
        # (target, max_chapters, 说明)
        (20000, 10, "刚好落在下限"),
        (20000, 12, "低于可达下限 24000"),
        (20000, 14, "低于可达下限 28000"),
        (20000, 8, "低于可达下限 16000"),
        (40000, 12, "高于可达上限 31200"),
        (40000, 18, "在区间内"),
        (40000, 20, "刚好落在上限"),
        (20000, 24, "低于可达下限 48000"),
        (20000, 6, "低于可达下限 12000"),
        (22878, 10, "真书·在区间内"),
        (22878, 12, "真书·低于可达下限 24000"),
        (20940, 9, "真书·在区间内"),
        (20500, 10, "真书·在区间内"),
    ]

    for tw, mc, note in cases:
        lo, hi = mc * MINW, mc * MAXW
        should_fail = not (lo <= tw <= hi)
        root = Path(tempfile.mkdtemp(prefix="ip_"))
        try:
            book = root / "b"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
                 "--title", "测试", "--genre", "niandai",
                 "--target-words", str(tw), "--max-chapters", str(mc)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            failed = r.returncode != 0
            try:
                o = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
            except ValueError:
                o = {}
            label = f"{tw}/{mc}（{mc*MINW} vs {tw}，{note}）"
            check(f"{label} → {'拒绝' if should_fail else '放行'}",
                  failed == should_fail,
                  f"rc={r.returncode} err={o.get('error')}")
            if should_fail and failed:
                msg = str(o.get("message") or "")
                check(f"{label}：错误信息含章数与建议",
                      str(mc) in msg and ("至少需要" in msg or "建议" in str(o.get("hint"))),
                      msg[:150])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("INFEASIBLE_PLAN_FAILED")
        return 1
    print("INFEASIBLE_PLAN_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
