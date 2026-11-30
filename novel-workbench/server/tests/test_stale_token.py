#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_stale_token.py — 陈旧令牌不得永久卡死一本书

**为什么要有**（2026-11-29 实测，这是一条真实的死锁）：

《逆袭从掌控系统开始》的 `.step_token` 是 **2026-11-21T10:22** 签发的
（节点 N20），到 11-29 已过期 **8 天**，而 `state.nodes` 里**没有任何 running 节点**
——就是个孤儿令牌。

它导致 `commit --revision` 永远返回：

    {"error": "chapter_busy", "message": "流水线正卡在一个节点上，先恢复或停止"}

于是**这本书无法修复**：

    N20 判 block（4 处复沓）
      → 要求改正文
        → 改正文要先 commit --revision 重封
          → commit 被孤儿令牌挡住
            → 死锁

而 `autopilot.next` **早就有** `node_stale` 判定（默认 1800 秒），
`commit_chapter` 完全没有。同一个「令牌是否还有效」的问题，两处判法不一致。

**修法**：`commit_chapter` 也判陈旧——
令牌超龄，或「节点已不在 running 且超龄 60 秒」→ 清掉令牌并放行。
正在跑的流水线不受影响（令牌是新的，且节点是 running）。

本夹具断言：
  ① 孤儿令牌（超龄 + 节点非 running）→ commit 放行，令牌被清；
  ② 新鲜令牌（刚签发）→ commit 仍拒绝（不能把正在跑的流水线掀了）；
  ③ 令牌文件在放行后被删除（不留残骸）。

跑法：
  python -X utf8 server/tests/test_stale_token.py
  → 全过打印 STALE_TOKEN_OK 并 exit 0
"""
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"



def build_book(root: Path, *, token_age_hours: float, node_status: str) -> Path:
    """用**真实书**做基底，只替换令牌与节点状态。

    为什么不用合成夹具：`storyctl` 的复检对目录结构、细纲命名、字数目标字段
    都有一整套要求（`大纲/细纲_第NNN章.md`、`字数目标`、章节目录…）。
    合成夹具每补一项就多一个待补项，既慢又测不到真正的东西——
    真正要测的是「令牌陈旧时 commit 放不放行」，其余结构应当来自真书。
    """
    import shutil as _sh
    src = Path(r"F:\小说\works\冷启动验收书")
    book = root / f"book-{int(token_age_hours)}-{node_status}"
    if src.is_dir():
        _sh.copytree(src, book)
        st_path = book / "_pipeline" / "state.json"
        st = json.loads(st_path.read_text(encoding="utf-8"))
        st["nodes"] = {**(st.get("nodes") or {}), "N20": {"status": node_status}}
        st["cursor"] = "__done__"
        st_path.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        # 真书不在（换机器时）→ 退化为最小合成夹具，只测令牌分支
        (book / "正文").mkdir(parents=True, exist_ok=True)
        (book / "_pipeline").mkdir(parents=True, exist_ok=True)
        (book / "追踪").mkdir(parents=True, exist_ok=True)
        (book / "正文" / "第001章_测试.md").write_text(
            "他把工件卡上盘刀具抵上去试车一刀。\n" * 120, encoding="utf-8")
        (book / "_pipeline" / "state.json").write_text(json.dumps({
            "schema_version": 2, "book": "测试", "genre": "niandai",
            "target_words": 20000, "max_chapters": 12,
            "current_chapter": 1, "chapters_committed": 1, "words_total": 2400,
            "cursor": "__done__",
            "nodes": {"C1.N16": {"status": "done"}, "N20": {"status": node_status}},
            "blocked_reason": None, "pending_questions": [], "decisions_taken": [],
        }, ensure_ascii=False), encoding="utf-8")
        (book / "追踪" / "_tracking-state.json").write_text(json.dumps({
            "schema_version": 1, "last_committed_chapter": 1,
            "wordcount_records": {"1": {"actual": 2400}},
            "context": {}, "characters": {}, "foreshadow": {}, "timeline": {},
        }, ensure_ascii=False), encoding="utf-8")

    issued = (datetime.now().astimezone()
              - timedelta(hours=token_age_hours)).strftime("%Y-%m-%dT%H:%M:%S%z")
    (book / "_pipeline" / ".step_token").write_text(json.dumps({
        "token": "tok-test", "node": "N20", "issued_at": issued,
    }, ensure_ascii=False), encoding="utf-8")
    return book


def run_commit(book: Path):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / "autopilot.py"),
         "commit", "--book", str(book), "--chapter", "1", "--mode", "revision"],
        capture_output=True, text=True, encoding="utf-8", check=False)


def main() -> int:
    print("== 陈旧令牌不得永久卡死 ==")
    root = Path(tempfile.mkdtemp(prefix="stale_token_"))
    try:
        # ① 孤儿令牌：8 天前签发，节点不是 running
        b1 = build_book(root, token_age_hours=8 * 24, node_status="failed")
        p1 = run_commit(b1)
        check("孤儿令牌（超龄 8 天 + 节点非 running）→ commit 放行",
              p1.returncode == 0,
              f"rc={p1.returncode} {p1.stdout[:200]}")
        check("放行后令牌文件被删除",
              not (b1 / "_pipeline" / ".step_token").is_file(),
              "令牌还在，下次又会卡")

        # ② 新鲜令牌：刚签发，节点 running → 必须仍拒绝
        b2 = build_book(root, token_age_hours=0, node_status="running")
        p2 = run_commit(b2)
        check("新鲜令牌 + 节点 running → commit 仍拒绝（不能掀正在跑的）",
              p2.returncode == 2 and "chapter_busy" in (p2.stdout or ""),
              f"rc={p2.returncode} {p2.stdout[:200]}")
        check("拒绝时不动令牌文件",
              (b2 / "_pipeline" / ".step_token").is_file(),
              "不该删正在用的令牌")

        # ③ 新鲜令牌但节点已结束（刚崩）→ 60 秒内不判陈旧，保守拒绝
        b3 = build_book(root, token_age_hours=0, node_status="failed")
        p3 = run_commit(b3)
        check("刚签发但节点已结束 → 60 秒内保守拒绝",
              p3.returncode == 2,
              f"rc={p3.returncode} {p3.stdout[:200]}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("STALE_TOKEN_FAILED")
        return 1
    print("STALE_TOKEN_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
