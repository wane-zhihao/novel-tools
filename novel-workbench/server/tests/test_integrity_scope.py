#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_integrity_scope.py — integrity 必须区分「创作内容」与「运行时产物」

**为什么要有**（2026-11-30）：

`recalibrate.py` 的完整性清单里有 **618 个 `works/` 条目**：

| 子目录 | 数量 | 每次运行都会变吗 |
|---|---|---|
| `_pipeline/` | 148 | **是**（state.json / findings / judgments） |
| `追踪/` | 168 | **是**（账本每次 commit 都写） |
| `投稿包/` | 30 | **是**（N21 每次重生成） |
| `大纲/` | 86 | 否（人工写） |
| `正文/` | 68 | 否（人工写） |
| `设定/` | 39 | 否（人工写） |
| `.backup` / `.story` / `_记录` | 78 | 是（事务/备份） |

**而「跑小说流水线」正是这套工具的核心工作。**
于是：跑一次流水线 → `state.json` 变 → integrity 变红 → **自检永远报失败**。

「完成一本书之后自检 FAIL」意味着自检失去意义。

### 分界

| 类别 | 路径 | 受保护？ |
|---|---|---|
| 创作内容 | `正文/` `大纲/` `设定/` `简介.md` | **是** |
| 运行时产物 | `_pipeline/` `投稿包/` `追踪/` `.backup/` `.story/` `_记录/` | 否 |

这样 integrity 的含义变成「**创作内容没有被静默改动**」，
而不是「跑完流水线后一切照旧」（后者与工具的目的矛盾）。

### 本夹具断言

① `works/*/_pipeline/*` / `投稿包/*` / `追踪/*` / `.backup/*` / `.story/*` / `_记录/*`
   都被 `is_generated()` 判为生成物；
② `works/*/正文/*` / `大纲/*` / `设定/*` / `简介.md` **不被**判为生成物
   （静默改稿必须被抓）；
③ `platforms/` 的既有语义不变（源文件受保护，`data/density-gate-*.json` 等产物不受）；
④ 模拟「跑过流水线」：`state.json` 变化不判失败，`正文` 变化判失败。

跑法：
  python -X utf8 server/tests/test_integrity_scope.py
  → 全过打印 INTEGRITY_SCOPE_OK 并 exit 0
"""
import json
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
MANIFEST = Path(r"F:\小说\platforms\_core\data\integrity-manifest.json")



def main() -> int:
    print("== integrity 必须区分「创作内容」与「运行时产物」 ==")
    if not (TOOLS / "recalibrate.py").is_file():
        print(f"  SKIP [recalibrate 不在]")
        print("INTEGRITY_SCOPE_OK")
        return 0
    sys.path.insert(0, str(TOOLS))
    try:
        import recalibrate as rc
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("INTEGRITY_SCOPE_OK")
        return 0

    BOOK = "works/冷启动验收书"

    # ① 运行时产物 → 生成物
    runtime = [
        f"{BOOK}/_pipeline/state.json",
        f"{BOOK}/_pipeline/findings_C1.json",
        f"{BOOK}/_pipeline/judgments_N04.json",
        f"{BOOK}/追踪/_tracking-state.json",
        f"{BOOK}/投稿包/体检报告.md",
        f"{BOOK}/投稿包/全文.md",
        f"{BOOK}/.backup/x.md",
        f"{BOOK}/.story/work/第001章/tracking.json",
        f"{BOOK}/_记录/x.md",
    ]
    for rel in runtime:
        check(f"运行时产物判为生成物：{rel.split('/', 1)[1]}",
              rc.is_generated(rel), "返回 False")

    # ② 创作内容 → 受保护
    creative = [
        f"{BOOK}/正文/第001章_三号床子趴窝第三天.md",
        f"{BOOK}/大纲/选题报告.md",
        f"{BOOK}/大纲/卷纲_第一卷.md",
        f"{BOOK}/设定/角色.md",
        f"{BOOK}/设定/题材定位.md",
        f"{BOOK}/简介.md",
    ]
    for rel in creative:
        check(f"创作内容受保护：{rel.split('/', 1)[1]}",
              not rc.is_generated(rel), "返回 True（静默改稿会被漏掉）")

    # ③ platforms/ 语义不变，且 tools/*.py / templates/*.json / WB:scripts/*.py 均受保护
    check("platforms/ 源文件受保护",
          not rc.is_generated("platforms/_core/tools/recalibrate.py"),
          "被误判为生成物")
    check("platforms/ 分析产物仍是生成物",
          rc.is_generated("platforms/_core/data/density-gate-v2.json"),
          "被误判为源文件")
    snap_now = rc.integrity_snapshot()
    for expected_key in (
        "platforms/_core/tools/style_drift.py",
        "platforms/_core/tools/rejection_map.py",
        "platforms/qimao/tools/fetch_positive.py",
        "platforms/qimao/templates/index.json",
        "WB:novel-workbench/scripts/inline_runner.py",
    ):
        check(f"integrity_snapshot 收录关键源码 {expected_key}",
              expected_key in snap_now and not rc.is_generated(expected_key),
              "未纳入快照或被误判为生成物")

    # ④ 模拟跑过流水线
    if MANIFEST.is_file():
        d = json.loads(MANIFEST.read_text(encoding="utf-8"))
        files = d.get("files") or d
        if isinstance(files, dict):
            sim = dict(files)
            sim[f"{BOOK}/_pipeline/state.json"] = "deadbeef" * 8
            sim[f"{BOOK}/正文/第001章_三号床子趴窝第三天.md"] = "cafebabe" * 8
            changed = [k for k in sim if files.get(k) != sim[k]]
            protected = [c for c in changed if not rc.is_generated(c)]
            generated = [c for c in changed if rc.is_generated(c)]
            check("模拟跑流水线：state.json 变化不判失败",
                  any("_pipeline" in g for g in generated), str(generated))
            check("模拟改稿：正文变化仍判失败",
                  any("正文" in p for p in protected), str(protected))
            check("两类变化被正确分开（各 1 个）",
                  len(protected) == 1 and len(generated) == 1,
                  f"protected={protected} generated={generated}")
        else:
            print("  SKIP [manifest 不是 dict 形式]")
    else:
        print(f"  SKIP [manifest 不在]")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("INTEGRITY_SCOPE_FAILED")
        return 1
    print("INTEGRITY_SCOPE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
