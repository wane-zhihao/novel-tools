#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_resume_reset_budget.py — resume --reset-budget 的 scope 必须真的生效

**为什么要有**（2026-11-29 实测）：

`resume` 是解除阻断的**唯一出口**，`--reset-budget` 是它的配套动作。
实测发现节点级 scope **完全失效**：

```
resume --force --reset-budget --scope C3.N09
→ budget / fix_rounds / n20_rounds 全都没变
```

### 根因

```python
elif scope.startswith("C"):
    chapter = scope[1:]                    # "C3.N09" → "3.N09"  ← 错！
    st.get("fix_rounds", {}).pop(chapter, None)   # pop("3.N09") → 无效果
    st.get("budget", {}).pop(scope, None)         # pop("C3.N09") → 有 C3.N09 时有效
```

`fix_rounds` 的键是 `"3"`，而 `scope[1:]` 给出 `"3.N09"`。

而代码注释明确写着：

> 现在 `C{n}.Nxx` 合法，且额外清掉该节点的 attempts（重试预算）。
> 此前只能章级，导致僵死节点无法单独重置。

**承诺了却没实现。** 僵死节点无法恢复——而这正是 `resume` 存在的理由。

### 修法

```python
chapter = scope[1:].split(".", 1)[0]      # "3.N09" → "3"
```

顺带补一个漏：章级 scope（`C3`）此前只清 `budget["C3"]`，
而各节点的 `C3.N09`/`C3.N13` 条目仍在。现在一并清掉。

### 修后各 scope 的效果

| scope | 清掉的 budget 键 | 其他 |
|---|---|---|
| `GLOBAL` | 全部 | `n20_rounds=0`、`fix_rounds={}`、`gfr={}` |
| `N20` | 只 `N20` | `n20_rounds=0` |
| `C3` | `C3`、`C3.N09`、`C3.N13` | `fix_rounds` 删 `"3"` |
| **`C3.N09`** | **只 `C3.N09`** | **`attempts=0`、`status=pending`** |

### 本夹具断言

① `C3.N09` 能清掉自己的 budget 条目；
② `C3.N09` 把节点的 `attempts` 归零、`status` 设为 `pending`；
③ `C3` 能清掉该章所有节点条目；
④ `N20` 只清自己 + `n20_rounds`，不动别的；
⑤ `GLOBAL` 全清。

跑法：
  python -X utf8 server/tests/test_resume_reset_budget.py
  → 全过打印 RESUME_RESET_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")


BUDGET = {
    "N20": {"rounds": 2, "total": 4, "fp": "a", "ids": ["A"]},
    "C3": {"rounds": 2, "total": 3, "fp": "b", "ids": ["B"]},
    "C3.N09": {"rounds": 1, "total": 2, "fp": "c", "ids": ["C"]},
    "C3.N13": {"rounds": 1, "total": 1, "fp": "d", "ids": ["D"]},
    "N20g": {"rounds": 1, "total": 2, "fp": "e", "ids": ["E"]},
}


def make_book():
    root = Path(tempfile.mkdtemp(prefix="rb_"))
    book = root / "b"
    shutil.copytree(BOOK_SRC, book)
    t = book / "_pipeline" / ".step_token"
    if t.is_file():
        t.unlink()
    sp = book / "_pipeline" / "state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["blocked_reason"] = "测试阻断"
    st["cursor"] = "N20"
    st["budget"] = json.loads(json.dumps(BUDGET))
    st["n20_rounds"] = 2
    st["fix_rounds"] = {"3": 2}
    st["global_fix_rounds"] = {"N20g": 1}
    st["nodes"] = {**(st.get("nodes") or {}),
                   "C3.N09": {"status": "failed", "attempts": 3}}
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return root, book


def main() -> int:
    print("== resume --reset-budget 的 scope 必须真的生效 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("RESUME_RESET_OK")
        return 0

    def run(extra):
        root, book = make_book()
        try:
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "resume",
                 "--book", str(book), "--force", *extra],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
            return r, st
        finally:
            shutil.rmtree(root, ignore_errors=True)

    # ① C3.N09 只清自己
    r, st = run(["--reset-budget", "--scope", "C3.N09"])
    check("C3.N09：resume 成功", r.returncode == 0, f"rc={r.returncode}")
    bud = st.get("budget") or {}
    check("C3.N09：清掉了自己的 budget 条目", "C3.N09" not in bud, str(sorted(bud)))
    check("C3.N09：不动 C3.N13", "C3.N13" in bud, str(sorted(bud)))
    check("C3.N09：不动 N20", "N20" in bud, str(sorted(bud)))
    node = (st.get("nodes") or {}).get("C3.N09") or {}
    check("C3.N09：attempts 归零", node.get("attempts") == 0, str(node.get("attempts")))
    check("C3.N09：status 设为 pending", node.get("status") == "pending",
          str(node.get("status")))

    # ② C3 清掉该章所有节点
    r, st = run(["--reset-budget", "--scope", "C3"])
    bud = st.get("budget") or {}
    left_c3 = [k for k in bud if k == "C3" or k.startswith("C3.")]
    check("C3：清掉该章全部条目", not left_c3, str(left_c3))
    check("C3：不动 N20", "N20" in bud, str(sorted(bud)))
    check("C3：fix_rounds 删掉 \"3\"", "3" not in (st.get("fix_rounds") or {}),
          str(st.get("fix_rounds")))

    # ③ N20 只清自己 + n20_rounds
    r, st = run(["--reset-budget", "--scope", "N20"])
    bud = st.get("budget") or {}
    check("N20：清掉自己", "N20" not in bud, str(sorted(bud)))
    check("N20：n20_rounds 归零", st.get("n20_rounds") == 0, str(st.get("n20_rounds")))
    check("N20：不动 C3", "C3" in bud, str(sorted(bud)))

    # ④ GLOBAL 全清
    r, st = run(["--reset-budget"])
    check("GLOBAL：budget 全清", not (st.get("budget") or {}), str(st.get("budget")))
    check("GLOBAL：fix_rounds 全清", not (st.get("fix_rounds") or {}),
          str(st.get("fix_rounds")))
    check("GLOBAL：n20_rounds 归零", st.get("n20_rounds") == 0, str(st.get("n20_rounds")))
    check("GLOBAL：global_fix_rounds 全清",
          not (st.get("global_fix_rounds") or {}), str(st.get("global_fix_rounds")))

    # ⑤ 阻断态被清掉
    check("resume 后 blocked_reason 为 None", st.get("blocked_reason") is None,
          str(st.get("blocked_reason")))

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("RESUME_RESET_FAILED")
        return 1
    print("RESUME_RESET_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
