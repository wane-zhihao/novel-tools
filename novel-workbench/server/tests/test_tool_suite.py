#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_tool_suite.py — 跑 platforms/_core/tools 下的全部测试

**为什么要有**（2026-11-29）：

第 61 节发现 `server/tests` 里有 3 个夹具从未被全量回归调用。
这轮查**工具目录**，发现更严重的：`platforms/_core/tools` 下有
**30 个 `test_*.py`**，从来没有任何东西跑过它们。

跑了一遍，**32 个通过、2 个失败**——而且两个都是真问题：

**① `test_qimao_benchmark.py`：夹具自己不合格**

```python
p = CLEAN_PARA if len(paras) % 3 else CLEAN_DIALOG if len(paras) % 3 == 1 else CLEAN_PARA_2
```

`len(paras) % 3` 为真（1 或 2）时取 `CLEAN_PARA`，只有为 0 时才检查 `== 1`
——**0 永远不等于 1，`CLEAN_DIALOG` 一次都没被选中**。

于是这份「干净正文」对话占比 0%，probe 判它「对话严重缺失」，
而夹具却用它断言「干净正文不应有 BLOCK」。**夹具自己不合格。**

**② `test_cli_contracts.py`：integrity 清单失配**

`recalibrate.py` 的 integrity 检查记录 `works/**` 的哈希。
本会话修了投稿包生成逻辑 → 文件变了 → 清单失配 → 报 rc=1。
**这不是缺陷，是设计意图**（防止意外改 works）。合法变更后
按文档跑 `recalibrate.py --snapshot-integrity` 重建即可。

### 本夹具

遍历跑 `platforms/_core/tools` 下所有 `test_*.py`，任一失败即红。
**遍历而不是列举**——新增测试自动纳入，不会漏（第 70 节的教训）。

跑法：
  python -X utf8 server/tests/test_tool_suite.py
  → 全过打印 TOOL_SUITE_OK 并 exit 0
"""
import subprocess
import sys
from pathlib import Path

TOOLS = Path(r"F:\小说\platforms\_core\tools")
FAILS: list[str] = []


def main() -> int:
    print("== tools 目录全部测试 ==")
    if not TOOLS.is_dir():
        print(f"  FAIL [目录不在：{TOOLS}]")
        print("TOOL_SUITE_FAILED")
        return 1

    tests = sorted(p for p in TOOLS.glob("test_*.py"))
    print(f"  发现 {len(tests)} 个测试文件")

    failed: list[tuple[str, str]] = []
    passed = 0
    for t in tests:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(t)],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", check=False, cwd=str(TOOLS))
        if r.returncode == 0:
            passed += 1
        else:
            tail = (r.stdout or "") + (r.stderr or "")
            failed.append((t.name, tail[-400:]))

    print(f"  通过 {passed} / {len(tests)}")
    if failed:
        for name, tail in failed:
            print(f"\n  FAIL [{name}]")
            for ln in tail.splitlines()[-6:]:
                print(f"        {ln[:150]}")
        FAILS.extend(n for n, _ in failed)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("TOOL_SUITE_FAILED")
        return 1
    print("TOOL_SUITE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
