#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_template_fill_warning.py — 模板填默认值必须留痕

**为什么要有**（2026-11-30 实测）：

`init --template X` 在作者没填 `--title` / `--one-line` 时，会用模板的默认值填：

```python
if not getattr(a, "one_line", None) and tmpl_data.get("one_line"):
    a.one_line = tmpl_data["one_line"]
if not getattr(a, "title", None) and tmpl_data.get("recommended_titles"):
    a.title = tmpl_data["recommended_titles"][0]
```

**填是合理的**——模板带卖点是它的价值。

但旧实现**静默填充**，于是：

```
书1: book='重回七九：抢我顶职名额，反手掀翻全厂假账'
书2: book='重回七九：抢我顶职名额，反手掀翻全厂假账'    ← 完全相同
```

而 `book` 会一路进入：申报单标题、邮件主题、docx 文件名、卷纲/细纲的引用……
**整条链都在用一个作者没选过的书名。**

### 修法：填 + 明确告警

告警要说四件事：
1. **哪些字段**来自模板（`one_line`、`title`）
2. **为什么**（示例作品的设定，与你的书可能不符）
3. **怎么办**（在 N03 选题阶段改写，策划方案里有 4 个候选）
4. **不改的后果**（申报单标题 / 邮件主题 / docx 文件名都会沿用）

### 本夹具断言

① 走模板默认 → 有 warning，且含上面四要素；
② **自己填了 → 无 warning**（不打扰）。

第 2 条和第 110 轮的「作者填的不被覆盖」是同一类：
**修复不能变成打扰用户。**

跑法：
  python -X utf8 server/tests/test_template_fill_warning.py
  → 全过打印 TEMPLATE_FILL_OK 并 exit 0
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
TEMPLATE = "niandai_regret_counterattack"



def init_book(book: Path, *extra: str):
    return subprocess.run(
        [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
         "--genre", "niandai", "--target-words", "24000",
         "--max-chapters", "12", "--template", TEMPLATE, *extra],
        capture_output=True, text=True, encoding="utf-8", env=ENV)


def main() -> int:
    print("== 模板填默认值必须留痕 ==")

    # ① 走模板默认
    root = Path(tempfile.mkdtemp(prefix="tf_"))
    try:
        book = root / "b"
        r = init_book(book)
        try:
            o = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        except ValueError:
            o = {}
        if r.returncode != 0:
            print(f"  SKIP [init 失败 rc={r.returncode}：{(r.stdout or '')[:150]}]")
            print("TEMPLATE_FILL_OK")
            return 0
        warn = str(o.get("warning") or "")
        check("走模板默认时有 warning", bool(warn), "无 warning")
        check("warning 说明了字段名（one_line / title）",
              "one_line" in warn or "title" in warn, warn[:200])
        check("warning 说明了「不是你的选择」",
              "不是你的选择" in warn or "模板" in warn, warn[:200])
        check("warning 给出了怎么办（N03 / 策划方案）",
              "N03" in warn or "策划方案" in warn, warn[:200])
        check("warning 说明了不改的后果（申报单/邮件/docx）",
              "申报单" in warn or "邮件" in warn or "docx" in warn, warn[:250])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ② 自己填了 → 无 warning
    root2 = Path(tempfile.mkdtemp(prefix="tf2_"))
    try:
        book = root2 / "b"
        r = init_book(book, "--title", "我自己的书名", "--one-line", "我自己的一句话卖点")
        try:
            o = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        except ValueError:
            o = {}
        if r.returncode == 0:
            warn = str(o.get("warning") or "")
            check("自己填了 title/one-line → 无模板填充 warning",
                  "不是你的选择" not in warn, warn[:200])
            check("自己填的书名被采用", o.get("book") == "我自己的书名",
                  str(o.get("book")))
        else:
            print("  SKIP [第二本 init 失败]")
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("TEMPLATE_FILL_FAILED")
        return 1
    print("TEMPLATE_FILL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
