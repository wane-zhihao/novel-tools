#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_reopen.py — 已完稿的书改正文后，必须有正规路径重跑终审链

**为什么要有**（2026-11-28 实测）：

三本书都已有投稿包（游标 `__done__`）。正文被改写之后（人工润色是常态，
《退婚神选》前 8 章就刚被改过），**没有任何合法路径**重跑
N17 合成 → N18 AI味 → N19 漂移/商业张力 → N20 终审 → N21 打包：

  · `next_cursor` 只往前走；
  · `_heal_from_tracking` 的自愈只在游标是 `C{n}.` 节点、且落后于账本时才拨回；
  · `resume` 只清阻断态，不动游标。

于是「改完稿再体检」没有正规走法——只能手改 `state.json`，或者在临时副本上
跑一遍（改不到原书）。`autopilot.py reopen` 补上这条路径。

本夹具断言 reopen 的**边界**（它只能拨游标，绝不能碰正文和账本）：
  ① 游标被拨到 N17，且 `cursor_spec` 立刻解析得到 N17；
  ② **账本一个字都没变**（sha / 字数 / 章数）；
  ③ **正文一个字都没变**；
  ④ 有在途令牌时拒绝（不能把正在跑的节点掀了）；
  ⑤ 非法节点被拒；
  ⑥ 默认目标是 N17（终审链起点）。

跑法：
  python -X utf8 server/tests/test_reopen.py
  → 全过打印 REOPEN_OK 并 exit 0
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"



def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_book(root: Path) -> Path:
    book = root / "book"
    (book / "正文").mkdir(parents=True, exist_ok=True)
    (book / "_pipeline").mkdir(parents=True, exist_ok=True)
    (book / "追踪").mkdir(parents=True, exist_ok=True)
    body = book / "正文" / "第001章_测试.md"
    body.write_text("他把工件卡上盘刀具抵上去试车一刀屑花卷成一条。\n" * 80,
                    encoding="utf-8")
    (book / "追踪" / "_tracking-state.json").write_text(json.dumps({
        "schema_version": 1, "last_committed_chapter": 1,
        "state_revision": 3,
        "wordcount_records": {"1": {"actual": 2200, "body_sha256": sha(body)}},
        "context": {}, "characters": {}, "foreshadow": {}, "timeline": {},
    }, ensure_ascii=False), encoding="utf-8")
    (book / "_pipeline" / "state.json").write_text(json.dumps({
        "schema_version": 2, "book": "测试书", "genre": "shuangwen",
        "target_words": 20000, "max_chapters": 12,
        "current_chapter": 1, "chapters_committed": 1, "words_total": 2200,
        "cursor": "__done__", "nodes": {
            "C1.N16": {"status": "done"},
            "N17": {"status": "done"}, "N18": {"status": "done"},
            "N19": {"status": "done"}, "N20": {"status": "done"},
            "N21": {"status": "done"},
        },
        "blocked_reason": None, "pending_questions": [], "decisions_taken": [],
    }, ensure_ascii=False), encoding="utf-8")
    return book


def run_reopen(book: Path, *args):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / "autopilot.py"), "reopen",
         "--book", str(book), *args],
        capture_output=True, text=True, encoding="utf-8", check=False)


def main() -> int:
    print("== reopen：重开终审链 ==")
    root = Path(tempfile.mkdtemp(prefix="reopen_"))
    try:
        book = build_book(root)
        ledger = book / "追踪" / "_tracking-state.json"
        body = book / "正文" / "第001章_测试.md"
        ledger_before = sha(ledger)
        body_before = sha(body)
        state_path = book / "_pipeline" / "state.json"

        # ① 默认重开到 N17
        proc = run_reopen(book)
        check("reopen 退出码 0", proc.returncode == 0,
              f"rc={proc.returncode} {proc.stdout[:200]} {proc.stderr[:200]}")
        payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
        check("reopen 返回 ok", payload.get("ok") is True, proc.stdout[:200])
        check("reopen 的默认目标是 N17", payload.get("reopened") == "N17",
              str(payload.get("reopened")))
        st = json.loads(state_path.read_text(encoding="utf-8"))
        check("游标被拨到 N17", st.get("cursor") == "N17", str(st.get("cursor")))

        # ② cursor_spec 立刻解析得到 N17（下一跳就是终审链起点）
        sys.path.insert(0, str(SCRIPTS))
        from autopilot import cursor_spec
        spec = cursor_spec(st, book)
        check("cursor_spec 解析到 N17", bool(spec) and spec.get("id") == "N17",
              str(spec.get("id") if spec else None))

        # ③ 账本与正文一个字都没变
        check("账本未被改动", sha(ledger) == ledger_before)
        check("正文未被改动", sha(body) == body_before)
        st2 = json.loads(state_path.read_text(encoding="utf-8"))
        check("章数与字数未被改动",
              st2.get("chapters_committed") == 1 and st2.get("words_total") == 2200,
              f"{st2.get('chapters_committed')} {st2.get('words_total')}")

        # ④ 有在途令牌时拒绝
        (book / "_pipeline" / ".step_token").write_text(json.dumps({
            "token": "tok-x", "node": "N20", "issued_at": "2026-11-28T10:00:00+0800",
        }, ensure_ascii=False), encoding="utf-8")
        busy = run_reopen(book)
        check("有在途令牌时 reopen 被拒", busy.returncode == 2,
              f"rc={busy.returncode} {busy.stdout[:160]}")
        (book / "_pipeline" / ".step_token").unlink()

        # ⑤ 非法节点被拒
        bad = run_reopen(book, "--node", "C5.N09")
        check("非法节点被拒", bad.returncode == 2,
              f"rc={bad.returncode} {bad.stdout[:160]}")
        # ⑥ N20 也允许（重开只跑终审裁决）
        ok20 = run_reopen(book, "--node", "N20")
        check("N20 是合法的重开目标", ok20.returncode == 0,
              f"rc={ok20.returncode} {ok20.stdout[:160]}")

        # ⑦ N18 是合法目标，且 reopen 后游标确实落在 N18
        #
        #    **为什么不在这里断言「next 之后游标离开 N18」**：
        #    本夹具用假 config（假的 ai-patterns.js 是 Python 写的、不是 node 脚本），
        #    N18 的 script 必然跑失败、游标自然不动。那断言在夹具环境里
        #    测的是**夹具的残缺**，不是 reopen 的对错。
        #    「reopen N18 → next 连跑 N18/N19 → 停在 N20」已在**真书**上端到端
        #    验证过（冷启动验收书临时副本，实测停在 N20 终审），
        #    记录在 AUDIT_第一性原理.md 第 50 节的补记里。
        #    这里只钉 reopen 自身的语义：目标合法 + 游标落点正确 + 不碰账本。
        ok18 = run_reopen(book, "--node", "N18")
        check("N18 是合法的重开目标", ok18.returncode == 0,
              f"rc={ok18.returncode} {ok18.stdout[:160]}")
        st18 = json.loads(state_path.read_text(encoding="utf-8"))
        check("重开 N18 后游标落在 N18", st18.get("cursor") == "N18",
              str(st18.get("cursor")))
        check("重开 N18 仍未动账本", sha(ledger) == ledger_before)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("REOPEN_FAILED")
        return 1
    print("REOPEN_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
