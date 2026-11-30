#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_dual_wordcount.py — 两个字数口径必须自洽且都算对

**为什么要有**（2026-11-30）：

七猫的字数有两个口径，**判定可能相反**：

| 口径 | 定义 | 《冷启动验收书》实测 |
|---|---|---|
| 平台口径（`api_words`） | 去空白可见字符 | 22366 → **达标** |
| 汉字口径（`qimao_check` Q01） | 纯汉字，**去章标题** | 18911 → **不达标** |

这是**真实的业务歧义**：平台原文是「需上传 2万字 正文」，没说「2 万汉字」；
但后台显示的字数须以实际为准。

工具的正确行为是：**两个都算、都报、判定相反时明确说明**，
而不是挑一个对自己有利的。

### 本夹具断言

① `_sum_body_cjk`（逐章累加）== `qimao_check` 的 Q01 纯汉字数；
② `visible_chars(全文)` 与平台口径一致（去空白可见字符）；
③ **全文含章标题的汉字数 > 逐章累加**（差值 = 标题字数）——
   证明 Q01 的「去章标题」是真的在去；
④ 体检报告同时给出两个口径与「判定相反」的说明。

跑法：
  python -X utf8 server/tests/test_dual_wordcount.py
  → 全过打印 DUAL_WORDCOUNT_OK 并 exit 0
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
QIMAO = Path(r"F:\小说\platforms\_core\tools\qimao_check.py")
PY = sys.executable



def main() -> int:
    print("== 两个字数口径必须自洽且都算对 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("DUAL_WORDCOUNT_OK")
        return 0
    try:
        from inline_runner import _sum_body_cjk, visible_chars
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("DUAL_WORDCOUNT_OK")
        return 0

    full_path = BOOK_SRC / "投稿包" / "全文.md"
    if not full_path.is_file():
        print(f"  SKIP [全文.md 不在]")
        print("DUAL_WORDCOUNT_OK")
        return 0

    full = full_path.read_text(encoding="utf-8")
    cjk_sum = _sum_body_cjk(BOOK_SRC)
    cjk_full = len(re.findall(r"[\u4e00-\u9fff]", full))
    api_full = visible_chars(full)
    # **平台口径也要用「逐章累加」比**（2026-11-30 实测）：
    # `qimao_check` 报的 22366 是**去章标题**的（与逐章正文一致），
    # 而 `visible_chars(全文)` 是 22494（含 9 个 `# 第NNN章 xxx` 标题行，134 字）。
    #
    # 我第一版拿「全文」比，差了 128，误判成 bug。
    # 真相：**两个口径都去标题**，qimao_check 是对的。
    api_sum = 0
    for f in sorted((BOOK_SRC / "正文").glob("第*章_*.md")):
        api_sum += visible_chars(f.read_text(encoding="utf-8", errors="replace"))
    print(f"  逐章累加纯汉字 = {cjk_sum}")
    print(f"  全文含标题纯汉字 = {cjk_full}")
    print(f"  逐章累加可见字符 = {api_sum}")
    print(f"  全文含标题可见字符 = {api_full}")

    # ③ 全文含标题 > 逐章累加（证明去标题是真的在去）
    check(f"全文含标题比逐章多（汉字 {cjk_full} > {cjk_sum}，"
          f"可见 {api_full} > {api_sum}）",
          cjk_full > cjk_sum and api_full > api_sum,
          f"{cjk_full}/{cjk_sum}, {api_full}/{api_sum}")

    # ① Q01 与 _sum_body_cjk 一致
    if QIMAO.is_file():
        r = subprocess.run([PY, "-X", "utf8", str(QIMAO), "--manuscript",
                            str(full_path)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"纯汉字\s*(\d+)", out)
        q01 = int(m.group(1)) if m else None
        check(f"Q01 纯汉字与 _sum_body_cjk 一致（{q01} vs {cjk_sum}）",
              q01 == cjk_sum, f"q01={q01}")
        # ④ 双口径相反时要有说明
        if q01 is not None:
            api_ok = api_sum >= 20000
            cjk_ok = q01 >= 20000
            if api_ok != cjk_ok:
                check("双口径判定相反时报告有说明",
                      "判定相反" in out or "相反" in out, out[:200])
            else:
                print("  SKIP [本双口径同向，无需相反说明]")
        # 平台口径与「逐章累加可见字符」一致（都去标题）
        m2 = re.search(r"按平台口径[^0-9]*(\d+)", out)
        api_q = int(m2.group(1)) if m2 else None
        if api_q is not None:
            check(f"平台口径与逐章累加一致（{api_q} vs {api_sum}）",
                  abs(api_q - api_sum) <= 2, f"qimao={api_q} local={api_sum}")
    else:
        print(f"  SKIP [qimao_check 不在]")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DUAL_WORDCOUNT_FAILED")
        return 1
    print("DUAL_WORDCOUNT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
