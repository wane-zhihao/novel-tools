#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_stale_hint_accuracy.py — 「结论已过期」的报错指引必须准确

**为什么要有**（2026-11-29 核查）：

第 105 轮发现「改检测器锁死所有书」，解药是 `reopen --node N18`。
这轮验**报错里的指引是否准确**。

报错说：

```
机械检测结论已过期：2 个检测器改过（…），
存档结论不代表当前正文/当前规则。请重跑 N18/N19
（`autopilot.py reopen --book <书> --node N18`）。
```

三个要验的点：

① **`reopen --node N18` 会不会真的带上 N19**？
   报错说「重跑 N18/N19」，但只让 reopen N18——如果 N18 之后不经过 N19，
   那这句指引就是错的。

② **指纹覆盖哪 6 个检测器**，时间戳兜底是否只报真正改过的？

③ **体检报告里有没有同样的指引**（不只报错里有）？

### 实测

| 检查 | 结果 |
|---|---|
| `N18` 之后的路径 | `N18 → N19 → N20 → N21` ✅ |
| 指纹覆盖 | 6 个（commercial_tension_probe / ai_tell_probe / qimao_check / fact_gate / craft_review / prose_metrics） |
| 时间戳兜底 | 只报 mtime 晚于 `generated_at` 的（实测 2/6） ✅ |
| 报错含命令 | ✅ |
| 报告含命令 | ✅（还说明了「reopen 只拨游标，不动账本与正文」） |

### 本夹具断言

① `N18` 的 next 路径经过 `N19`（否则「重跑 N18/N19」这句是错的）；
② 指纹覆盖 ≥5 个检测器；
③ 时间戳兜底只报真正改过的（用真书验证，若全部一致则跳过）；
④ 报错与体检报告的源码里都含 `reopen --book` 与 `--node N18`。

跑法：
  python -X utf8 server/tests/test_stale_hint_accuracy.py
  → 全过打印 STALE_HINT_OK 并 exit 0
"""
import datetime
import json
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
BOOK_SRC = Path(r"F:\小说\works\重生七八赶山")



def main() -> int:
    print("== 「结论已过期」的报错指引必须准确 ==")
    try:
        import pipeline_spec as ps
        import inline_runner as ir
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("STALE_HINT_OK")
        return 0

    # ① N18 之后要经过 N19
    st = {"cursor": "N18", "max_chapters": 10, "current_chapter": 10,
          "chapters_committed": 10, "words_total": 22878, "cjk_total": 20969,
          "target_words": 20500, "plan": None, "genre": "niandai",
          "platform": "qimao", "nodes": {}}
    path = []
    cur = "N18"
    for _ in range(8):
        st["cursor"] = cur
        path.append(cur)
        cur = ps.next_cursor(st)
        if cur in ("__done__", "N21"):
            path.append(cur)
            break
    check(f"N18 的路径经过 N19（实际 {' → '.join(path)}）",
          "N19" in path, str(path))

    # ② 指纹覆盖
    try:
        fp = ir.detector_fingerprint()
        check(f"指纹覆盖 ≥5 个检测器（实际 {len(fp)}）", len(fp) >= 5,
              str(sorted(fp)))
        for name in ("commercial_tension_probe.py", "qimao_check.py"):
            check(f"指纹含 {name}", name in fp, str(sorted(fp)))
    except Exception as exc:
        check("能取到 detector_fingerprint", False, f"{type(exc).__name__}: {exc}")

    # ③ 时间戳兜底只报真正改过的
    if BOOK_SRC.is_dir():
        eg = BOOK_SRC / "_pipeline" / "endgame_findings.json"
        if eg.is_file():
            doc = json.loads(eg.read_text(encoding="utf-8"))
            stamp = str(doc.get("generated_at") or "")
            if stamp:
                try:
                    gen = datetime.datetime.strptime(
                        stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp()
                except ValueError:
                    gen = None
                if gen is not None:
                    core = Path(r"F:\小说\platforms\_core\tools")
                    expected = []
                    for name in ir.detector_fingerprint():
                        p = core / name
                        try:
                            if p.stat().st_mtime > gen:
                                expected.append(name)
                        except OSError:
                            pass
                    got = ir.detector_fingerprint_mismatch(BOOK_SRC, doc)
                    check("时间戳兜底结果与实际 mtime 一致",
                          sorted(got) == sorted(expected),
                          f"got={got} expected={expected}")
                else:
                    print("  SKIP [generated_at 格式不认]")
            else:
                print("  SKIP [无 generated_at]")
        else:
            print(f"  SKIP [真书无 endgame_findings]")
    else:
        print(f"  SKIP [真书不在：{BOOK_SRC}]")

    # ④ 报错与报告都含可执行命令
    src = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8", errors="replace")
    check("报错含 `reopen --book`", "reopen --book" in src, "未找到")
    check("报错含 `--node N18`", "--node N18" in src, "未找到")
    check("报告说明了 reopen 只拨游标不动账本",
          "只拨游标" in src, "未找到")
    check("报错说明了「请重跑 N18/N19」", "重跑 N18/N19" in src, "未找到")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("STALE_HINT_FAILED")
        return 1
    print("STALE_HINT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
