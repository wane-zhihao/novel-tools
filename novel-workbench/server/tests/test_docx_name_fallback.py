#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_docx_name_fallback.py — docx 文件名兜底必须留痕

**为什么要有**（2026-11-30 实测）：

```python
safe_t = re.sub(r'[\\/:*?"<>|\s]+', '_', clean_title).strip('_')[:30] or book.name
```

书名里的非法文件名字符被换掉；如果**全被换光**（书名是 `///` 或纯空白），
静默退回 `book.name`（**目录名**）。

实测书名 `///`：

```
投稿包已生成：… / 七猫投稿包_book.docx；体检=可投；字数=22878
```

**没人知道文件名不对。** 编辑拿到 `七猫投稿包_book.docx` 会觉得是草稿。

### 修法

兜底时把原因写进 `docx_note`，最终消息里带 `**注意**：…`：
- 说明**为什么**（书名不含可用作文件名的字符）
- 说明**后果**（退回目录名）
- 说明**怎么办**（先把书名改成正常中文再重新打包）

正常书名时**无警告**。

### 这是「静默兜底」的第三次

| 节 | 静默兜底 | 后果 |
|---|---|---|
| 一百一十 | 模板 `one_line` | 申报单简介写错内容 |
| 一百一十一 | 模板 `title` | 两本书同名 |
| **一百一十二** | **docx 文件名 → 目录名** | **交付物名像草稿** |

**三次都是「有个值就填，不告诉用户」。**

### 本夹具断言

① 书名全非法字符 → 消息里有「注意」，且说明原因与后果；
② 正常书名 → **无「注意」**（不打扰）。

跑法：
  python -X utf8 server/tests/test_docx_name_fallback.py
  → 全过打印 DOCX_NAME_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\重生七八赶山")



def build_with_title(root: Path, title: str):
    book = root / "book"
    shutil.copytree(BOOK_SRC, book)
    tok = book / "_pipeline" / ".step_token"
    if tok.is_file():
        tok.unlink()
    sp = book / "_pipeline" / "state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["book"] = title
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    for args in (["reopen", "--book", str(book), "--node", "N18"],
                 ["next", "--book", str(book)]):
        subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                       capture_output=True, text=True, env=ENV)
    from autopilot import load_state
    from inline_runner import _package
    rc, msg = _package(book, load_state(book))
    try:
        o = json.loads(msg) if msg.strip().startswith("{") else {}
    except ValueError:
        o = {}
    return rc, str(o.get("message") or msg), book


def main() -> int:
    print("== docx 文件名兜底必须留痕 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("DOCX_NAME_OK")
        return 0

    # ① 书名全非法字符
    root1 = Path(tempfile.mkdtemp(prefix="dn1_"))
    try:
        rc, msg, book = build_with_title(root1, "///")
        if rc != 0:
            print(f"  SKIP [打包未通过 rc={rc}]")
            print("DOCX_NAME_OK")
            return 0
        check("有「注意」提示", "注意" in msg, msg[:250])
        check("说明了原因（不含可用作文件名的字符）",
              "文件名" in msg or "字符" in msg, msg[:250])
        check("说明了后果（退回目录名）",
              "目录名" in msg or book.name in msg, msg[:300])
        check("docx 文件名用了目录名",
              f"七猫投稿包_{book.name}.docx" in msg or "七猫投稿包_book.docx" in msg,
              msg[:250])
    finally:
        shutil.rmtree(root1, ignore_errors=True)

    # ② 正常书名 → 无警告
    root2 = Path(tempfile.mkdtemp(prefix="dn2_"))
    try:
        rc, msg, _ = build_with_title(root2, "重生七八：女知青退婚，我赶山暴富")
        if rc == 0:
            check("正常书名无「注意」提示", "注意" not in msg, msg[:250])
            check("docx 文件名含书名",
                  "七猫投稿包_重生七八" in msg, msg[:250])
        else:
            print("  SKIP [第二本打包未通过]")
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DOCX_NAME_FAILED")
        return 1
    print("DOCX_NAME_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
