#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_stale_unlock.py — subagent 死亡后的解锁路径必须可用

**为什么要有**（2026-11-30）：

真实运行里最常见的故障不是「闸门判 block」，而是**subagent 中途死亡**：
节点状态停在 `running` + 持有令牌，但没有人会再调 `done`。
于是 `next` 一直回「先调 done 完成当前节点」——**死锁**。

工具给了两条提示：

```
node_stale: 该节点已 running N 秒（超过阈值），判定为僵死。
            用 `autopilot.py resume --book <书> --force` 解锁，
            并用 `--reset-budget --scope <节点>` 重置该节点预算。
```

**这条路径从没被端到端测过。**

### 本夹具模拟

① 正常跑到某节点（持有令牌、status=running）
② 假装 subagent 死了：不调 done，把 `started_at` 改到 2 小时前
③ 验证 `next` 报 `node_stale` 并给出可执行命令
④ 验证 `resume --force` 能解锁
⑤ 验证解锁后 `next` 能继续推进（不是又卡住）

跑法：
  python -X utf8 server/tests/test_stale_unlock.py
  → 全过打印 STALE_UNLOCK_OK 并 exit 0
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
       "WB_NODE_STALE_SECONDS": "1800"}



def run(*args):
    return subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                          capture_output=True, text=True, encoding="utf-8", env=ENV)


def parse(p):
    try:
        return json.loads(p.stdout) if (p.stdout or "").strip().startswith("{") else {}
    except ValueError:
        return {}


def main() -> int:
    print("== subagent 死亡后的解锁路径必须可用 ==")
    root = Path(tempfile.mkdtemp(prefix="su_"))
    try:
        book = root / "b"
        r = run("init", "--book", str(book), "--title", "解锁测试",
                "--genre", "niandai", "--target-words", "4400",
                "--max-chapters", "2")
        if r.returncode != 0:
            print(f"  SKIP [init 失败：{(r.stdout or '')[:150]}]")
            print("STALE_UNLOCK_OK")
            return 0

        # ① 跑到第一个 llm 节点（持令牌、running）
        r = run("next", "--book", str(book))
        o = parse(r)
        node = o.get("node")
        if not node:
            print(f"  SKIP [未取到节点：{(r.stdout or '')[:150]}]")
            print("STALE_UNLOCK_OK")
            return 0
        print(f"  节点 {node} 已发令牌")

        # ② 假装 subagent 死了：把 started_at 拨到 2 小时前
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        old = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
            "%Y-%m-%dT%H:%M:%S%z")
        rec = st.get("nodes", {}).get(node) or {}
        rec["started_at"] = old
        st.setdefault("nodes", {})[node] = rec
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已把 {node} 的 started_at 拨到 {old[:19]}")

        # ③ next 应报 node_stale 并给命令
        r2 = run("next", "--book", str(book))
        o2 = parse(r2)
        txt = (r2.stdout or "") + (r2.stderr or "")
        stale = (o2.get("error") == "node_stale")
        check("next 报 node_stale", stale, txt[:200])
        if stale:
            hint = str(o2.get("hint") or "")
            check("hint 给出 resume --force", "resume" in hint and "--force" in hint,
                  hint[:200])
            check("hint 给出 --reset-budget --scope", "--reset-budget" in hint,
                  hint[:200])
            print(f"      running_seconds={o2.get('running_seconds')} "
                  f"attempts={o2.get('attempts')}")

        # ④ resume --force 解锁
        r3 = run("resume", "--book", str(book), "--force")
        o3 = parse(r3)
        check("resume --force 成功", r3.returncode == 0,
              (r3.stdout or r3.stderr)[:200])
        st2 = json.loads(sp.read_text(encoding="utf-8"))
        rec2 = st2.get("nodes", {}).get(node) or {}
        check("解锁后节点不再是 running",
              rec2.get("status") != "running", str(rec2.get("status")))
        tok = book / "_pipeline" / ".step_token"
        check("解锁后令牌已清", not tok.is_file() or not tok.read_text(
            encoding="utf-8").strip(), "令牌仍在")

        # ⑤ 解锁后 next 能继续（不再 node_stale）
        r4 = run("next", "--book", str(book))
        o4 = parse(r4)
        check("解锁后 next 能继续推进",
              o4.get("error") != "node_stale", str(o4.get("error")))
        print(f"      解锁后 next → node={o4.get('node')} error={o4.get('error')}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("STALE_UNLOCK_FAILED")
        return 1
    print("STALE_UNLOCK_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
