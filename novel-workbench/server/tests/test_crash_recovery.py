#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_crash_recovery.py — 崩溃窗口必须按账本自愈，且章号正确

**为什么要有**（2026-11-29 实测）：

模拟崩溃：账本说已封 9 章，但 `state.json` 落后（`chapters_committed=7`、
`current_chapter=7`、`words_total=0`），cursor 停在 `C9.N16`。

### 修复前的两个问题

**① 章号算错**

`run_node_script` 里 `ch = st["current_chapter"] + 1`——**只信 state**。
state 说 7，于是对 `C9.N16` 算出 `ch=8`，报「第8章已封板（last_committed=9）」。
**说 8，实际操作 9。**

节点 id 本身就是 `C9.N16`，**它带章号**。从 id 取是更可靠的事实源。

**② 幂等分支没修派生状态**

```python
if last_committed >= chapter:
    st["words_total"] = ...      # 修了
    st["cjk_total"] = ...        # 修了
    # ← chapters_committed / current_chapter 没修
    return 0, "已封板，跳过重复提交"
```

返回成功，但 `state.chapters_committed` 仍是 7——
后续所有依赖它的判断（下一章是第几章、要不要进 N17）全错。

**账本是唯一事实源**（第 41 节的结论）：账本说 9 章就是 9 章，
state 落后了就按账本往前推。

### 修复后

```
next rc=0  node=C10.N09
chapters_committed: 7 → 9
current_chapter:    7 → 9
words_total:        0 → 22366
cursor:             C9.N16 → C10.N09
```

### 一个测试方法的坑

第一版探针**直接调 `run_node_script`**，看到 state 没更新，误判成缺陷。
实际上 `save_state` 在 `cmd_next` 里（L1618），**不在 `run_node_script` 里**。

**测状态机要测入口，不要测内部函数。**

### 本夹具断言

① 崩溃窗口下 `next` 能自愈，`chapters_committed` 对齐账本；
② `words_total` 被重算；
③ cursor 正确前进（不是停在原地）；
④ 报错/回执里的章号与节点 id 一致（不出现「对 9 说 8」）。

跑法：
  python -X utf8 server/tests/test_crash_recovery.py
  → 全过打印 CRASH_RECOVERY_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")



def main() -> int:
    print("== 崩溃窗口必须按账本自愈，且章号正确 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("CRASH_RECOVERY_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="cr_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        tracking = json.loads(
            (book / "追踪" / "_tracking-state.json").read_text(encoding="utf-8"))
        last = int(tracking.get("last_committed_chapter") or 0)
        if last < 3:
            print(f"  SKIP [账本只有 {last} 章，不足以模拟崩溃]")
            print("CRASH_RECOVERY_OK")
            return 0

        # 模拟崩溃：state 落后 2 章
        st["chapters_committed"] = max(0, last - 2)
        st["current_chapter"] = max(0, last - 2)
        st["words_total"] = 0
        st["cursor"] = f"C{last}.N16"
        st["nodes"] = {k: v for k, v in (st.get("nodes") or {}).items()
                       if not k.startswith(f"C{last}.")}
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

        r = subprocess.run([sys.executable, "-X", "utf8", AUT, "next",
                            "--book", str(book)],
                           capture_output=True, text=True, encoding="utf-8", env=ENV)
        try:
            o = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        except ValueError:
            o = {}
        out_txt = str(o.get("output") or "") + str(r.stdout or "")

        st2 = json.loads(sp.read_text(encoding="utf-8"))
        check(f"next 成功（rc={r.returncode}）", r.returncode == 0,
              (r.stdout or r.stderr)[:200])

        # ① chapters_committed 对齐账本
        check(f"chapters_committed 对齐账本（{st2.get('chapters_committed')} == {last}）",
              int(st2.get("chapters_committed") or 0) == last,
              f"got={st2.get('chapters_committed')}")

        # ② words_total 被重算
        check(f"words_total 被重算（{st2.get('words_total')} > 0）",
              int(st2.get("words_total") or 0) > 0,
              f"got={st2.get('words_total')}")

        # ③ cursor 前进（不是停在 C{last}.N16）
        check(f"cursor 已前进（{st2.get('cursor')}）",
              st2.get("cursor") != f"C{last}.N16",
              f"got={st2.get('cursor')}")

        # ④ 章号一致性：如果回执提到「第N章已封板」，N 必须是 last
        import re
        m = re.search(r"第(\d+)章已封板", out_txt)
        if m:
            check(f"回执章号正确（说第{m.group(1)}章，实际第{last}章）",
                  int(m.group(1)) == last, m.group(0))
        else:
            print("  SKIP [本次未走幂等分支，回执里没有「已封板」]")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("CRASH_RECOVERY_FAILED")
        return 1
    print("CRASH_RECOVERY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
