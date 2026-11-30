#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_prompt_tool_names.py — prompt 里的工具名必须与 harness 一致

**为什么要有**（2026-11-29 实测）：

编排者派活时把 `next` 返回的 `subagent_prompt` 原样交给 subagent。
实测 N03 的 prompt 写着：

    第一步，只读这三份资料（用 read_file，路径照抄即可）
    第二步，读完立即用 write_file 把报告写入 …

**而本 harness 的工具叫 `read` / `write`，不叫 `read_file` / `write_file`。**
subagent 照着 prompt 做会找不到工具。

全仓 4 处（N03 两处 + 章节 writer 两处）。这些是**实际派活的指令**，
名字错了 subagent 就卡住——而编排者不会知道为什么。

### 修法

不硬编码某个 harness 的名字，而是**说明当前名字 + 提示可能不同**：

```
用**读文件工具**（本 harness 里叫 `read`，别的 harness 可能叫 `read_file`）
用**写文件工具**（本 harness 叫 `write`）
```

这样换 harness 时不用再改一遍。

### 本夹具断言

① prompt 里不出现「裸的」`read_file` / `write_file` 作为指令
   （出现在「别的 harness 可能叫…」这种说明里是允许的）；
② prompt 里明确提到了本 harness 的工具名 `read` / `write`；
③ 遍历所有节点的 prompt，不只查 N03。

跑法：
  python -X utf8 server/tests/test_prompt_tool_names.py
  → 全过打印 PROMPT_TOOLS_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def main() -> int:
    print("== prompt 工具名必须与 harness 一致 ==")
    src = (SCRIPTS / "pipeline_spec.py").read_text(encoding="utf-8")

    # ① 检查「作为指令使用」的 read_file/write_file
    #    允许出现在说明性文字里（「别的 harness 可能叫 read_file」）
    offenders = []
    for i, ln in enumerate(src.splitlines(), 1):
        if not re.search(r"read_file|write_file", ln):
            continue
        # 说明性上下文放行
        if any(k in ln for k in ("可能叫", "别的 harness", "有的 harness", "有的叫")):
            continue
        offenders.append((i, ln.strip()[:100]))
    check("没有把 read_file/write_file 当指令用",
          not offenders,
          f"{len(offenders)} 处：{offenders[:2]}")

    # ② 必须明确提到本 harness 的工具名
    check("prompt 里提到了 `read`", "`read`" in src, "没提到读文件工具名")
    check("prompt 里提到了 `write`", "`write`" in src, "没提到写文件工具名")

    # ③ 遍历所有节点 prompt，实际渲染一遍确认
    try:
        from pipeline_spec import GLOBAL_NODES
        bad_nodes = []
        for nid, n in sorted(GLOBAL_NODES.items()):
            p = str(n.get("prompt") or "")
            # 裸指令形式：`用 read_file` / `用 write_file`
            if re.search(r"用\s*`?(?:read_file|write_file)`?", p):
                bad_nodes.append(nid)
        check("所有全局节点的 prompt 无裸工具名", not bad_nodes, str(bad_nodes))
    except Exception as exc:
        check("能加载 GLOBAL_NODES", False, f"{type(exc).__name__}: {exc}")

    # ④ 章节节点：源码里的 writer prompt 段落
    check("章节 writer 段也用了 `write`",
          "单次 `write`" in src, "章节 prompt 仍是 write_file")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("PROMPT_TOOLS_FAILED")
        return 1
    print("PROMPT_TOOLS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
