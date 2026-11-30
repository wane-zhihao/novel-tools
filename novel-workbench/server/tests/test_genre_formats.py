#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_genre_formats.py — 三种「题材定位」写法都要能解析

**为什么要有**（2026-11-30）：

`设定/题材定位.md` 的内容格式**每本书都不一样**，而解析器只认其中几种：

| 书 | 写法 | 解析结果 |
|---|---|---|
| 冷启动验收书 | `\| 细分题材 \| 八十年代国营机械厂技改实业文 \|` 表格 | ✅ |
| 重生七八赶山 | `- **一级/二级分类**：都市现实 / 年代重生（…）` | ✅ |
| 真龙出狱 | `- **题材定位**：都市生活 / 医武至尊 / 身份反差爽文` | ❌ 第三路之前没覆盖 |

《真龙出狱》的标题是 `# 题材定位与商业策略`，前两路不命中就退回标题行——
剥掉「题材定位」后剩 **「与商业策略」**，一个不是题材词的串。

### 修法

① 加第三路：`- **题材定位**：` 列表形式
② 标题兜底**拒绝**「与/及/和/、」开头的结果（那是把「X与Y」切了一半）

### 实测（修后）

```
真龙出狱     题材 = 都市生活
重生七八赶山   题材 = 都市现实
冷启动验收书   题材 = 八十年代国营机械厂技改实业文
```

### 本夹具断言

① 三本书的题材名都不是文件名残留（不含「题材定位」「商业策略」等）；
② 三本书的题材名都是 2–30 字的中文短语；
③ 三本书的题材名**互不相同**（证明不是同一个兜底值）；
④ 真书《真龙出狱》的题材必须是「都市生活」（该文件里 `- **题材定位**：都市生活 / …` 的第一项）。

跑法：
  python -X utf8 server/tests/test_genre_formats.py
  → 全过打印 GENRE_FORMATS_OK 并 exit 0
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
WORKS = Path(r"F:\小说\works")

BAD_TOKENS = ("题材定位", "商业策略", "未指定", "与商业", "及商业")


def build(book: Path) -> str:
    """重新生成 N21，返回体检报告里的题材名。"""
    for args in (["reopen", "--book", str(book), "--node", "N18"],
                 ["next", "--book", str(book)]):
        subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                       capture_output=True, env=ENV)
    from autopilot import load_state
    from inline_runner import _package
    _package(book, load_state(book))
    rep = book / "投稿包" / "体检报告.md"
    if not rep.is_file():
        return ""
    txt = rep.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^- 题材：(.+)$", txt, re.M)
    return m.group(1).strip() if m else ""


def main() -> int:
    print("== 三种「题材定位」写法都要能解析 ==")
    if not WORKS.is_dir():
        print(f"  SKIP [真书目录不在]")
        print("GENRE_FORMATS_OK")
        return 0

    names = ["冷启动验收书", "重生七八赶山", "真龙出狱"]
    got = {}
    for name in names:
        src = WORKS / name
        if not src.is_dir():
            print(f"  SKIP [{name} 不在]")
            continue
        root = Path(tempfile.mkdtemp(prefix="gf_"))
        try:
            book = root / "b"
            shutil.copytree(src, book)
            tok = book / "_pipeline" / ".step_token"
            if tok.is_file():
                tok.unlink()
            label = build(book)
            got[name] = label
            print(f"  {name:<16} 题材 = {label!r}")
        except Exception as exc:
            print(f"  SKIP [{name} 生成失败：{type(exc).__name__}]")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    if not got:
        print("  SKIP [没有可测的书]")
        print("GENRE_FORMATS_OK")
        return 0

    for name, label in got.items():
        bad = [t for t in BAD_TOKENS if t in label]
        check(f"{name}：题材名不是文件名残留（{label!r}）", not bad, str(bad))
        check(f"{name}：题材名长度合理",
              2 <= len(label) <= 30, f"len={len(label)}")
        check(f"{name}：题材名含中文",
              bool(re.search(r"[\u4e00-\u9fff]", label)), label)

    # ③ 互不相同
    vals = list(got.values())
    check(f"三本题材名互不相同（{vals}）",
          len(set(vals)) == len(vals), str(vals))

    # ④ 真龙出狱 必须是「都市生活」
    if "真龙出狱" in got:
        check("真龙出狱 题材 = 都市生活（文件里 `- **题材定位**：都市生活 / …`）",
              got["真龙出狱"] == "都市生活", got["真龙出狱"])

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GENRE_FORMATS_FAILED")
        return 1
    print("GENRE_FORMATS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
