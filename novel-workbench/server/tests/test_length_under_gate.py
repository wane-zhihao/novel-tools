#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_length_under_gate.py — 正文写短了必须在 N12 就拦下

**为什么要有**（2026-11-29 实测）：

N12 的 prompt 要求「单章 **2000–2600 可见字**，N12 交付前的预检按
`visible_chars_v1` 计字数，**超出 2600 直接判 over 并打回**」。

实测写 **603 可见字**（要求 2000–2600），`C1.N12` 的 `done` 返回 **rc=0 放行**。

### 三重漏洞叠加

| 层 | 情况 |
|---|---|
| `min_size=1800` | 是**字节**门槛，603 汉字 ≈ 1877 字节 → 过了 |
| `_text_preflight` | 只处理 `before > band_max`（超长裁剪），**没有下限检查** |
| `_chapter_check` 返回 rc≠0 时 | 旧代码 `return None` **直接放行** |

于是「写 600 字就交」能一路走到 N16 才被打回，白烧 3 轮。

### 修法（三处）

1. `_text_preflight` 加下限检查：`elif before < band_min` 生成「字数不足」note；
2. `trim_notes` 里的「字数不足」提升为 `blocking`（此前只进 `auto_trim` 信息字段）；
3. `_chapter_check` 返回 rc≠0 时**也要带出**字数不足（旧代码直接 `return None`）。

### 本夹具断言

① 603 可见字 → `_text_preflight` 返回 blocking（不是 None）；
② blocking 里有 `LENGTH_UNDER` 且说明了差多少字；
③ 完整 done 返回 `text_preflight_failed`（rc≠0）；
④ **正常长度（2567 字）不受影响**——放行。

第 4 条最要紧：只测「拦住了」不够，还要测「没误伤」。

跑法：
  python -X utf8 server/tests/test_length_under_gate.py
  → 全过打印 LENGTH_UNDER_OK 并 exit 0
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
SRC_BOOK = Path(r"F:\小说\works\冷启动验收书")



