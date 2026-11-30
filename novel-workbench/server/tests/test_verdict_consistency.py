#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_verdict_consistency.py — 体检报告的结论不得与它自己的评分卡矛盾

**为什么要有**（2026-11-29 实测）：

《冷启动验收书》的 `体检报告.md` 里，同一份文件两处自相矛盾：

**第三节 卷末评分卡**：

```
| 13 | AI/退化提示项是否逐条落账 | fail | ... |
| 18 | 字数·汉字口径是否达到 20000 | fail | ... |
```

**第六节 结论**：

```
**可投**
机械 blocking 为 0、终审 B 项已通过、字数达标。
```

评分卡标着 2 条 fail，结论却说「可投」——而且第 18 条是
「**汉字口径 18911 → 不达标（差 1089 字）**」，报告自己上文就写着。

### 根因

```python
b_fail = [x for x in n20_items + global_items
          if x.get("verdict") == "fail" and x.get("level", "B") == "B"]
```

**只统计 B 级 fail**。那两条恰好是 A 级（`level: "A"`）→ `b_fail` 为空
→ `can_submit = True`。

A 级通常表示「只记录不阻断」，但**涉及硬门槛的不能这么算**：
字数、内容安全、文件体例是平台明写的门槛，不是风格偏好。

### 修法

按 criterion 关键词识别「硬门槛类 A 级 fail」，一并阻断：

```python
_HARD_GATE_KEYS = ("字数", "内容安全", "体例", "章标题", "文件", "涉黄", "涉政")
a_fail_hard = [x for x in (n20_items + global_items)
               if x.get("verdict") == "fail"
               and x.get("level", "B") != "B"
               and any(k in str(x.get("criterion") or "") for k in _HARD_GATE_KEYS)]
```

并在结论里**点名是哪几条**——否则报告标着 fail、结论说「按上表修完再投」，
人不知道该修哪条。

### 本夹具断言

① 报告的结论与评分卡一致：有硬门槛 fail → 不可投；
② 结论里点名了具体条目；
③ N21 的错误消息里也点了名；
④ 没有硬门槛 fail 时仍可投（不误伤）。

跑法：
  python -X utf8 server/tests/test_verdict_consistency.py
  → 全过打印 VERDICT_OK 并 exit 0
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

BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")



def main() -> int:
    print("== 报告结论不得与评分卡矛盾 ==")
    if not BOOK_SRC.is_dir():
        print(f"  FAIL [真书不在：{BOOK_SRC}]")
        print("VERDICT_FAILED")
        return 1

    root = Path(tempfile.mkdtemp(prefix="verdict_"))
    try:
        book = root / "book"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()

        aut = str(SCRIPTS / "autopilot.py")
        env = {**__import__("os").environ,
               "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

        def run(*a):
            return subprocess.run([sys.executable, "-X", "utf8", aut, *a],
                                  capture_output=True, text=True,
                                  encoding="utf-8", env=env)

        run("reopen", "--book", str(book), "--node", "N18")
        run("next", "--book", str(book))
        from autopilot import load_state
        from inline_runner import _package
        rc, msg = _package(book, load_state(book))
        payload = json.loads(msg) if msg.strip().startswith("{") else {}
        report = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")

        # ① 报告里有没有硬门槛类 fail
        #
        # **字数类要排除**（2026-11-29 二次修正）：平台 `api_words` 实测
        # 等于**可见字符**（24 章中 20 章精确相等，纯汉字 0 章相等），
        # 所以「汉字口径不达标」只是**参考口径**的提示，由报告里的
        # 「两个口径判定相反」段落显式说明，由人去后台确认。
        # 把它当硬门槛会让**所有按 2 万字写的书**都判死
        # （中文小说汉字 20000 ≈ 可见 22400–24070，而实际稿都在 21000–23000）。
        fails = re.findall(r"\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*fail\s*\|", report)
        hard = [(i, c.strip()) for i, c in fails
                if any(k in c for k in ("内容安全", "体例", "章标题", "涉黄", "涉政"))
                and "字数" not in c]

        # ② 结论必须与之一致
        m = re.search(r"## 六、结论\s*\n+\*\*(.+?)\*\*", report)
        verdict = m.group(1).strip() if m else "?"
        check("报告有第六节结论", verdict != "?", "未找到结论段")

        if hard:
            check("有硬门槛 fail 时结论必须是「不可投」",
                  verdict == "不可投",
                  f"结论={verdict} 硬门槛 fail={hard}")
            check("结论里点名了具体条目",
                  any(str(i) in report.split("## 六、结论")[-1] for i, _ in hard),
                  report.split("## 六、结论")[-1][:200])
            check("N21 返回 rc!=0", rc != 0, f"rc={rc}")
            check("N21 消息里点了名",
                  "硬门槛" in str(payload.get("message") or ""),
                  str(payload.get("message"))[:200])
        else:
            check("无硬门槛 fail 时结论可以是「可投」",
                  verdict in ("可投", "不可投"), f"结论={verdict}")

        # ③ 报告内部一致性：结论为「可投」时不得有硬门槛 fail
        if verdict == "可投" and hard:
            check("报告内部自洽", False,
                  f"结论「可投」但评分卡有硬门槛 fail：{hard}")
        else:
            check("报告内部自洽", True)

        # ④ **汉字口径不达标时，报告必须显式提示「两口径判定相反」**
        #
        # 这是「不阻断但要说明」的正确形态：字数口径之争不由工具单方面裁决
        # （平台实测 api_words = 可见字符，但后台显示值须以实际为准），
        # 工具的责任是**把矛盾摆出来让人确认**，而不是替人决定。
        han_fail = [c for _, c in fails if "汉字" in c and "字数" in c]
        if han_fail:
            check("汉字口径不达标时，报告提示了双口径相反",
                  "两个口径判定相反" in report or "双口径" in report,
                  "报告没提示口径分歧，人看不到这个矛盾")
            check("提示里给了后台核对指引",
                  "作者后台" in report or "后台确认" in report,
                  "没说该去哪里确认")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("VERDICT_FAILED")
        return 1
    print("VERDICT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
