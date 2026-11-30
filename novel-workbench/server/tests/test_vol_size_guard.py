#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_vol_size_guard.py — vol_size 不能为负；卷数过多要警告

**为什么要有**（2026-11-29 实测）：

`init` 旧实现把 `--vol-size` 原样存进 plan。实测 `--vol-size -1`：

```
vol_size(st) = -1
vol_of(st, 5) = -3          ← 负卷号
span(st, 1) = (1, -1)       ← 结束章 < 起始章
```

`next` 在 N03 时还看不出问题（还没进卷级节点），但一到 `V{v}.N07`
就会用负卷号拼路径、算出空区间。**越晚发现越贵。**

### 另一个极端

`vol_size=1` 会让 24 章的书产生 **24 个卷**，每卷都要走
`V{v}.N07/N08/N09d/N17/N18/N19/N20` 一整套——不是错误，
但 LLM 轮次约为单卷的 24 倍，值得警告。

### 阈值怎么定的

警告条件：`卷数 >= max(8, max_chapters // 2)`。

- `12 章 / 6 = 2 卷` → 不警告（正常）
- `12 章 / 5 = 3 卷` → 不警告（正常）
- `12 章 / 2 = 6 卷` → **不警告**（6 < 8，仍在常见范围）
- `12 章 / 1 = 12 卷` → **警告**（12 ≥ 8）
- `24 章 / 1 = 24 卷` → **警告**

**没有把阈值定得太低**——第 84 节的教训：过严的校验会误伤正常配比。

跑法：
  python -X utf8 server/tests/test_vol_size_guard.py
  → 全过打印 VOL_SIZE_OK 并 exit 0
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
    print("== vol_size 不能为负；卷数过多要警告 ==")

    # (max_chapters, vol_size, 应拒绝, 应警告, 说明)
    cases = [
        (12, 6, False, False, "2 卷 正常"),
        (12, 5, False, False, "3 卷 正常"),
        (12, 12, False, False, "1 卷"),
        (12, 0, False, False, "不分卷"),
        (12, -1, True, False, "负数 应拒"),
        (12, -5, True, False, "负数 应拒"),
        (12, 1, False, True, "12 卷 应警告"),
        (12, 2, False, False, "6 卷 不警告（未超阈值）"),
        (24, 1, False, True, "24 卷 应警告"),
    ]

    for mc, vs, should_fail, should_warn, note in cases:
        root = Path(tempfile.mkdtemp(prefix="vs_"))
        try:
            book = root / "b"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
                 "--title", "测试", "--genre", "niandai",
                 # **`target_words` 要随章数变**（2026-11-30 修）：
             # `infeasible_plan` 按区间判（`mc×2000 ≤ target ≤ mc×2600`），
             # 写死 24000 在 `24 章` 那组会变成每章 1000 字 → 被正确拒绝。
             "--target-words", str(mc * 2200), "--max-chapters", str(mc),
                 "--vol-size", str(vs)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            try:
                o = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
            except ValueError:
                o = {}
            failed = r.returncode != 0
            check(f"{mc}章/每卷{vs}（{note}）→ {'拒绝' if should_fail else '放行'}",
                  failed == should_fail, f"rc={r.returncode} err={o.get('error')}")
            if should_fail:
                msg = str(o.get("message") or "")
                check(f"{mc}章/每卷{vs}：负数错误说明了合法取值",
                      "不能为负" in msg and ("0" in msg or "正整数" in msg),
                      msg[:150])
            if not should_fail:
                warn = str(o.get("warning") or "")
                check(f"{mc}章/每卷{vs}：{'有' if should_warn else '无'}警告",
                      bool(warn) == should_warn,
                      f"warn={warn[:100]}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    # 负数不再产生负卷号
    root = Path(tempfile.mkdtemp(prefix="vs_neg_"))
    try:
        book = root / "b"
        subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
             "--title", "测试", "--genre", "niandai",
             "--target-words", "24000", "--max-chapters", "12",
             "--vol-size", "-1"],
            capture_output=True, text=True, encoding="utf-8", env=ENV)
        check("负数 vol_size 不留下 state", not (book / "_pipeline" / "state.json").is_file(),
              "state.json 仍被创建")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("VOL_SIZE_FAILED")
        return 1
    print("VOL_SIZE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
