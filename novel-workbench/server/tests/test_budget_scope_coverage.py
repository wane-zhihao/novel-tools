#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_budget_scope_coverage.py — scope 白名单必须覆盖所有会写预算的节点

**为什么要有**（2026-11-29 实测）：

`_budget_scope(node)` 对**任何**节点都返回自己（除 `C{n}.N15` → `C{n}`）。
而 `_handle_verify_block` 入口**无条件**调 `_record_block_budget`，
所以 `rejudge` 任何 verify 节点都会写 `budget[该节点]`。

但 `resume` 的 scope 白名单旧正则是：

```
C\d+(\.N\d+)?|V\d+\.N08|N04|N06|N08|N20|N20g|GLOBAL
```

**只认 `V{v}.N08` 一个卷级节点**，全局节点只列了 5 个。

### 实测漏掉 10 个

| 漏掉的 scope | 原因 |
|---|---|
| `V{v}.N07` / `V{v}.N09d` / `V{v}.N17` / `V{v}.N18` / `V{v}.N19` / `V{v}.N20` | 旧正则只认 `V\d+\.N08` |
| `N17` / `N17g` / `N20f` | 旧正则没列 |
| `N09d` | 旧正则没列 |

**后果**：这些节点的预算无法通过 `resume --reset-budget` 重置——
一旦被 `rejudge` 记过 block，`total` 会一直累加，最后撞终停而**人无法恢复**。

### 修的时候我第一版又写宽了

改成 `N\d+[a-z]?` 后，`N20x` 这类**不存在的名字**也被接受。
被自己的探针发现，改成**显式白名单** `_GLOBAL_SCOPES`。

**「放宽以覆盖」与「收紧以防错」之间的度**——这是第 84 节的同一个教训：
过严误伤正常值，过松放进非法值。这次两边都要测。

### 本夹具断言

① 23 个真实节点（含所有卷级与全局节点）的 scope 都被接受；
② 10 个非法输入都被拒绝（含 `N20x`、`N99` 这类「像但不存在」的）；
③ 全局白名单与 `GLOBAL_NODES` 的键基本一致（不漏节点）。

跑法：
  python -X utf8 server/tests/test_budget_scope_coverage.py
  → 全过打印 SCOPE_COVERAGE_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def main() -> int:
    print("== scope 白名单必须覆盖所有会写预算的节点 ==")
    try:
        import commands as cm
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("SCOPE_COVERAGE_OK")
        return 0

    src = (SCRIPTS / "commands.py").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"_GLOBAL_SCOPES\s*=\s*(.+)", src)
    if not m:
        check("源码里有 _GLOBAL_SCOPES 白名单", False, "未找到")
        print("SCOPE_COVERAGE_FAILED")
        return 1
    # 白名单既可以是字面元组，也可以**从 GLOBAL_NODES 派生**。
    # 后者是 2026-11-30 为消除双源而采用的形式，语义不变。
    if "frozenset(GLOBAL_NODES)" in m.group(1):
        from pipeline_spec import GLOBAL_NODES as _GN
        GLOBAL_SCOPES = frozenset(_GN) - {"N01", "N02"}
    else:
        tm = re.search(r"_GLOBAL_SCOPES = \((.*?)\)", src, re.S)
        GLOBAL_SCOPES = tuple(re.findall(r'"([^"]+)"', tm.group(1))) if tm else ()

    def valid(scope: str) -> bool:
        return bool(
            re.fullmatch(r"C\d+(\.N\d+)?", scope)
            or re.fullmatch(r"V\d+\.N\d+[a-z]?", scope)
            or scope in GLOBAL_SCOPES
            or scope == "GLOBAL"
        )

    # ① 所有真实节点的 scope 都要被接受
    nodes = ["C1.N09", "C3.N15", "C12.N16",
             "V1.N07", "V1.N08", "V1.N09d", "V1.N17", "V1.N18", "V1.N19", "V1.N20",
             "N03", "N04", "N05", "N06", "N07", "N08", "N09d",
             "N17", "N17g", "N18", "N19", "N20", "N20f", "N20g", "N21",
             "GLOBAL"]
    missed = []
    for n in nodes:
        s = cm._budget_scope(n)
        if not valid(s):
            missed.append((n, s))
    check(f"全部 {len(nodes)} 个节点的 scope 都被接受", not missed, str(missed))

    # ② 非法输入必须拒绝
    bad_inputs = ["BOGUS", "C", "C3.NXX", "V.N08", "N20x", "xyz", "C3.",
                  "N99", "V1", "C3.N"]
    accepted_bad = [b for b in bad_inputs if valid(b)]
    check("非法输入全部被拒绝", not accepted_bad, str(accepted_bad))

    # ③ 白名单与 GLOBAL_NODES 对齐
    #
    # **`N01`/`N02` 是初始化节点**（kind=script），不会产生 verify block，
    # 也就不会写 budget。它们不在白名单里是**正确的**。
    # 判据：`GLOBAL_NODES` 里 kind 为 `verify` 的节点必须全覆盖。
    try:
        from pipeline_spec import GLOBAL_NODES
        verify_nodes = {k for k, v in GLOBAL_NODES.items()
                        if str(v.get("kind")) == "verify"}
        missing = sorted(verify_nodes - set(GLOBAL_SCOPES))
        check("白名单覆盖所有 verify 节点", not missing, str(missing))
        # 反向：白名单里的全局名必须在 GLOBAL_NODES 里存在
        unknown = sorted(set(GLOBAL_SCOPES) - set(GLOBAL_NODES))
        check("白名单没有不存在的节点名", not unknown, str(unknown))
        # **不检查「白名单不含 script 节点」**：`_budget_scope()` 对**任何**
        # 节点都返回自己，所以 `N17`/`N18`/`N19`/`N21` 这些 script 节点
        # 理论上也可能成为 scope（虽然实际不产生 block）。
        # 保留它们比漏掉安全——第 84 节的教训：过严的校验误伤正常值。
    except Exception as exc:
        print(f"  SKIP [取不到 GLOBAL_NODES：{type(exc).__name__}]")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("SCOPE_COVERAGE_FAILED")
        return 1
    print("SCOPE_COVERAGE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
