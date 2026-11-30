#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_q10b_three_tier.py — Q10b 三档判级必须与 probe 同源

**为什么要有**（2026-11-29，这一条修了三次才修对）：

### 第一次：判级不同源（第 50 节）
Q10b 用自己的阈值判 WARN（副词 >=12.0、套话 >=10.0），
probe 用另一套判 BLOCK（副词 >=20.0 且 >=4 处、套话 >=5 处且 >=16.0）。
同一份正文两个结论。

### 第二次：只修了 BLOCK，WARN 还是自己的阈值
`slop_warn = density_judged and (slop_block or slop_adv_10k >= 12.0 or ...)`
—— 同一行里两套阈值并存。作者按 Q10b 改到 12 以下，probe 那边一直没意见。

### 第三次：改了 WARN 但**取错字段 + 吞异常**
```python
_prose_adv = _book_res.get('prose_advisory') or []     # 字段不存在 → 恒空
...
_chs2 = sorted({x.get('chapter') for x in _prose_adv})  # 对字符串调 .get → AttributeError
```
异常被外层 `except` 吞掉 → `_probe_ok = False` → **整个 probe 分支作废**，
Q10b 静默退回本地阈值。工具知道有问题，却什么都不说。

讽刺的是：我在同一段代码的注释里刚写完
「吞异常把工具坏了和没发现问题混成一件事」，然后自己又犯了一次。

### 本夹具断言三档

| 场景 | 期望 |
|---|---|
| 有文笔阻断（>=3 处，成章 >=3） | **BLOCK** |
| 只有文笔 advisory（0 阻断） | **WARN** |
| 两者都无 | **INFO** |

外加一条：**probe 分支必须真的跑通**（`_probe_ok`），
不能因为异常被吞而静默退回。

跑法：
  python -X utf8 server/tests/test_q10b_three_tier.py
  → 全过打印 Q10B_TIERS_OK 并 exit 0
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
BOOK = Path(r"F:\小说\works\退婚神选")
QIMAO = TOOLS / "qimao_check.py"



def run_q10b(target: Path) -> str:
    """返回 Q10b 那一行**及其后两行**（detail 在下一行，判级与理由分开输出）。"""
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(QIMAO),
         "--manuscript", str(target), "--title", "测试"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    lines = (proc.stdout or "").splitlines()
    for i, line in enumerate(lines):
        if "Q10b" in line:
            return "\n".join(lines[i:i + 3])
    return ""


def make_subset(root: Path, chapters: tuple[int, ...]) -> Path | None:
    book = root / f"subset-{'-'.join(map(str, chapters))}"
    (book / "正文").mkdir(parents=True, exist_ok=True)
    got = 0
    for ch in chapters:
        f = sorted((BOOK / "正文").glob(f"第{ch:03d}章_*.md"))
        if not f:
            continue
        (book / "正文" / f[0].name).write_text(
            f[0].read_text(encoding="utf-8"), encoding="utf-8")
        got += 1
    return book if got == len(chapters) else None


def main() -> int:
    print("== Q10b 三档判级 ==")
    if not BOOK.is_dir():
        print(f"  FAIL [真书不在：{BOOK}]")
        print("Q10B_TIERS_FAILED")
        return 1

    # ⓪ 先确认 probe 分支真的跑通（防「异常被吞 → 静默退回」）
    sys.path.insert(0, str(TOOLS))
    try:
        import qimao_check as qc  # noqa: F401
        check("qimao_check 能拿到 probe 的正则",
              getattr(qc, "_PROSE_PATS_FROM_PROBE", False) is True,
              "仍是本地副本")
    except Exception as exc:
        check("qimao_check 可导入", False, f"{type(exc).__name__}: {exc}")

    root = Path(tempfile.mkdtemp(prefix="q10b_tiers_"))
    try:
        # ① BLOCK：全书（有 7 处文笔阻断）
        line = run_q10b(BOOK)
        check("全书（有文笔阻断）→ BLOCK",
              "BLOCK" in line, line[:120])

        # ② WARN：只取 advisory 集中的三章（0 阻断、5 条 advisory）
        sub = make_subset(root, (5, 6, 7))
        if sub is None:
            check("advisory 子集可构造", False, "第 5/6/7 章缺失")
        else:
            line2 = run_q10b(sub)
            check("只有 advisory（0 阻断）→ WARN",
                  "WARN" in line2, line2[:120])
            check("WARN 的理由来自 probe（不是本地密度阈值）",
                  "commercial_tension_probe" in line2,
                  line2[:150])

        # ③ INFO：三本干净书的子集（取冷启动验收书前 3 章）
        clean = Path(r"F:\小说\works\冷启动验收书")
        if clean.is_dir():
            sub2 = root / "clean"
            (sub2 / "正文").mkdir(parents=True, exist_ok=True)
            for ch in (1, 2, 3):
                f = sorted((clean / "正文").glob(f"第{ch:03d}章_*.md"))
                if f:
                    (sub2 / "正文" / f[0].name).write_text(
                        f[0].read_text(encoding="utf-8"), encoding="utf-8")
            line3 = run_q10b(sub2)
            check("干净稿 → INFO", "INFO" in line3, line3[:120])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("Q10B_TIERS_FAILED")
        return 1
    print("Q10B_TIERS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
