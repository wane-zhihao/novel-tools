#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_init_arg_guards.py — init 的三个参数必须有校验

**为什么要有**（2026-11-29 实测）：

`init` 把参数原样存进 state，从不检查合理性。逐项测下来发现三个真问题：

### ① `--target-words 0` 或负数

终止条件是 `words_total >= target_words`。取 0 让它**恒真** ——
第 1 章写完就判定「已达字数」跳 N17 去打包。

### ② `--vol-llm-cap -1`

实测 `next` 返回 **node=None**（预算为负被当成"已耗尽"，静默不推进）。
编排者看到 `node=None` 完全不知道发生了什么。

### ③ `--platform nonexistent`

`init` rc=0 存进 state，然后 `next` **rc=1 且不输出错误信息** ——
完全不知道为什么失败。

### 修法

三个参数在 init 就校验：

| 参数 | 判据 | 错误码 |
|---|---|---|
| `target_words` | `<= 0` 拒绝 | `bad_target_words` |
| `vol_llm_cap` | `< 0` 拒绝 | `bad_vol_llm_cap` |
| `platform` | 不在 `CFG["PLATFORMS"]` 里拒绝 | `unknown_platform` |

每个错误都带 `message`（说清为什么）与 `hint`（说清该改成什么）。

### 本夹具断言

每组：应拒/应放行 + 拒绝时 `state.json` 未被创建 + 有 `message`。

跑法：
  python -X utf8 server/tests/test_init_arg_guards.py
  → 全过打印 INIT_ARG_OK 并 exit 0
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



def run_init(**kw):
    root = Path(tempfile.mkdtemp(prefix="ia_"))
    book = root / "b"
    args = [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
            "--title", "测试", "--genre", "niandai",
            "--target-words", str(kw.get("tw", 24000)),
            "--max-chapters", str(kw.get("mc", 12))]
    if kw.get("platform") is not None:
        args += ["--platform", str(kw["platform"])]
    if kw.get("cap") is not None:
        args += ["--vol-llm-cap", str(kw["cap"])]
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=ENV)
    try:
        o = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    except ValueError:
        o = {}
    exists = (book / "_pipeline" / "state.json").is_file()
    shutil.rmtree(root, ignore_errors=True)
    return r, o, exists


def main() -> int:
    print("== init 的三个参数必须有校验 ==")

    cases = [
        # (label, kwargs, 应拒绝, 期望错误码)
        ("target_words=0", dict(tw=0), True, "bad_target_words"),
        ("target_words=-100", dict(tw=-100), True, "bad_target_words"),
        ("target_words=24000", dict(tw=24000), False, None),
        ("vol_llm_cap=-1", dict(cap=-1), True, "bad_vol_llm_cap"),
        ("vol_llm_cap=0（走默认）", dict(cap=0), False, None),
        ("vol_llm_cap=80", dict(cap=80), False, None),
        ("platform=nonexistent", dict(platform="nonexistent"), True, "unknown_platform"),
        ("platform=qimao", dict(platform="qimao"), False, None),
    ]

    for label, kw, should_fail, want_err in cases:
        r, o, exists = run_init(**kw)
        failed = r.returncode != 0
        check(f"{label} → {'拒绝' if should_fail else '放行'}",
              failed == should_fail, f"rc={r.returncode} err={o.get('error')}")
        if should_fail:
            check(f"{label}：错误码是 {want_err}",
                  o.get("error") == want_err, str(o.get("error")))
            check(f"{label}：有 message 说明原因",
                  bool(o.get("message")), "缺 message")
            check(f"{label}：不留下 state.json", not exists, "state 仍被创建")
        else:
            check(f"{label}：留下 state.json", exists, "state 未创建")

    # vol_llm_cap=0 应被兜成默认值（不是 0）
    root = Path(tempfile.mkdtemp(prefix="ia_cap_"))
    try:
        book = root / "b"
        subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
             "--title", "测试", "--genre", "niandai",
             "--target-words", "24000", "--max-chapters", "12",
             "--vol-size", "6", "--vol-llm-cap", "0"],
            capture_output=True, text=True, encoding="utf-8", env=ENV)
        sp = book / "_pipeline" / "state.json"
        if sp.is_file():
            plan = json.loads(sp.read_text(encoding="utf-8")).get("plan") or {}
            cap = plan.get("vol_llm_cap")
            check("vol_llm_cap=0 被兜成正值（不是 0）",
                  isinstance(cap, int) and cap > 0, f"cap={cap}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("INIT_ARG_FAILED")
        return 1
    print("INIT_ARG_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