def prepare(root: Path, body_text: str | None = None) -> Path | None:
    """真书副本，游标拨到 C1.N12，可替换第 1 章正文。"""
    if not SRC_BOOK.is_dir():
        return None
    book = root / "b"
    shutil.copytree(SRC_BOOK, book)
    tok = book / "_pipeline" / ".step_token"
    if tok.is_file():
        tok.unlink()
    tk = book / "追踪" / "_tracking-state.json"
    d = json.loads(tk.read_text(encoding="utf-8"))
    d["last_committed_chapter"] = 0
    d["wordcount_records"] = {}
    tk.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    st["cursor"] = "C1.N12"
    st["current_chapter"] = 0
    st["chapters_committed"] = 0
    st["words_total"] = 0
    st["nodes"] = {k: v for k, v in (st.get("nodes") or {}).items()
                   if not re.match(r"^C\d+\.", str(k))}
    (book / "_pipeline" / "state.json").write_text(
        json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    if body_text is not None:
        f = sorted((book / "正文").glob("第001章_*.md"))[0]
        f.write_text(body_text, encoding="utf-8")
    return book


def main() -> int:
    print("== 正文写短了必须在 N12 就拦下 ==")
    if not SRC_BOOK.is_dir():
        print(f"  SKIP [真书不在：{SRC_BOOK}]")
        print("LENGTH_UNDER_OK")
        return 0

    from commands import _text_preflight
    from autopilot import load_state
    from inline_runner import visible_chars

    # ① 短稿（603 字）→ 必须被拦
    root1 = Path(tempfile.mkdtemp(prefix="lu_short_"))
    try:
        short = "# 第001章 测试\n\n" + ("他把工件卡上盘刀具抵上去试车一刀。\n" * 35)
        book = prepare(root1, short)
        if book is None:
            print("  SKIP [准备失败]")
            print("LENGTH_UNDER_OK")
            return 0
        f = sorted((book / "正文").glob("第001章_*.md"))[0]
        n = visible_chars(f.read_text(encoding="utf-8"))
        print(f"  短稿可见字 = {n}")
        res = _text_preflight(book, "C1.N12", load_state(book))
        check("短稿 → _text_preflight 返回 blocking（不是 None）",
              res is not None and res.get("blocking"), str(res)[:150])
        ids = [b.get("id") for b in ((res or {}).get("blocking") or [])]
        check("blocking 里有 LENGTH_UNDER", "LENGTH_UNDER" in ids, str(ids))
        names = " ".join(str(b.get("name") or "") for b in ((res or {}).get("blocking") or []))
        check("说明了差多少字", "还差" in names or "低于" in names, names[:150])

        # ③ 完整 done 应 rc≠0
        o = json.loads(subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "next", "--book", str(book)],
            capture_output=True, text=True, encoding="utf-8", env=ENV).stdout)
        if o.get("node") == "C1.N12":
            rd = subprocess.run(o["done_cmd_for_orchestrator_only"], shell=True,
                                capture_output=True, text=True, encoding="utf-8", env=ENV)
            try:
                e = json.loads(rd.stdout)
            except ValueError:
                e = {}
            check("完整 done 返回 text_preflight_failed",
                  rd.returncode != 0 and e.get("error") == "text_preflight_failed",
                  f"rc={rd.returncode} err={e.get('error')}")
        else:
            print(f"  SKIP [未到 C1.N12，实际 {o.get('node')}]")
    finally:
        shutil.rmtree(root1, ignore_errors=True)

    # ④ 正常长度（真书第 1 章 2567 字）→ 必须放行
    root2 = Path(tempfile.mkdtemp(prefix="lu_ok_"))
    try:
        book2 = prepare(root2)
        if book2 is not None:
            f2 = sorted((book2 / "正文").glob("第001章_*.md"))[0]
            n2 = visible_chars(f2.read_text(encoding="utf-8"))
            res2 = _text_preflight(book2, "C1.N12", load_state(book2))
            check(f"正常长度（{n2} 字）→ 放行（不误伤）",
                  res2 is None, str(res2)[:150])
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    # ⑤ **超长也必须拦**（2026-11-29 加）：
    #    5125 可见字 → 机械裁剪到 3350（上限 2600）→ 仍超 750 字。
    #    旧代码裁完就放行，`done rc=0`；而 N16 的字数闸门会打回，白烧一轮。
    root3 = Path(tempfile.mkdtemp(prefix="lu_over_"))
    try:
        real1 = (SRC_BOOK / "正文" / "第001章_三号床子趴窝第三天.md")
        if real1.is_file():
            txt = real1.read_text(encoding="utf-8")
            over = txt + "\n\n" + txt.split("\n\n", 1)[-1]
            book3 = prepare(root3, over)
            if book3 is not None:
                f3 = sorted((book3 / "正文").glob("第001章_*.md"))[0]
                n3 = visible_chars(f3.read_text(encoding="utf-8"))
                res3 = _text_preflight(book3, "C1.N12", load_state(book3))
                n3b = visible_chars(f3.read_text(encoding="utf-8"))
                check(f"超长（{n3}→{n3b} 字）→ 拦截", res3 is not None
                      and bool(res3.get("blocking")), str(res3)[:150])
                ids3 = [b.get("id") for b in ((res3 or {}).get("blocking") or [])]
                check("超长报 LENGTH_OVER（不是 LENGTH_UNDER）",
                      "LENGTH_OVER" in ids3, str(ids3))
                names3 = " ".join(str(b.get("name") or "")
                                  for b in ((res3 or {}).get("blocking") or []))
                check("超长说明了还超多少字",
                      "还超" in names3 or "超出" in names3, names3[:150])
    finally:
        shutil.rmtree(root3, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("LENGTH_UNDER_FAILED")
        return 1
    print("LENGTH_UNDER_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
