#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_relay_takeover.py — 接力口令必须真的能接管

**为什么要有**（2026-11-29）：

`SKILL.md` 承诺：「每封板 3 章，`_pipeline/relay.md` 会写一份接力口令；
新会话粘贴即可接管。」

这是**无人值守的核心承诺**——如果接力口令给错了，新会话就会从错误的
位置开始，或者直接跑不动。但这条承诺从来没被机械验证过。

实测（《顶职》临时副本）：

    从 relay.md 抽出的命令：
      "C:\\...\\python.exe" "...\\autopilot.py" next --book "...\\顶职"
    执行 rc=0
      node=C10.N09 kind=llm role=writer
      与 relay.md 说的 C10.N09 一致 = True

**能接管。**

### 顺带发现一个死字段

`state.json` 里有个 `relay_count`，只在 `init` 时写成 0，**从未被读**。
接力机制实际用的是 `relay.json`（机读）+ `relay.md`（渲染），
这个计数是遗留物，没跟上机制变更。

同类死字段还有 `uncontrollable`（只初始化）与 `created_at`（只写）。
本轮只记录，不擅自删——可能有外部脚本在用。

### 本夹具断言

① `relay.json` 存在且含关键字段（cursor / next_node / chapters_committed）；
② `relay.md` 存在且含**可执行的续跑命令**（不是占位符）；
③ 照抄该命令执行 → rc=0；
④ 执行得到的 node 与 relay.md 声明的 `cursor` **一致**（这是核心：
   口令说从哪开始，就真的从哪开始）；
⑤ `relay.json` 与 `state.json` 的 cursor 一致（两份状态不得分叉）。

跑法：
  python -X utf8 server/tests/test_relay_takeover.py
  → 全过打印 RELAY_OK 并 exit 0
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

BOOK_SRC = Path(r"F:\小说\works\顶职")



def main() -> int:
    print("== 接力口令必须真的能接管 ==")
    if not BOOK_SRC.is_dir():
        print(f"  FAIL [真书不在：{BOOK_SRC}]")
        print("RELAY_FAILED")
        return 1

    root = Path(tempfile.mkdtemp(prefix="relay_"))
    try:
        book = root / "book"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()

        rj_path = book / "_pipeline" / "relay.json"
        rm_path = book / "_pipeline" / "relay.md"

        # ① relay.json 存在且含关键字段
        check("relay.json 存在", rj_path.is_file(), str(rj_path))
        if not rj_path.is_file():
            print("RELAY_FAILED")
            return 1
        rj = json.loads(rj_path.read_text(encoding="utf-8"))
        need = {"cursor", "next_node", "chapters_committed", "words_total"}
        check("relay.json 含关键字段",
              need <= set(rj.keys()),
              f"缺 {need - set(rj.keys())}")

        # ② relay.md 存在且含可执行命令
        check("relay.md 存在", rm_path.is_file(), str(rm_path))
        md = rm_path.read_text(encoding="utf-8")
        m = re.search(r"续跑命令：[`]([^`]+)[`]", md)
        check("relay.md 含续跑命令", bool(m), md[:160])
        if not m:
            print("RELAY_FAILED")
            return 1
        cmd_txt = m.group(1)
        check("续跑命令不是占位符",
              "autopilot.py" in cmd_txt and "<" not in cmd_txt,
              cmd_txt[:140])

        # ③ 照抄执行（路径换成副本）
        cmd = cmd_txt.replace(str(BOOK_SRC), str(book))
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           encoding="utf-8", env={**os.environ})
        check("照抄命令能执行（rc=0）", r.returncode == 0,
              (r.stdout or r.stderr)[:200])
        try:
            o = json.loads(r.stdout)
        except ValueError:
            o = {}
        node = o.get("node")
        check("执行返回了节点", bool(node), str(o)[:160])

        # ④ **核心**：口令说从哪开始，就真的从哪开始
        check("实际节点 = relay.md 声明的 cursor",
              node == rj.get("cursor"),
              f"声明={rj.get('cursor')} 实际={node}")

        # ⑤ relay.json 与 state.json 的 cursor 不得分叉
        st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
        check("relay.json 与 state.json 的 cursor 一致",
              rj.get("cursor") == st.get("cursor"),
              f"relay={rj.get('cursor')} state={st.get('cursor')}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("RELAY_FAILED")
        return 1
    print("RELAY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
