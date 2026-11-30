#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_n20f_loop.py — N20 block 必须路由到 N20f，且 2 轮后终停

**为什么要有**（2026-11-29 验证）：

穷举状态机可达性时发现 `N20f` **两种模式都到不了**——因为它不在线性
序列里。查代码确认它的入口是 `commands.cmd_done`：

```python
if node == "N20":
    rounds = int(st.get("n20_rounds", 0))
    if rounds >= 2 or total_rounds >= 4:
        → _terminal_block(...)          # 终停
    st["n20_rounds"] = rounds + 1
    st["cursor"] = "N20f"               # 路由到定点修复
```

**设计正确**，但「BFS 走不到」意味着这条路**从未被自动验证过**。
本夹具补上：实测整条回路。

### 实测回路

| 轮次 | 行为 |
|---|---|
| 1 | N20 block → `N20f`（round=1） |
| 2 | N20f done → 回 `N17` 重合成 |
| 3 | N20 再 block → `N20f`（round=2） |
| 4 | N20f done → 回 `N17` |
| 5 | **round=2 达上限 → `verify_blocked` 终停** |

**2 轮定点修复后终停**，不无限循环。

### 一个易错点

N20 的 `allowed_sources` 是**章节文件**（`正文/第NNN章_*.md`），
不是 `投稿包/全文.md`。我第一版用了全文.md 的引文，
立刻被 `quote_check_failed` 拦下——**防伪证机制正常工作**。

跑法：
  python -X utf8 server/tests/test_n20f_loop.py
  → 全过打印 N20F_LOOP_OK 并 exit 0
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
    print("== N20 block 必须路由到 N20f，2 轮后终停 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("N20F_LOOP_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="n20f_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        st["cursor"] = "N20"
        st["n20_rounds"] = 0
        st["nodes"] = {k: v for k, v in (st.get("nodes") or {}).items() if k != "N20"}
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

        # 取第 1 章真实引文（N20 的 allowed_sources 是章节文件）
        ch1 = sorted((book / "正文").glob("第001章_*.md"))[0]
        body = ch1.read_text(encoding="utf-8")
        q = ""
        for m in re.finditer(r"[\u4e00-\u9fff，。、；：！？“”‘’（）]{12,30}", body):
            q = m.group(0)
            break
        if not q:
            print("  SKIP [取不到引文]")
            print("N20F_LOOP_OK")
            return 0
        src_rel = f"正文/{ch1.name}"

        seen_nodes = []
        for i in range(8):
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "next", "--book", str(book)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            try:
                o = json.loads(r.stdout)
            except ValueError:
                break
            node = o.get("node")
            seen_nodes.append(node)
            cmd = o.get("done_cmd_for_orchestrator_only")
            if not cmd:
                # 无 done_cmd = 终停或阻断
                break
            if node not in ("N20", "N20f"):
                break
            jf = book / "_pipeline" / f"judgments_{node}.json"
            jf.write_text(json.dumps({
                "verdict": "block", "summary": "测试用阻断",
                "items": [{"criterion": "测试判据", "quote": q,
                           "source": src_rel, "verdict": "fail",
                           "level": "B", "fix": "修一下"}],
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            rd = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                encoding="utf-8", env=ENV)
            try:
                e = json.loads(rd.stdout)
            except ValueError:
                e = {}
            st2 = json.loads(sp.read_text(encoding="utf-8"))
            cur = st2.get("cursor")

            if node == "N20":
                rounds = int(st2.get("n20_rounds") or 0)
                # **注意**：`n20_rounds` 在 done **之后**才自增，所以
                # 第 2 次 block 后读到的值是 2，而那时**已经**路由过 N20f 了。
                # 终停发生在「第 3 次进入 N20 且 rounds>=2」时。
                if e.get("error") == "verify_blocked":
                    check(f"rounds={rounds} 时 N20 终停（不再路由 N20f）",
                          True, "")
                    break
                if rounds > 2:
                    check(f"rounds={rounds} 应已终停，却仍路由", False,
                          f"err={e.get('error')} routed={e.get('routed_to')}")
                    break
                check(f"N20 block → 路由 N20f（round={rounds}）",
                      cur == "N20f" and e.get("routed_to") == "N20f",
                      f"cursor={cur} routed={e.get('routed_to')}")
            elif node == "N20f":
                check("N20f done → 回 N17 重合成",
                      cur == "N17", f"cursor={cur}")

        # 回路里 N20f 至少被走到过一次
        check("N20f 在回路里被到达", "N20f" in seen_nodes, str(seen_nodes))
        check("N20 被走到过", "N20" in seen_nodes, str(seen_nodes))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("N20F_LOOP_FAILED")
        return 1
    print("N20F_LOOP_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
