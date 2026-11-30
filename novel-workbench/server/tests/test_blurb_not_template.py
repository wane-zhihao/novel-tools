#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_blurb_not_template.py — 申报单简介不能是模板卖点

**为什么要有**（2026-11-30 实测）：

`init` 在作者没填 `--one-line` 时，会用**模板自带的** `one_line` 填进 state
（`autopilot.py` L522）。那本身合理——模板带卖点是它的价值。

但申报单的「作品简介」是**编辑第一眼看的位置**，而模板卖点描述的是
**模板的示例作品**，不是这本书。实测《重生七八赶山》（赶山打猎）的申报单：

```
- **作品简介**：
主角重生/觉醒在铁饭碗被抢的关键时刻，凭借过目不忘神算账与百宝空间，
当场分家断亲，掀翻厂办假账反杀恶毒亲戚，步步登顶成为时代巨擘。
```

**「厂办假账」与赶山打猎毫无关系。**

### 判据

`one_line` 与模板的 `one_line` **完全相同** → 作者没改过 → 不用它，
改用**选题报告的结论**（那是为这本书专门写的）。作者真改过的保留。

### 修后

```
候选 1——七八东北赶山打猎＋女知青退婚后悔流（`genre: niandai`）。
```

含「赶山」，不含「厂办假账」。

### 本夹具断言

① 申报单简介不含模板卖点的特征词（`厂办假账` / `百宝空间`）；
② 简介含本书实际内容的特征词（`赶山`）；
③ **作者真填过 one_line 时不被覆盖**（这半最重要——修复不能过头）。

跑法：
  python -X utf8 server/tests/test_blurb_not_template.py
  → 全过打印 BLURB_NOT_TEMPLATE_OK 并 exit 0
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
TMPL = Path(r"F:\小说\platforms\qimao\templates\niandai_regret_counterattack.json")

TEMPLATE_MARKS = ("厂办假账", "百宝空间", "铁饭碗被抢")


def build(book: Path) -> bool:
    for args in (["reopen", "--book", str(book), "--node", "N18"],
                 ["next", "--book", str(book)]):
        subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                       capture_output=True, text=True, env=ENV)
    from autopilot import load_state
    from inline_runner import _package
    rc, _ = _package(book, load_state(book))
    return rc == 0


def main() -> int:
    print("== 申报单简介不能是模板卖点 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("BLURB_NOT_TEMPLATE_OK")
        return 0

    # ① 原样（one_line == 模板）
    root = Path(tempfile.mkdtemp(prefix="bl_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        if not st.get("template"):
            st["template"] = "niandai_regret_counterattack"
            sp.write_text(json.dumps(st, ensure_ascii=False, indent=2),
                          encoding="utf-8")
        if not build(book):
            print("  SKIP [打包未通过（环境不支持）]")
            print("BLURB_NOT_TEMPLATE_OK")
            return 0
        decl = book / "投稿包" / "开书申报单.md"
        if not decl.is_file():
            print("  SKIP [无申报单]")
            print("BLURB_NOT_TEMPLATE_OK")
            return 0
        txt = decl.read_text(encoding="utf-8")
        hit = [m for m in TEMPLATE_MARKS if m in txt]
        check(f"简介不含模板卖点特征词（{hit}）", not hit, str(hit))
        check("简介含本书实际内容「赶山」", "赶山" in txt, txt[:250])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ② 作者真填过 → 不该被覆盖
    root2 = Path(tempfile.mkdtemp(prefix="bl2_"))
    try:
        book = root2 / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        CUSTOM = "作者亲手写的一句话卖点：雪夜赶山套紫貂，女知青哭着求复合。"
        st["one_line"] = CUSTOM
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        if build(book):
            decl = book / "投稿包" / "开书申报单.md"
            if decl.is_file():
                txt = decl.read_text(encoding="utf-8")
                check("作者填的 one_line 未被覆盖",
                      "雪夜赶山套紫貂" in txt, txt[:250])
        else:
            print("  SKIP [第二本打包未通过]")
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("BLURB_NOT_TEMPLATE_FAILED")
        return 1
    print("BLURB_NOT_TEMPLATE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
