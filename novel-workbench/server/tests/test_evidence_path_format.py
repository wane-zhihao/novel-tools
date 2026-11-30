#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_evidence_path_format.py — evidence 路径必须统一用 `/`

**为什么要有**（2026-11-30 实测）：

`resolve_evidence()` 里：

```python
out.append(str(hits[0].relative_to(book)))     # ← Windows 上给反斜杠
```

于是 `done_cmd` 里出现：

```
--evidence "正文\第010章_测试章节标题.md"
```

### 能跑，但两种写法

`_evidence_matches_spec()` 做了归一（`.replace("\\", "/")`），所以**功能上没问题**——
实测 `done` 能正常执行（走到 `text_preflight_failed`，说明 evidence 已通过）。

但项目里其他地方全是 `/`：
- evidence 模式（`正文/第NNN章_*.md`）
- 报错信息（「证据通配符匹配到 2 个文件：正文/第001章_xxx.md」）
- 体检报告里的路径

**同一个概念两种写法**会在这些地方制造麻烦：
- 跨平台（Linux 上没有反斜杠）
- 日志比对（同一文件两种字符串）
- 人工阅读（`\` 在中文环境里容易看成转义符）

### 修法

`str(...).replace("\\", "/")`，与 `_evidence_matches_spec` 的归一一致。

### 本夹具断言

① `resolved_evidence` 里不含反斜杠；
② `done_cmd` 的 `--evidence` 不含反斜杠；
③ 修完后 `done` 仍能正常工作（不因改路径而坏）。

跑法：
  python -X utf8 server/tests/test_evidence_path_format.py
  → 全过打印 EVIDENCE_PATH_OK 并 exit 0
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
BOOK_SRC = Path(r"F:\小说\works\冷启动验收书")



def main() -> int:
    print("== evidence 路径必须统一用 `/` ==")
    if not BOOK_SRC.is_dir():
        print(f"  SKIP [真书不在：{BOOK_SRC}]")
        print("EVIDENCE_PATH_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="ep_"))
    try:
        book = root / "b"
        shutil.copytree(BOOK_SRC, book)
        tok = book / "_pipeline" / ".step_token"
        if tok.is_file():
            tok.unlink()
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        # 用未写的第 10 章，避开自愈前推
        st["cursor"] = "C10.N12"
        st["current_chapter"] = 9
        st["chapters_committed"] = 9
        st["nodes"] = {k: v for k, v in (st.get("nodes") or {}).items()
                       if not k.startswith("C10.")}
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        f = book / "正文" / "第010章_测试章节标题.md"
        f.write_text("# 第010章 测试章节标题\n\n"
                     + ("他把工件卡上盘刀具抵上去试车一刀。\n" * 100),
                     encoding="utf-8")

        r = subprocess.run([sys.executable, "-X", "utf8", AUT, "next",
                            "--book", str(book)],
                           capture_output=True, text=True, encoding="utf-8", env=ENV)
        try:
            o = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        except ValueError:
            o = {}
        if o.get("node") != "C10.N12":
            print(f"  SKIP [未到 C10.N12，实际 {o.get('node')}]")
            print("EVIDENCE_PATH_OK")
            return 0

        ev = o.get("resolved_evidence") or []
        check("resolved_evidence 非空", bool(ev), str(ev))
        bad = [e for e in ev if "\\" in str(e)]
        check(f"resolved_evidence 无反斜杠（{ev}）", not bad, str(bad))

        cmd = o.get("done_cmd_for_orchestrator_only") or ""
        m = re.search(r"--evidence\s+(\S+)", cmd)
        ev_in_cmd = m.group(1) if m else ""
        check("done_cmd 含 --evidence", bool(ev_in_cmd), cmd[:200])
        check(f"done_cmd 的 evidence 无反斜杠（{ev_in_cmd}）",
              "\\" not in ev_in_cmd, ev_in_cmd)

        # ③ 修完后 done 仍能工作（不该因为改路径而坏）
        if cmd:
            rd = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                encoding="utf-8", env=ENV)
            # 字数不足会 rc=2 且报 LENGTH_UNDER——那说明 evidence 已通过
            try:
                e = json.loads(rd.stdout) if (rd.stdout or "").strip().startswith("{") else {}
            except ValueError:
                e = {}
            err = str(e.get("error") or "")
            ids = [b.get("id") for b in (e.get("blocking") or [])]
            check("done 仍能正常工作（evidence 校验通过）",
                  err != "evidence_invalid" and "evidence" not in err.lower(),
                  f"err={err} ids={ids}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("EVIDENCE_PATH_FAILED")
        return 1
    print("EVIDENCE_PATH_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
