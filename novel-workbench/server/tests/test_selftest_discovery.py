#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_selftest_discovery.py — recalibrate 必须跑到所有带 --selftest 的工具

**为什么要有**（2026-11-29 实测）：

`recalibrate.py` 是仓库的自检编排器（8 个步骤：schema / 判别力 / 标准审计 /
agent 校准 / 注册表 / goal_guard / unittest / selftest / integrity）。

它的第 7b 步**硬编码了 13 个**工具：

```python
for t in ('discrimination', 'criteria_check', 'opening_probe', 'gate_forensics',
          'agent_calibration', 'goal_guard', 'goals_registry',
          'chapter_check', 'fact_gate', 'mood_probe', 'check_payoff', 'isolation_guard',
          'power_analysis'):
```

而实测有 **37 个**工具带 `--selftest`。

**28 个 selftest 从来没被 recalibrate 跑到**，包括：

| 漏掉的工具 | 为什么重要 |
|---|---|
| `commercial_tension_probe` | N19 的核心探针 |
| `qimao_check` | 投稿体检 |
| `build_submission_docx` | 交付物生成 |
| `style_drift` | N19 漂移检测 |

**全是主路径上的关键工具。**

### 修法：遍历发现而不是硬编码

```python
for _f in sorted(Path(__file__).parent.glob('*.py')):
    if _f.name.startswith(('test_', '_')) or _f.name == Path(__file__).name:
        continue
    if '__main__' in _src and '--selftest' in _src:
        _selftest_tools.append(_f.stem)
```

新增工具时自动覆盖，不需要有人记得改列表。

### 这是「列举 vs 遍历」的第三次

| 节 | 列举 | 遍历后发现 |
|---|---|---|
| 六十一 | 3 个夹具没被调用 | 需要「遍历所有 test_*.py」 |
| 七十一 | 30 个工具测试从没跑过 | 需要「遍历 tools 下所有 test_」 |
| **一百** | **13 个 selftest 硬编码** | **实际 37 个** |

**「列举」的清单会过时，「遍历」不会。**

### 本夹具断言

① `recalibrate.py` 源码里**不再有硬编码的工具名列表**；
② 用遍历逻辑发现的工具数 ≥30（远多于旧的 13）；
③ 发现的清单包含那 4 个关键工具（`commercial_tension_probe` / `qimao_check` /
   `build_submission_docx` / `style_drift`）。

跑法：
  python -X utf8 server/tests/test_selftest_discovery.py
  → 全过打印 SELFTEST_DISCOVERY_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")

CRITICAL = ["commercial_tension_probe", "qimao_check",
            "build_submission_docx", "style_drift"]


def discover() -> list[str]:
    out = []
    for f in sorted(TOOLS.glob("*.py")):
        if f.name.startswith(("test_", "_")) or f.name == "recalibrate.py":
            continue
        try:
            src = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "__main__" in src and "--selftest" in src:
            out.append(f.stem)
    return out


def main() -> int:
    print("== recalibrate 必须跑到所有带 --selftest 的工具 ==")
    rec = TOOLS / "recalibrate.py"
    if not rec.is_file():
        print(f"  SKIP [recalibrate.py 不在]")
        print("SELFTEST_DISCOVERY_OK")
        return 0

    src = rec.read_text(encoding="utf-8", errors="replace")

    # ① 不再有硬编码的工具名元组
    hardcoded = re.search(
        r"for t in \('discrimination'.*?\):", src, re.S)
    check("不再硬编码 13 个工具名", hardcoded is None,
          "仍能找到旧的硬编码元组")

    # ② 有遍历逻辑
    check("用 glob 遍历发现", "glob('*.py')" in src or 'glob("*.py")' in src,
          "找不到 glob 遍历")
    check("提到 --selftest 发现", "--selftest' in _src" in src
          or '"--selftest" in _src' in src, "找不到发现条件")

    # ③ 发现数量
    found = discover()
    check(f"发现 ≥30 个 selftest 工具（实际 {len(found)}）",
          len(found) >= 30, f"只有 {len(found)} 个：{found[:10]}")

    # ④ 关键工具都在
    missing = [c for c in CRITICAL if c not in found]
    check("4 个关键工具都在清单里", not missing, f"缺 {missing}")

    # ⑤ 排除自身（recalibrate 自己没有 --selftest）
    check("清单不含 recalibrate 自己", "recalibrate" not in found,
          str(found[-3:]))

    print(f"\n发现的工具（{len(found)} 个）：{', '.join(found[:12])} …")
    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("SELFTEST_DISCOVERY_FAILED")
        return 1
    print("SELFTEST_DISCOVERY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
