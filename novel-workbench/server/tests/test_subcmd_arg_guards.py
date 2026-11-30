#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_subcmd_arg_guards.py — reopen 卷号与 block 理由必须有校验

**为什么要有**（2026-11-29 实测）：

上一轮修了 `init` 的参数校验。这轮查**其余子命令**，发现两个：

### ① `reopen --node V0.N17` / `V99.N17` 被接受

旧实现只判 `startswith("V") and endswith(".N17")`：

```python
if node not in valid and not (node.startswith("V") and node.endswith(".N17")):
    → 拒绝
```

于是 `V0.N17`（第 0 卷）和 `V99.N17`（第 99 卷）**都 rc=0**——
而 12 章 / 每卷 6 章的书只有 2 卷。游标被拨到不存在的卷级节点，
`next` 之后走进空区间。

### ② `block --reason ""` 被接受

`--reason` 在 argparse 里是 `required=True`，但**空字符串能通过**。
写入 `blocked_reason=""` 后：

```python
if st["blocked_reason"]:      # 空字符串是 falsy
    → 认为「没阻断」
```

**书被"阻断"了，但 resume 认为没阻断。** 状态机与实际不一致。

而阻断理由是人回来看的唯一线索，空着等于没写。

### 一个不是缺陷的观察

`block` 成功时返回 **rc=1** 且输出 `{"ok": true, "blocked": true}`。
看起来矛盾，但 `rc=1` 在这里是**「已阻断」的信号**，不是失败。
保留原样。

### 本夹具断言

① `reopen` 的卷号必须在 `1..实际卷数` 内（12章/6章卷 = 2 卷）；
② `reopen` 的普通节点仍正常（N17/N18）；
③ `block` 空/纯空白理由被拒，且**不写入 blocked_reason**；
④ `block` 正常理由成功（rc=1 + blocked=true + 理由被存下）。

跑法：
  python -X utf8 server/tests/test_subcmd_arg_guards.py
  → 全过打印 SUBCMD_ARG_OK 并 exit 0
"""
import json
import os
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



def make_book(vs=6, mc=12):
    root = Path(tempfile.mkdtemp(prefix="sa_"))
    b = root / "b"
    args = [sys.executable, "-X", "utf8", AUT, "init", "--book", str(b),
            "--title", "测试", "--genre", "niandai",
            "--target-words", "24000", "--max-chapters", str(mc)]
    if vs:
        args += ["--vol-size", str(vs)]
    subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=ENV)
    return root, b


def call(*args):
    r = subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                       capture_output=True, text=True, encoding="utf-8", env=ENV)
    try:
        o = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    except ValueError:
        o = {}
    return r, o


def main() -> int:
    print("== reopen 卷号与 block 理由必须有校验 ==")

    # 12 章 / 每卷 6 章 = 2 卷
    print("  （12 章 / 每卷 6 章 = 2 卷）")
    reopen_cases = [
        ("V1.N17", False), ("V2.N17", False), ("V3.N17", True),
        ("V0.N17", True), ("V-1.N17", True), ("V99.N17", True),
        ("N17", False), ("N18", False), ("XYZ", True),
    ]
    for node, should_fail in reopen_cases:
        root, b = make_book()
        try:
            r, o = call("reopen", "--book", str(b), "--node", node)
            failed = r.returncode != 0
            check(f"reopen {node} → {'拒绝' if should_fail else '放行'}",
                  failed == should_fail, f"rc={r.returncode} err={o.get('error')}")
            if should_fail and failed:
                check(f"reopen {node}：错误码是 invalid_reopen_node",
                      o.get("error") == "invalid_reopen_node", str(o.get("error")))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print()
    block_cases = [("", True), ("   ", True), ("\n\t ", True),
                   ("卡在 N20 需人工裁决", False)]
    for reason, should_fail in block_cases:
        root, b = make_book()
        try:
            r, o = call("block", "--book", str(b), "--reason", reason)
            st = json.loads((b / "_pipeline" / "state.json").read_text(encoding="utf-8"))
            if should_fail:
                check(f"block reason={reason!r} → 拒绝",
                      o.get("error") == "empty_reason",
                      f"rc={r.returncode} err={o.get('error')}")
                check(f"block reason={reason!r}：不写入 blocked_reason",
                      not st.get("blocked_reason"),
                      f"blocked_reason={st.get('blocked_reason')!r}")
            else:
                # block 成功时 rc=1 是「已阻断」信号，不是失败
                check(f"block reason={reason!r} → 成功",
                      o.get("blocked") is True,
                      f"rc={r.returncode} out={o}")
                check(f"block reason={reason!r}：理由被存下",
                      st.get("blocked_reason") == reason,
                      f"blocked_reason={st.get('blocked_reason')!r}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("SUBCMD_ARG_FAILED")
        return 1
    print("SUBCMD_ARG_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
