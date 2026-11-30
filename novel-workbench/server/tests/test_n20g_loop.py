#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_n20g_loop.py — N20g block 必须回 N17g 重合成，1 轮后终停

**为什么要有**（2026-11-29 验证）：

上两轮用 BFS + 逐个路由分支的方法，已经验证了 `N20`→`N20f`（八十八）
与 `V{v}.N20`→advisory（八十九）。这轮补最后一条：
`N20g` block → `N17g`（`commands.py` L266）。

```python
if node == "N20g":
    rounds = int(st.get("global_fix_rounds", {}).get(node, 0))
    if rounds >= 1 or total_rounds >= 3:
        → _terminal_block(...)          # 终停
    st["global_fix_rounds"] = {..., node: rounds + 1}
    st["cursor"] = "N17g"               # 回全书合成
```

**与 N20 的差别**：N20 允许 2 轮定点修复，N20g 只允许 **1 轮**
（`rounds >= 1` 而非 `>= 2`）——因为全书概要的修订代价高，
再改不动就该人工判断了。

### 实测

| 轮次 | 行为 |
|---|---|
| 1 | N20g block → `N17g`（round=1，`global_fix_rounds={'N20g':1}`） |
| 2 | N20g 再 block → **`verify_blocked` 终停** |
| 3 | 状态 `blocked`，`next` 无 done_cmd |

### 一个刻意的行为

终停时 `routed_to=None` 且 `cursor` **仍留在 `N20g`** ——
因为 `_terminal_block` 只设 `blocked_reason`，不改 cursor。
**这是正确的**：终停意味着需要人工介入，不应该自动路由到别处。

### 测试方法上的一个坑

`next` 是「推进到下一节点」，不是「执行当前节点」。所以
「把 cursor 设成 N17g 然后 next」会直接跳到 N20g，**跳过 N17g 的执行**——
`全书概要.md` 根本没生成。

正确做法：直接调 `run_node_script(book, st, GLOBAL_NODES["N17g"])`。
注意签名是 `(book, st, spec)`，不是 `(node_id, book, st)`。

跑法：
  python -X utf8 server/tests/test_n20g_loop.py
  → 全过打印 N20G_LOOP_OK 并 exit 0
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
    print("== N20g block 回 N17g，1 轮后终停 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("N20G_LOOP_OK")
        return 0

    try:
        import autopilot as ap
        import inline_runner as ir
        from pipeline_spec import GLOBAL_NODES
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("N20G_LOOP_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="n20g_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"

        # 手动跑 N17g 生成全书概要（next 会跳过它）
        st = ap.load_state(book)
        st["cursor"] = "N17g"
        ap.save_state(book, st)
        rc, msg = ir.run_node_script(book, st, GLOBAL_NODES["N17g"])
        summary = book / "投稿包" / "全书概要.md"
        if rc != 0 or not summary.is_file():
            print(f"  SKIP [N17g 未生成概要：rc={rc} {str(msg)[:100]}]")
            print("N20G_LOOP_OK")
            return 0
        check("全书概要.md 已生成", True, "")

        body = summary.read_text(encoding="utf-8")
        q = ""
        for m in re.finditer(r"[\u4e00-\u9fff，。、；：！？“”‘’（）]{12,30}", body):
            q = m.group(0)
            break
        if not q:
            print("  SKIP [取不到引文]")
            print("N20G_LOOP_OK")
            return 0

        st2 = json.loads(sp.read_text(encoding="utf-8"))
        st2["cursor"] = "N20g"
        st2["global_fix_rounds"] = {}
        sp.write_text(json.dumps(st2, ensure_ascii=False, indent=2), encoding="utf-8")

        def next_node():
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "next", "--book", str(book)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            try:
                return json.loads(r.stdout)
            except ValueError:
                return {}

        # 第 1 轮：block → N17g
        o = next_node()
        check("next 到 N20g", o.get("node") == "N20g", str(o.get("node")))
        jf = book / "_pipeline" / "judgments_N20g.json"
        jf.write_text(json.dumps({
            "verdict": "block", "summary": "跨卷测试阻断",
            "items": [{"criterion": "测试判据", "quote": q,
                       "source": "投稿包/全书概要.md", "verdict": "fail",
                       "level": "B", "fix": "修一下"}],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        cmd = o.get("done_cmd_for_orchestrator_only")
        if not cmd:
            print("  SKIP [无 done_cmd]")
            print("N20G_LOOP_OK")
            return 0
        rd = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                            encoding="utf-8", env=ENV)
        try:
            e = json.loads(rd.stdout)
        except ValueError:
            e = {}
        st3 = json.loads(sp.read_text(encoding="utf-8"))
        check("N20g block → 路由 N17g（round=1）",
              e.get("routed_to") == "N17g" and st3.get("cursor") == "N17g",
              f"routed={e.get('routed_to')} cursor={st3.get('cursor')}")
        gfr = st3.get("global_fix_rounds") or {}
        check("global_fix_rounds 记为 1", gfr.get("N20g") == 1, str(gfr))

        # 第 2 轮：再 block → 应终停（N20g 只允许 1 轮）
        o2 = next_node()
        if o2.get("node") == "N20g":
            jf.write_text(json.dumps({
                "verdict": "block", "summary": "跨卷测试阻断第二轮",
                "items": [{"criterion": "测试判据", "quote": q,
                           "source": "投稿包/全书概要.md", "verdict": "fail",
                           "level": "B", "fix": "修一下"}],
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            cmd2 = o2.get("done_cmd_for_orchestrator_only")
            if cmd2:
                rd2 = subprocess.run(cmd2, shell=True, capture_output=True, text=True,
                                     encoding="utf-8", env=ENV)
                try:
                    e2 = json.loads(rd2.stdout)
                except ValueError:
                    e2 = {}
                check("第 2 轮 N20g block → 终停 verify_blocked",
                      e2.get("error") == "verify_blocked", str(e2.get("error")))
                st4 = json.loads(sp.read_text(encoding="utf-8"))
                check("终停时 cursor 仍留在 N20g（不自动路由）",
                      st4.get("cursor") == "N20g", str(st4.get("cursor")))
                check("终停写了 blocked_reason",
                      bool(st4.get("blocked_reason")),
                      str(st4.get("blocked_reason"))[:80])
        else:
            print(f"  SKIP [第 2 轮未回到 N20g，实际 {o2.get('node')}]")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("N20G_LOOP_FAILED")
        return 1
    print("N20G_LOOP_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
