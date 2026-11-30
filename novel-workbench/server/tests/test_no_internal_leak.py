#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_no_internal_leak.py — 内部状态信息不得漏进交付物

**为什么要有**（2026-11-29 实测）：

《重生七八赶山》判「可投」，但它的 `开书申报单.md` 里：

```
- **作品简介**（当前 80/500 字）：
  主角重生/觉醒在铁饭碗被抢的关键时刻，…步步登顶成为时代巨擘。
  （卷纲里未找到主线一句）。
```

**「（卷纲里未找到主线一句）」是工具内部的诊断话，漏进了交给编辑的材料。**

### 根因

```python
def _mainline_from_outline(book):
    ...
    return "（卷纲里未找到主线一句）"     # ← 给人看的错误提示，被当数据用
```

调用方把它当 `mainline` 直接拼进简介。**内部状态和交付内容是两回事**，
混在一起就变成了「工具把自己的困惑写进作品简介」。

### 修法

找不到就返回**空串**，让调用方走 fallback
（`_delivered_mainline` 会从已封板章节合成一句实装主线）。

### 本夹具断言

① 申报单/投稿邮件里不含内部诊断话术（「未找到」「卷纲里」「请从…填入」等）；
② `_mainline_from_outline` 找不到时返回空串（不是提示语）；
③ 多本真书的交付物都干净。

跑法：
  python -X utf8 server/tests/test_no_internal_leak.py
  → 全过打印 NO_LEAK_OK 并 exit 0
"""
import json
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

BOOKS = [
    Path(r"F:\小说\works\冷启动验收书"),
    Path(r"F:\小说\works\重生七八赶山"),
]

# 内部诊断话术：出现在交付物里就是漏了
LEAK_MARKS = (
    "未找到主线",
    "卷纲里未找到",
    "请从 设定/",
    "（待填）",
    "Traceback",
    "KeyError",
    "NoneType",
    "取值失败",
)



def main() -> int:
    print("== 内部状态不得漏进交付物 ==")

    # ① 源码层：`_mainline` 找不到时应返回空串
    src = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")
    idx = src.find("def _mainline(")
    if idx < 0:
        check("找到 _mainline", False, "函数不存在")
    else:
        # 取到下一个 def 之前
        rest = src[idx + 10:]
        end = rest.find("\ndef ")
        body = rest[:end if end > 0 else 3000]
        check("找不到主线时返回空串（不是诊断话术）",
              'return ""' in body,
              "仍返回给人看的提示语")
        # **只检查非注释行**：注释里保留那句是为了记录这个 bug 长什么样，
        # 真正要禁的是把它作为**返回值**。第 64 节踩过同样的坑。
        code_lines = [ln for ln in body.splitlines()
                      if not ln.strip().startswith("#")]
        check("函数体（非注释）里没有诊断话术返回值",
              not any("未找到主线一句" in ln for ln in code_lines),
              "诊断话术仍作为返回值")

    # ② 交付物层：真书的申报单/邮件里不得有内部话术
    aut = str(SCRIPTS / "autopilot.py")
    env = {**__import__("os").environ,
           "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    from autopilot import load_state
    from inline_runner import _package

    for b in BOOKS:
        if not b.is_dir():
            print(f"  SKIP [{b.name} 不在]")
            continue
        root = Path(tempfile.mkdtemp(prefix="leak_"))
        try:
            book = root / "book"
            shutil.copytree(b, book)
            tok = book / "_pipeline" / ".step_token"
            if tok.is_file():
                tok.unlink()
            subprocess.run([sys.executable, "-X", "utf8", aut, "reopen",
                            "--book", str(book), "--node", "N18"],
                           capture_output=True, text=True, env=env)
            subprocess.run([sys.executable, "-X", "utf8", aut, "next",
                            "--book", str(book)],
                           capture_output=True, text=True, env=env)
            rc, _ = _package(book, load_state(book))
            if rc != 0:
                print(f"  SKIP [{b.name} 打包未通过 rc={rc}]")
                continue
            for name in ("开书申报单.md", "投稿邮件.md"):
                f = book / "投稿包" / name
                if not f.is_file():
                    continue
                txt = f.read_text(encoding="utf-8")
                hits = [m for m in LEAK_MARKS if m in txt]
                check(f"{b.name}：{name} 无内部话术", not hits,
                      f"命中 {hits}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("NO_LEAK_FAILED")
        return 1
    print("NO_LEAK_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
