#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_script_failure_output.py — 脚本失败时必须说得出原因

**为什么要有**（2026-11-29 实测）：

`inline_runner._outline_gate()` 里：

```python
rc, sout, serr = run_script_capture(cmd, book)
output = sout
if rc != 0:
    return rc, output          # ← 只返回 stdout
```

而检查器（node 脚本）的错误原因通常打在 **stderr** 上。
于是 `autopilot.next` 报：

```json
{"error": "script_failed", "node": "C10.N10", "output": ""}
```

**空字符串**。工具失败了，却说不出为什么。

实测《顶职》卡在 C10.N10，拿到的 `output` 长度 = **0**。
修后同一个节点返回 **800 字节**，内容精确指出：

    "字数目标：未识别；字数口径 visible_chars_v1：false"

——这是《顶职》第 10 章细纲**真实存在**的问题，不是工具缺陷。
但在修复前，人（和模型）**看不到它**，只能看到"脚本失败了"。

### 本夹具断言

① 检查器失败时，返回的 output **非空**；
② output 里能看出是 stdout 还是 stderr 来源（分开标注）；
③ 两路都空时，给出**可执行信息**（命令 + rc），而不是空字符串。

跑法：
  python -X utf8 server/tests/test_script_failure_output.py
  → 全过打印 SCRIPT_FAILURE_OK 并 exit 0
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def main() -> int:
    print("== 脚本失败必须带输出 ==")

    # ① 源码层面：_outline_gate 的失败分支必须带上 serr
    src = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")
    idx = src.find("def _outline_gate")
    if idx < 0:
        check("找到 _outline_gate", False, "函数不存在")
        print("SCRIPT_FAILURE_FAILED")
        return 1
    body = src[idx:idx + 4000]
    fail_branch = body[body.find("if rc != 0:"):body.find("if rc != 0:") + 700]
    check("失败分支引用了 stderr", "serr" in fail_branch,
          "失败分支没带 serr —— stderr 里的原因会丢")
    check("失败分支标明输出来源", "stdout]" in fail_branch or "[stdout" in fail_branch,
          "没区分 stdout/stderr，排查时看不出哪路出的错")
    check("两路都空时给出可执行信息",
          "均为空" in fail_branch or "命令：" in fail_branch,
          "两路都空时返回空串，等于什么都没说")

    # ② 真实场景：真书的细纲不合规时，output 必须非空
    book_src = Path(r"F:\小说\works\顶职")
    if not book_src.is_dir():
        print("  SKIP [顶职不在，跳过真实场景]")
    else:
        root = Path(tempfile.mkdtemp(prefix="script_fail_"))
        try:
            book = root / "book"
            shutil.copytree(book_src, book)
            tok = book / "_pipeline" / ".step_token"
            if tok.is_file():
                tok.unlink()
            aut = str(SCRIPTS / "autopilot.py")
            env = {**__import__("os").environ,
                   "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

            def run(*args):
                return subprocess.run([sys.executable, "-X", "utf8", aut, *args],
                                      capture_output=True, text=True,
                                      encoding="utf-8", env=env)

            o1 = json.loads(run("next", "--book", str(book)).stdout)
            for rel in (o1.get("resolved_evidence") or []):
                p = book / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.is_file():
                    p.write_text(f"# {rel}\n\n" + ("占位内容通过尺寸校验。\n" * 80),
                                 encoding="utf-8")
            subprocess.run(o1["done_cmd_for_orchestrator_only"], shell=True,
                           capture_output=True, text=True, env=env)
            r2 = run("next", "--book", str(book))
            o2 = json.loads(r2.stdout)
            out = str(o2.get("output") or "")
            if o2.get("error") == "script_failed":
                check("脚本失败时 output 非空", len(out) > 0,
                      f"output 长度 = {len(out)}（修复前为 0）")
                # **不限定具体内容**：真 config 下是「字数目标：未识别」这类业务原因；
                # 假 config（全量跑时 WORKBENCH_CONFIG 指向 fakebin）下是假检查器
                # 自己崩掉的 traceback。两种都算「说得出原因」——
                # 这条断言要守的是「不返回空串」，不是「原因必须是某句话」。
                check("output 里带出可定位的信息（不是空串或纯空白）",
                      len(out.strip()) > 20, f"仅 {len(out.strip())} 字节：{out[:80]!r}")
            else:
                check("该节点确实失败（用于验证失败输出）", False,
                      f"未失败：error={o2.get('error')} node={o2.get('node')}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("SCRIPT_FAILURE_FAILED")
        return 1
    print("SCRIPT_FAILURE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
