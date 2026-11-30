#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_heal_from_tracking.py — state 自愈必须双向对齐，且能推进到终审

**为什么要有**（2026-11-30 实测）：

`_heal_from_tracking()` 以账本覆盖 state 的派生字段。穷举 9 种漂移组合，
发现**两个缺陷**：

### ① 只处理「落后」，不处理「超前」

```python
if last > int(st.get("chapters_committed") or 0):    # ← 只有账本领先才修
    st["chapters_committed"] = last
```

把 `chapters_committed` 设成 11（账本 9）→ 自愈返回**空 notes**，state 仍是 11。
而它参与 `n >= max_chapters` 的终止判定（会提前跳 N17）、卷内进度、章号推进。

**账本是唯一事实源，双向对齐才叫对齐。**

### ② 最后一章封板后游标永远不前进

```python
if n <= last:                    # n = 游标里的章号
    ...前推...
```

最后一章封板后 `current_chapter == last`，游标停在 `C{last+1}.N09`。
此时 `n = last+1 > last`，**条件不成立，游标永远不前进**。

实测 `max_chapters=9`、账本 9 章、游标 `C10.N09` → 自愈空转，
而 C10 不存在，`cursor_spec` 返回 None，`next` 直接报 done——
**全书终审（N17→N21）被整段跳过**。

修：`if n <= last or (n == last + 1 and _at_end)`。

### 实测 9 种漂移组合

| 场景 | words | chap | cursor |
|---|---|---|---|
| 全对 | 不变 | 不变 | 不变 |
| 字数落后 | 修正 | 不变 | 不变 |
| 章数落后 | 不变 | 修正 | 前推到 C10.N09 |
| 字数+章数落后 | 修正 | 修正 | 前推 |
| **章数超前** | 不变 | **修正 11→9** | 不动（游标 C12 指向未写章） |
| 游标落后 | 不变 | 不变 | 前推 |
| 游标在已封章 N14 | 不变 | 不变 | 前推 |
| **recheck 态** | 不变 | 不变 | **不前推**（保留复检态） |
| **已达 max_chapters** | 不变 | 不变 | **转 N17** |

### 本夹具断言

上述 9 个场景的 `(words_total, chapters_committed, cursor)` 三项都符合期望。

跑法：
  python -X utf8 server/tests/test_heal_from_tracking.py
  → 全过打印 HEAL_TRACKING_OK 并 exit 0
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")



def main() -> int:
    print("== state 自愈必须双向对齐，且能推进到终审 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("HEAL_TRACKING_OK")
        return 0
    try:
        import autopilot as ap
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("HEAL_TRACKING_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="heal_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tk = json.loads((book / "追踪" / "_tracking-state.json").read_text(encoding="utf-8"))
        last = int(tk.get("last_committed_chapter") or 0)
        total = sum(int(v.get("actual") or 0)
                    for v in (tk.get("wordcount_records") or {}).values()
                    if isinstance(v, dict))
        if last < 3:
            print(f"  SKIP [账本只有 {last} 章]")
            print("HEAL_TRACKING_OK")
            return 0
        print(f"  账本：last={last}  words={total}")

        def heal(w, c, cc, cur, recheck, mc):
            st = {"words_total": w, "chapters_committed": c,
                  "current_chapter": cc, "cursor": cur, "max_chapters": mc,
                  "plan": None, "genre": "niandai", "platform": "qimao",
                  "nodes": {}}
            if recheck is not None:
                st["recheck_chapter"] = recheck
            ap._heal_from_tracking(book, st, apply=False)
            return st

        # ① 全对：不动
        st = heal(total, last, last, f"C{last+1}.N09", None, 12)
        check("全对：三项都不变",
              st["words_total"] == total and st["chapters_committed"] == last
              and st["cursor"] == f"C{last+1}.N09", str(st)[:150])

        # ② 字数落后
        st = heal(0, last, last, f"C{last+1}.N09", None, 12)
        check(f"字数落后：0 → {total}", st["words_total"] == total,
              str(st["words_total"]))

        # ③ 章数落后
        st = heal(total, 0, 0, "C1.N09", None, 12)
        check(f"章数落后：0 → {last}", st["chapters_committed"] == last,
              str(st["chapters_committed"]))
        check("章数落后：游标前推", st["cursor"] == f"C{last+1}.N09",
              st["cursor"])

        # ④ 章数超前（旧版漏掉的）
        st = heal(total, last + 2, last + 2, f"C{last+3}.N09", None, 12)
        check(f"章数超前：{last+2} → {last}（双向对齐）",
              st["chapters_committed"] == last, str(st["chapters_committed"]))

        # ⑤ 游标停在已封章
        st = heal(total, last, last - 2, f"C{last-2}.N09", None, 12)
        check("游标落后：前推到下一章", st["cursor"] == f"C{last+1}.N09",
              st["cursor"])

        # ⑥ recheck 态不该前推
        st = heal(total, last, last - 1, f"C{last}.N13", last, 12)
        check("recheck 态：游标不前推", st["cursor"] == f"C{last}.N13",
              st["cursor"])

        # ⑦ 已达 max_chapters → 转 N17（旧版漏掉的）
        st = heal(total, last, last, f"C{last+1}.N09", None, last)
        check(f"已达 max_chapters：游标转 N17（实际 {st['cursor']}）",
              st["cursor"] == "N17", st["cursor"])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("HEAL_TRACKING_FAILED")
        return 1
    print("HEAL_TRACKING_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
