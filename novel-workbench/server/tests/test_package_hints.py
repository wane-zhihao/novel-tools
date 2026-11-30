#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_package_hints.py — 打包失败的报错必须告诉人「下一步做什么」

**为什么要有**（2026-11-29 实测）：

`_package()` 遇到「投稿包/全文.md 不存在」时只报：

    缺少 F:\\小说\\works\\顶职\\投稿包\\全文.md——N17 未成功

这句话说了**什么坏了**，没说**该怎么办**。实测《顶职》就停在这里：
cursor=C10.N09、已封板 9 章、账本一致、正文完整——**一切正常，
只是流水线还没跑到合成步骤**。用户看到「N17 未成功」会以为出错了，
实际只需要继续 `next`。

**报错信息是可诊断性的一部分**。一个只描述症状、不给下一步的报错，
会把人引向错误的方向（去查 N17 为什么"失败"），而真相是"还没跑到"。

本夹具断言三种状态各自给出**正确且可执行**的指引：
  ① 一章都没封 → 先写正文
  ② 停在章节节点（还没跑到合成）→ 继续 next（**顶职 就是这种**）
  ③ 已封板但产物缺失 → reopen N17 重合成

跑法：
  python -X utf8 server/tests/test_package_hints.py
  → 全过打印 PACKAGE_HINTS_OK 并 exit 0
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



def make_book(root: Path, *, committed: int, cursor: str) -> Path:
    book = root / f"book-{committed}-{cursor.replace('.', '_')}"
    (book / "正文").mkdir(parents=True, exist_ok=True)
    (book / "_pipeline").mkdir(parents=True, exist_ok=True)
    for i in range(1, max(committed, 1) + 1):
        (book / "正文" / f"第{i:03d}章_测试.md").write_text(
            "他把工件卡上盘刀具抵上去试车。\n" * 60, encoding="utf-8")
    return book


def package_msg(book: Path, st: dict) -> str:
    from inline_runner import _package
    rc, msg = _package(book, st)
    return msg


def main() -> int:
    print("== 打包失败必须给可执行的下一步 ==")
    root = Path(tempfile.mkdtemp(prefix="pkg_hints_"))
    try:
        # ① 一章都没封
        b1 = make_book(root, committed=0, cursor="C1.N09")
        m1 = package_msg(b1, {"book": "测试", "chapters_committed": 0, "cursor": "C1.N09"})
        check("零封板 → 提示先写正文",
              "封板" in m1 and "next" in m1, m1[:160])
        check("零封板 → 不说「N17 未成功」这种误导话",
              "N17 未成功" not in m1, m1[:160])

        # ② 停在章节节点（顶职 就是这种：已封 9 章，cursor=C10.N09）
        b2 = make_book(root, committed=9, cursor="C10.N09")
        m2 = package_msg(b2, {"book": "测试", "chapters_committed": 9,
                              "cursor": "C10.N09"})
        check("停在章节节点 → 提示继续 next",
              "继续跑" in m2 and "next" in m2, m2[:200])
        check("停在章节节点 → 说明还没跑到合成（不是出错）",
              "还没跑到" in m2, m2[:200])
        check("停在章节节点 → 带出当前 cursor 与已封章数",
              "C10.N09" in m2 and "9" in m2, m2[:200])

        # ③ 已封板但产物缺失 → reopen N17
        b3 = make_book(root, committed=9, cursor="__done__")
        m3 = package_msg(b3, {"book": "测试", "chapters_committed": 9,
                              "cursor": "__done__"})
        check("产物缺失 → 提示 reopen N17",
              "reopen" in m3 and "N17" in m3, m3[:200])

        # ④ 所有分支都必须提到具体命令（可执行），而不只是描述症状
        for label, msg in (("零封板", m1), ("章节节点", m2), ("产物缺失", m3)):
            check(f"{label} → 报错里含具体命令",
                  "autopilot.py" in msg, msg[:160])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("PACKAGE_HINTS_FAILED")
        return 1
    print("PACKAGE_HINTS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
