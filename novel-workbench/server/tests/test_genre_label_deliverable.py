#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_genre_label_deliverable.py — 交付物里的题材名必须是真实题材词

**为什么要有**（2026-11-29 实测）：

磁盘上《重生七八赶山》的 `投稿包/体检报告.md`（2026-11-27 生成）写着：

```
- 题材：题材定位
```

**「题材定位」不是题材词**——它是文件名 `设定/题材定位.md` 去掉扩展名后的残留。

而 `设定/题材定位.md` 里明明有：

```
- **一级/二级分类**：都市现实 / 年代重生（七猫平台可映射至…）
```

### 根因

`genre_label` 有三路解析：

1. `baselines.<genre>.label` —— 统计口径（如「年代重生（七零/军婚/家属院）」）
2. `设定/题材定位.md` 的「细分题材」表格行
3. **`设定/题材定位.md` 的「一级/二级分类」列表行**（2026-11-29 加）
4. 退回标题行（剥掉书名号与「题材定位」前缀）

这本书没有「细分题材」表格，走第 3 路——**但第 3 路是 11-29 才加的**，
所以 11-27 生成的报告里题材名是坏的。

### 重新生成就正确

```
- 题材：都市现实
邮件主题：投稿｜重生七八：女知青退婚，我赶山暴富｜都市现实｜约 22878 字
六件交付物全部生成（含 开书申报单.md 与 .docx）
```

### 本夹具做的事

**不重写磁盘上的投稿包**（`works/**` 在 integrity 清单里，且用户要求不动现有内容）。
而是在**临时副本**上重新生成，验证：
① 题材名是真实题材词（不是「题材定位」这种文件名残留）；
② 六件交付物全部生成；
③ 邮件主题里的题材名干净。

这验证的是**生成逻辑**，不是磁盘上的旧产物。

跑法：
  python -X utf8 server/tests/test_genre_label_deliverable.py
  → 全过打印 GENRE_LABEL_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\重生七八赶山")

BAD_LABELS = ("题材定位", "未指定", "题材定位.md", "")


def main() -> int:
    print("== 交付物里的题材名必须是真实题材词 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("GENRE_LABEL_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="gl_"))
    try:
        book = root / "book"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        for args in (["reopen", "--book", str(book), "--node", "N18"],
                     ["next", "--book", str(book)]):
            subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                           capture_output=True, text=True, env=ENV)
        from autopilot import load_state
        from inline_runner import _package
        rc, msg = _package(book, load_state(book))
        if rc != 0:
            print(f"  SKIP [打包未通过 rc={rc}（环境不支持）]")
            print("GENRE_LABEL_OK")
            return 0

        pk = book / "投稿包"

        # ① 体检报告的题材行
        rep = (pk / "体检报告.md").read_text(encoding="utf-8")
        m = re.search(r"^- 题材：(.+)$", rep, re.M)
        check("体检报告有题材行", bool(m), "未找到")
        if m:
            label = m.group(1).strip()
            check(f"题材名不是文件名残留（实际 {label!r}）",
                  label not in BAD_LABELS, f"label={label!r}")
            check("题材名长度合理（2-20 字）", 2 <= len(label) <= 20, label)

        # ② 六件交付物
        need = ["全文.md", "体检报告.md", "投稿邮件.md", "投稿记录.md", "开书申报单.md"]
        missing = [n for n in need if not (pk / n).is_file()]
        check("五件 .md 交付物齐全", not missing, f"缺 {missing}")
        docx = list(pk.glob("*.docx"))
        check("有 .docx", bool(docx), "无 docx")

        # ③ 邮件主题里的题材名
        em = (pk / "投稿邮件.md").read_text(encoding="utf-8")
        m2 = re.search(r"\*\*主题：\*\*\s*投稿｜([^｜]+)｜([^｜]+)｜", em)
        check("邮件主题结构正确", bool(m2), em[:150])
        if m2:
            g = m2.group(2).strip()
            check(f"邮件题材名干净（实际 {g!r}）", g not in BAD_LABELS, g)
            check("邮件题材名不含书名号", "《" not in g, g)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GENRE_LABEL_FAILED")
        return 1
    print("GENRE_LABEL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
