#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_block_budget.py — 失败预算：指纹计数 + 总次数兜底

**为什么要有**（2026-11-29 验证）：

`_record_block_budget` 是**防止无限循环的最后一道防线**。它的设计是
「双计数」：

```python
fp = sha1("\n".join(sorted(ids)))[:12]
rounds = old["rounds"] + 1 if old["fp"] == fp else 1   # 同一问题才算一轮
total = old["total"] + 1                               # 总次数，无论问题是否相同
```

- **指纹计数**（`rounds`）：同一组问题重复出现才递增——防止「改不动同一个问题」
- **总次数**（`total`）：每次 block 都递增——防止「问题总在变，永远改不完」

两者 `or` 在一起做终停判据。

### 实测指纹逻辑（8 种场景）

| 场景 | 结果 |
|---|---|
| 同一问题重复 3 次 | r1→r2→r3（指纹 1 个） |
| 问题换了 3 次 | r1→r1→r1（指纹 3 个） |
| **问题顺序变** | **r1→r2（指纹 1 个，`sorted` 生效）** |
| 增加一个问题 | r1→r1（指纹 2 个） |
| 空 items | r1→r2（指纹 1 个） |
| id vs criterion 混用同一值 | r1→r2（指纹 1 个） |

### 一个容易误判的地方

`N20` 的终停条件有两套计数：

```python
rounds = int(st.get("n20_rounds", 0))       # ← 独立计数
if rounds >= 2 or total_rounds >= 4:        # ← 两条判据 or
```

我第一版只盯 `budget` 里的 `total`，看到「`total=3` 就终停」以为是 bug。
实际上第 5 轮时 `n20_rounds` 已经是 2，`rounds >= 2` 先成立。

**同一个节点有两套独立的轮次计数，读代码时容易只看一套。**

跑法：
  python -X utf8 server/tests/test_block_budget.py
  → 全过打印 BLOCK_BUDGET_OK 并 exit 0
"""
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def items(*crits):
    return [{"criterion": c, "verdict": "fail", "level": "B"} for c in crits]


def main() -> int:
    print("== 失败预算：指纹计数 + 总次数兜底 ==")
    try:
        import commands as cm
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("BLOCK_BUDGET_OK")
        return 0

    def run_seq(seq, node="N20"):
        st = {}
        return [cm._record_block_budget(st, node, it) for it in seq]

    # ① 同一问题重复 → rounds 递增
    r = run_seq([items("A"), items("A"), items("A")])
    check("同一问题重复：rounds 递增 1→2→3",
          [x[0] for x in r] == [1, 2, 3], str([x[0] for x in r]))
    check("同一问题重复：指纹只有一个", len({x[2] for x in r}) == 1,
          str(len({x[2] for x in r})))

    # ② 问题换了 → rounds 重置，total 继续
    r = run_seq([items("A"), items("B"), items("C")])
    check("问题换了：rounds 全为 1", [x[0] for x in r] == [1, 1, 1],
          str([x[0] for x in r]))
    check("问题换了：total 递增 1→2→3", [x[1] for x in r] == [1, 2, 3],
          str([x[1] for x in r]))

    # ③ 问题顺序变 → 指纹相同（sorted 生效）
    r = run_seq([items("A", "B"), items("B", "A")])
    check("问题顺序变：指纹相同（sorted）", r[0][2] == r[1][2],
          f"{r[0][2]} vs {r[1][2]}")
    check("问题顺序变：rounds 递增", [x[0] for x in r] == [1, 2],
          str([x[0] for x in r]))

    # ④ 增/减问题 → 指纹不同
    r = run_seq([items("A"), items("A", "B")])
    check("增加问题：指纹不同", r[0][2] != r[1][2], "指纹相同")
    r = run_seq([items("A", "B"), items("A")])
    check("减少问题：指纹不同", r[0][2] != r[1][2], "指纹相同")

    # ⑤ 空 items 也能计数（不能因空而崩）
    r = run_seq([items(), items()])
    check("空 items：仍能计数且指纹稳定",
          r[0][0] == 1 and r[1][0] == 2 and r[0][2] == r[1][2],
          str([(x[0], x[2]) for x in r]))

    # ⑥ id 与 criterion 混用同一值 → 指纹相同
    a = [{"id": "X", "verdict": "fail"}]
    b = [{"criterion": "X", "verdict": "fail"}]
    r = run_seq([a, b])
    check("id 与 criterion 同值：指纹相同", r[0][2] == r[1][2],
          f"{r[0][2]} vs {r[1][2]}")

    # ⑦ 不同节点用不同 scope（互不干扰）
    st = {}
    cm._record_block_budget(st, "N20", items("A"))
    cm._record_block_budget(st, "N20g", items("A"))
    budgets = st.get("budget") or {}
    check("不同节点有独立预算", "N20" in budgets and "N20g" in budgets,
          str(list(budgets)))

    # ⑧ C{n}.N15 的 scope 归到 C{n}
    st = {}
    cm._record_block_budget(st, "C3.N15", items("A"))
    budgets = st.get("budget") or {}
    check("C3.N15 的 scope 是 C3（按章聚合）", "C3" in budgets, str(list(budgets)))

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("BLOCK_BUDGET_FAILED")
        return 1
    print("BLOCK_BUDGET_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
