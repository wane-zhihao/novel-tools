#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_evidence_covers_outputs.py — prompt 要求的产物必须全被 evidence 覆盖

**为什么要有**（2026-11-29 实测）：

N05 的 prompt 写着：

    读取 …/大纲/选题报告.md 的结论一节，产出 5 个设定文件：
      设定/题材定位.md  设定/文风.md  设定/角色.md  设定/世界观.md  设定/势力.md

而 `evidence` 只写了一个：

```python
"evidence": "设定/题材定位.md", "min_size": 300,
```

**实测**：只写 1 个文件 → `done rc=0` 放行，`设定/` 下只有 `题材定位.md`，
其余 4 个（文风/角色/世界观/势力）缺失——**而下游 N07 卷纲、N09 细纲、
N12 正文都要读它们**。

`_evidence_matches_spec()` 本来就支持列表（`if isinstance(patterns, str):
patterns = [patterns]`，且末尾有「期望证据未提供」的检查），只是这里没写。

### 本夹具断言

① N05 的 evidence 是列表，且覆盖 prompt 里提到的**全部 5 个**设定文件；
② 遍历所有节点：prompt 里「产出」的文件都必须出现在 evidence 里；
③ `_evidence_matches_spec` 对缺文件的情况确实报错（不是空实现）。

跑法：
  python -X utf8 server/tests/test_evidence_covers_outputs.py
  → 全过打印 EVIDENCE_COVER_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def as_list(ev) -> list[str]:
    if not ev:
        return []
    if isinstance(ev, str):
        return [ev]
    return [str(x) for x in ev]


def main() -> int:
    print("== prompt 要求的产物必须全被 evidence 覆盖 ==")
    try:
        from pipeline_spec import GLOBAL_NODES
    except Exception as exc:
        print(f"  FAIL [导入：{type(exc).__name__}: {exc}]")
        print("EVIDENCE_COVER_FAILED")
        return 1

    # ① N05 专项
    n05 = GLOBAL_NODES.get("N05") or {}
    ev5 = as_list(n05.get("evidence"))
    want5 = ["设定/题材定位.md", "设定/文风.md", "设定/角色.md",
             "设定/世界观.md", "设定/势力.md"]
    missing5 = [x for x in want5 if x not in ev5]
    check("N05 evidence 覆盖全部 5 个设定文件", not missing5, f"缺 {missing5}")
    check("N05 evidence 是列表形式（不是单文件）",
          isinstance(n05.get("evidence"), list), str(type(n05.get("evidence"))))

    # ② 遍历所有节点：prompt 里**明确要求产出**的文件都要在 evidence 里
    #
    # 判定要看「产出」这个动词，而不是文件出现的**位置**——
    # 第一版用「前 30 字里有『读取』就跳过」，结果 N06 的 prompt
    # 「校验 设定/文风.md …」被误判成产出。按动词判更准。
    problems = []
    for nid, n in sorted(GLOBAL_NODES.items()):
        # **只查 llm 节点**：verify 节点的产物是裁决文件，
        # prompt 里出现的「卷纲/细纲」是它**读取并引用**的对象，不是产出。
        if n.get("kind") != "llm":
            continue
        p = str(n.get("prompt") or "")
        if not p:
            continue
        ev = set(as_list(n.get("evidence")))
        if not ev:
            continue
        # 只取「产出/写入/落盘」后面紧跟的文件清单（到句号或换行为止）
        for m in re.finditer(r"(?:产出|写入|落盘)[：:]?\s*([^\n。]{0,200})", p):
            chunk = m.group(1)
            for f in re.findall(r"(?:设定|大纲|追踪)/[^\s，。（）【】]+\.md", chunk):
                if f not in ev and not any(fnmatch_ok(f, e) for e in ev):
                    problems.append((nid, f))
    check("所有 llm 节点：prompt 明确要求产出的文件都在 evidence 里",
          not problems, f"{len(problems)} 处：{problems[:4]}")

    # ③ `_evidence_matches_spec` 真的会报缺文件
    try:
        from commands import _evidence_matches_spec
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="ev_"))
        try:
            book = tmp / "b"
            (book / "设定").mkdir(parents=True)
            (book / "设定" / "题材定位.md").write_text("x" * 400, encoding="utf-8")
            spec = {"evidence": ["设定/题材定位.md", "设定/文风.md"]}
            files = [book / "设定" / "题材定位.md"]
            err = _evidence_matches_spec(book, spec, files)
            check("缺文件时 _evidence_matches_spec 报错", err is not None,
                  f"返回 None（没检查）")
            check("报错点名了缺哪个文件",
                  err is not None and "文风" in str(err), str(err)[:120])
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    except Exception as exc:
        check("能测 _evidence_matches_spec", False, f"{type(exc).__name__}: {exc}")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("EVIDENCE_COVER_FAILED")
        return 1
    print("EVIDENCE_COVER_OK")
    return 0


def fnmatch_ok(path: str, pattern: str) -> bool:
    import fnmatch
    return fnmatch.fnmatch(path, pattern)


if __name__ == "__main__":
    sys.exit(main())
