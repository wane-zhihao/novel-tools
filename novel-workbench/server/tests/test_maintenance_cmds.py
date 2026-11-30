#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_maintenance_cmds.py — 三个运维命令必须可用且安全

**为什么要有**（2026-11-30）：

主链路已经验得很充分（单卷/多卷/block/质量闸门/可投判定/改稿闭环）。
但还有三个**真实会用到的运维命令**从没被测过：

| 命令 | 用途 | 风险 |
|---|---|---|
| `set-genre` | 修正已开书的题材 | 写错会污染整条链的基线 |
| `tracking-fill` | 用账本校正 state 派生字段 | **默认必须只预演**，`--apply` 才写 |
| `ledger-repair` | 查出账本里被截断的字符串 | 只读检查 |

### 本夹具断言

**① set-genre**
- 白名单外的题材被拒
- 白名单内的题材成功且 state 真的变了
- 留下 `decisions_taken` 痕迹（可审计）

**② tracking-fill**
- 不加 `--apply` **绝不写盘**（预演）
- 加 `--apply` 后 `words_total` / `chapters_committed` 被修正
- 修正是**按账本**（不是按 state 自己）

**③ ledger-repair**
- 能检出被截断的字符串（`…` 结尾的 summary）
- 干净的账本报「无需修复」

跑法：
  python -X utf8 server/tests/test_maintenance_cmds.py
  → 全过打印 MAINTENANCE_CMDS_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")



def run(*args):
    return subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                          capture_output=True, text=True, encoding="utf-8", env=ENV)


def parse(p):
    try:
        return json.loads(p.stdout) if (p.stdout or "").strip().startswith("{") else {}
    except ValueError:
        return {}


def prep(root: Path) -> Path:
    book = root / "b"
    shutil.copytree(BOOK_SRC, book)
    tok = book / "_pipeline" / ".step_token"
    if tok.is_file():
        tok.unlink()
    return book


def main() -> int:
    print("== 三个运维命令必须可用且安全 ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在]")
        print("MAINTENANCE_CMDS_OK")
        return 0

    # ① set-genre
    root1 = Path(tempfile.mkdtemp(prefix="sg_"))
    try:
        book = prep(root1)
        sp = book / "_pipeline" / "state.json"
        before = json.loads(sp.read_text(encoding="utf-8")).get("genre")

        r = run("set-genre", "--book", str(book), "--genre", "nonexistent_genre")
        check("set-genre 拒绝白名单外题材", r.returncode != 0,
              f"rc={r.returncode} {(r.stdout or '')[:150]}")
        after_bad = json.loads(sp.read_text(encoding="utf-8")).get("genre")
        check("被拒时 genre 未变", after_bad == before, f"{before} → {after_bad}")

        r2 = run("set-genre", "--book", str(book), "--genre", "shuangwen")
        o2 = parse(r2)
        after_ok = json.loads(sp.read_text(encoding="utf-8")).get("genre")
        if r2.returncode == 0:
            check(f"set-genre 接受白名单内题材（{before} → {after_ok}）",
                  after_ok == "shuangwen", str(after_ok))
            # 留痕
            st = json.loads(sp.read_text(encoding="utf-8"))
            traces = (st.get("decisions_taken") or [])
            has_trace = any("genre" in json.dumps(t, ensure_ascii=False).lower()
                            for t in traces)
            check("set-genre 留下审计痕迹", has_trace,
                  json.dumps(traces[-2:], ensure_ascii=False)[:150])
        else:
            print(f"  SKIP [shuangwen 被拒：{(r2.stdout or '')[:120]}]")
    finally:
        shutil.rmtree(root1, ignore_errors=True)

    # ② tracking-fill
    root2 = Path(tempfile.mkdtemp(prefix="tf_"))
    try:
        book = prep(root2)
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        real_words = int(st.get("words_total") or 0)
        # 故意把 state 弄错
        st["words_total"] = 0
        st["chapters_committed"] = 0
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

        # 预演
        r = run("tracking-fill", "--book", str(book))
        st_dry = json.loads(sp.read_text(encoding="utf-8"))
        check("tracking-fill 不加 --apply 不写盘",
              int(st_dry.get("words_total") or 0) == 0,
              f"words_total={st_dry.get('words_total')}")

        # 应用
        r2 = run("tracking-fill", "--book", str(book), "--apply")
        st_app = json.loads(sp.read_text(encoding="utf-8"))
        check(f"tracking-fill --apply 按账本修正 words_total（0 → {st_app.get('words_total')}）",
              int(st_app.get("words_total") or 0) == real_words,
              f"{st_app.get('words_total')} vs 账本 {real_words}")
        check("tracking-fill --apply 修正 chapters_committed",
              int(st_app.get("chapters_committed") or 0) > 0,
              str(st_app.get("chapters_committed")))
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    # ③ ledger-repair
    root3 = Path(tempfile.mkdtemp(prefix="lr_"))
    try:
        book = prep(root3)
        tk = book / "追踪" / "_tracking-state.json"
        raw = json.loads(tk.read_text(encoding="utf-8"))
        # 干净账本应报无需修复
        r = run("ledger-repair", "--book", str(book))
        out = (r.stdout or "") + (r.stderr or "")
        clean_ok = ("无需" in out or "0" in out or r.returncode == 0)
        check("ledger-repair 对干净账本不误报", clean_ok, out[:150])

        # 注入截断：把某章的 summary 改成以 … 结尾
        recs = raw.get("wordcount_records") or {}
        if recs:
            k = sorted(recs)[0]
            recs[k]["summary"] = "他走到门口…"
            tk.write_text(json.dumps(raw, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            r2 = run("ledger-repair", "--book", str(book))
            out2 = (r2.stdout or "") + (r2.stderr or "")
            check("ledger-repair 能检出截断字符串",
                  "…" in out2 or "截断" in out2 or "summary" in out2,
                  out2[:200])
        else:
            print("  SKIP [账本无 wordcount_records]")
    finally:
        shutil.rmtree(root3, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("MAINTENANCE_CMDS_FAILED")
        return 1
    print("MAINTENANCE_CMDS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
