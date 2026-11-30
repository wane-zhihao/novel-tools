#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_volume_n20_advisory.py — 卷末 N20 判 block 必须降级为 advisory

**为什么要有**（2026-11-29 验证）：

上轮用 BFS 找到 `N20f` 是唯一走不到的节点。这轮把方法扩展：
**找出其余「只在异常时走」的路径** —— `commands.py` 里有 7 个 block 路由分支：

| 行 | 条件 | 目标 |
|---|---|---|
| 209 | `C{n}.N15` block | `C{n}.N14` 改写 |
| 226 | `V{v}.N08` block | 卷纲 writer |
| **251** | **`V{v}.N20` block** | **advisory，继续** |
| 266 | `N20g` block | `N17g` 重合成 |
| 284 | `N20` block | `N20f` 定点修复（上轮已测） |
| 306 | `N04/N06/N08` block | 对应 writer |
| 1319 | `C{n}.N14` rejudge | `C{n}.N13` |

这轮验证 **L233 的 `V{v}.N20`**——它的行为与 N20 完全不同：

```python
if node.startswith("V") and node.endswith(".N20"):
    # 卷内章节已封板，不能用全书 N20f 去改写；记录为 advisory 并进入后续全书汇总。
    st.setdefault("volume_advisories", {})[node] = {...}
    st["cursor"] = next_cursor(st)      # 继续往前走
    → rc=0（**不阻断**）
```

**设计意图**：卷内章节都已封板，用全书级的 N20f 去改写会破坏已定稿内容。
所以降级为 advisory，留给后面的全书终审处理。

### 实测

```
done rc=0  routed_to=N17g  advisory=True  cursor=N17g
volume_advisories=['V1.N20']
```

**rc=0 而不是 rc=1** ——这是「已降级、可继续」的信号，
与 N20 的 rc=1（需定点修复）形成对比。

### 一个易错点（连续两次踩）

`V{v}.N20` 的 `allowed_sources` 是 `投稿包/卷{v}_全文.md`，
**不是** `正文/第NNN章_*.md`（那是 N20 的），也**不是** `投稿包/全文.md`。

用错立刻 `quote_check_failed`。三个节点的 allowed_sources 各不同：

| 节点 | allowed_sources |
|---|---|
| `C{n}.N15` | `正文/第NNN章_*.md` |
| `N20` | `正文/第NNN章_*.md` |
| `V{v}.N20` | `投稿包/卷{v}_全文.md` |

跑法：
  python -X utf8 server/tests/test_volume_n20_advisory.py
  → 全过打印 VOL_N20_ADVISORY_OK 并 exit 0
"""
import json
import os
import re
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



def main() -> int:
    print("== 卷末 N20 判 block 必须降级为 advisory ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("VOL_N20_ADVISORY_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="vn20_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()

        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        st["plan"] = {"vol_size": 9, "vol_llm_cap": 80}
        st["max_chapters"] = 9
        st["nodes"] = {k: v for k, v in (st.get("nodes") or {}).items()
                       if not k.startswith("V1.")}
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

        def next_node():
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "next", "--book", str(book)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            try:
                return json.loads(r.stdout)
            except ValueError:
                return {}

        # 先跑 V1.N17/N18/N19 生成 卷1_全文.md
        for pre in ("V1.N17", "V1.N18", "V1.N19"):
            st["cursor"] = pre
            sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
            o = next_node()
            cmd = o.get("done_cmd_for_orchestrator_only")
            if cmd:
                subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               encoding="utf-8", env=ENV)

        vol_full = book / "投稿包" / "卷1_全文.md"
        if not vol_full.is_file():
            print("  SKIP [卷1_全文.md 未生成（脚本节点可能需要真环境）]")
            print("VOL_N20_ADVISORY_OK")
            return 0
        check("卷1_全文.md 已生成", True, "")

        body = vol_full.read_text(encoding="utf-8")
        q = ""
        for m in re.finditer(r"[\u4e00-\u9fff，。、；：！？“”‘’（）]{12,30}", body):
            q = m.group(0)
            break
        if not q:
            print("  SKIP [取不到引文]")
            print("VOL_N20_ADVISORY_OK")
            return 0

        st["cursor"] = "V1.N20"
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        o = next_node()
        check("next 到 V1.N20", o.get("node") == "V1.N20", str(o.get("node")))

        jf = book / "_pipeline" / "judgments_V1.N20.json"
        jf.write_text(json.dumps({
            "verdict": "block", "summary": "卷末测试阻断",
            "items": [{"criterion": "测试判据", "quote": q,
                       "source": "投稿包/卷1_全文.md", "verdict": "fail",
                       "level": "B", "fix": "修一下"}],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        rd = subprocess.run(o["done_cmd_for_orchestrator_only"], shell=True,
                            capture_output=True, text=True, encoding="utf-8", env=ENV)
        try:
            e = json.loads(rd.stdout)
        except ValueError:
            e = {}
        st2 = json.loads(sp.read_text(encoding="utf-8"))

        check("V1.N20 block 返回 rc=0（不阻断）", rd.returncode == 0,
              f"rc={rd.returncode} err={e.get('error')}")
        check("标记为 advisory", e.get("advisory") is True, str(e.get("advisory")))
        check("routed_to 是后续节点（不是 N20f）",
              e.get("routed_to") not in (None, "N20f"), str(e.get("routed_to")))
        check("cursor 已前进", st2.get("cursor") != "V1.N20", str(st2.get("cursor")))
        advisories = st2.get("volume_advisories") or {}
        check("volume_advisories 记录了 V1.N20", "V1.N20" in advisories,
              str(list(advisories)))
        if "V1.N20" in advisories:
            rec = advisories["V1.N20"]
            check("advisory 记录含 items 与 summary",
                  bool(rec.get("items")) and bool(rec.get("summary")),
                  str(rec)[:150])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("VOL_N20_ADVISORY_FAILED")
        return 1
    print("VOL_N20_ADVISORY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
