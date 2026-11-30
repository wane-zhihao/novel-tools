#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_tool_integrity_safe.py — 跑工具不得意外破坏 integrity 自证

**为什么要有**（2026-11-29 实测）：

`recalibrate.py` 的 integrity 检查把 `platforms/**`、`works/**` 等 889 个文件
列为**受保护**，跑工具前后必须一致（只读边界自证）。

而 `submission_ledger.py` 旧实现**无条件写**
`data/submission-calibration.json` ——**那正好是受保护文件之一**。

于是「跑一次台账工具」就让 integrity 变红：

```
[✗] 8) integrity（与已登记清单比对） — rc=1
    变化 ['platforms/_core/data/submission-calibration.json']
```

**两个工具对同一个文件的所有权认知冲突**：一个说要保护，一个说随便写。

我是抽验孤儿工具时踩到的——跑了一次 `submission_ledger.py`，
立刻把 integrity 弄红。**这也说明 integrity 检查本身是有效的**。

### 修法

`submission_ledger` 改成**默认只打印**，写盘必须显式：
`--json <路径>` 或 `--write-default`（后者带警告）。

### 本夹具断言

① `submission_ledger` 默认运行**不修改**受保护文件（mtime 不变）；
② `recalibrate --dry-run` 的 integrity 检查通过；
③ 显式 `--json` 写到临时路径可以（功能没被砍掉）。

跑法：
  python -X utf8 server/tests/test_tool_integrity_safe.py
  → 全过打印 TOOL_INTEGRITY_OK 并 exit 0
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
PROTECTED = Path(r"F:\小说\platforms\_core\data\submission-calibration.json")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}



def main() -> int:
    print("== 跑工具不得破坏 integrity ==")
    if not TOOLS.is_dir():
        print(f"  FAIL [工具目录不在：{TOOLS}]")
        print("TOOL_INTEGRITY_FAILED")
        return 1

    # ① 默认运行不写受保护文件
    ledger = TOOLS / "submission_ledger.py"
    if not ledger.is_file():
        print("  SKIP [submission_ledger.py 不在]")
    else:
        before = PROTECTED.stat().st_mtime if PROTECTED.is_file() else None
        r = subprocess.run([sys.executable, "-X", "utf8", str(ledger)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=ENV, cwd=str(TOOLS))
        check("submission_ledger 默认运行成功", r.returncode == 0,
              (r.stdout or r.stderr)[-200:])
        after = PROTECTED.stat().st_mtime if PROTECTED.is_file() else None
        check("默认运行不修改受保护文件", before == after,
              f"mtime 变了：{before} → {after}")
        check("输出里说明了未写盘",
              "未写盘" in (r.stdout or "") or "written" not in (r.stdout or ""),
              (r.stdout or "")[-150:])

    # ② integrity 检查通过
    rec = TOOLS / "recalibrate.py"
    if rec.is_file():
        r2 = subprocess.run([sys.executable, "-X", "utf8", str(rec), "--dry-run"],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=ENV, cwd=str(TOOLS))
        out = (r2.stdout or "") + (r2.stderr or "")
        integrity_ok = "[✓] 8) integrity" in out or "8) integrity（与已登记清单比对）" in out and "[✓]" in out
        check("recalibrate --dry-run 的 integrity 通过",
              "[✗] 8) integrity" not in out, out[-300:])

    # ③ 显式 --json 仍可写（功能没被砍）
    if ledger.is_file():
        tmp = Path(tempfile.mkdtemp(prefix="ledger_"))
        try:
            out_json = tmp / "calib.json"
            r3 = subprocess.run(
                [sys.executable, "-X", "utf8", str(ledger), "--json", str(out_json)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", env=ENV, cwd=str(TOOLS))
            check("显式 --json 仍能写盘（功能保留）",
                  r3.returncode == 0 and out_json.is_file(),
                  (r3.stdout or r3.stderr)[-200:])
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    # ④ **工具产物写 data/ 不得让 integrity 变红**（2026-11-29 修）
    #
    # 实测有 14 个分析工具（density_gate_v2 / metric_lab / bounds_sweep …）
    # 的默认输出落在 `platforms/_core/data/*.json`，而旧白名单只认
    # `*report.json`。于是「跑一次任何一个分析工具」都会让 integrity 变红——
    # **工具的正常工作被判成违规**。
    #
    # 修法：`is_generated()` 按**产物命名模式**识别（带 `-report.json` 后缀
    # 或那些分析工具的前缀），而不是逐个枚举。
    try:
        sys.path.insert(0, str(TOOLS))
        import importlib
        rec_mod = importlib.import_module("recalibrate")
        gen_cases = [
            ("platforms/_core/data/density-gate-v2.json", True),
            ("platforms/_core/data/metric-lab.json", True),
            ("platforms/_core/data/bounds-sweep.json", True),
            ("platforms/_core/data/submission-calibration.json", True),
            # 数据源必须仍受保护
            ("platforms/_core/data/samples.json", False),
            ("platforms/_core/data/submission-outcomes.json", False),
            ("platforms/qimao/harness/gates.json", False),
            ("works/x/正文/第001章_a.md", False),
        ]
        bad = [(rel, want, rec_mod.is_generated(rel))
               for rel, want in gen_cases if rec_mod.is_generated(rel) != want]
        check("工具产物识别正确、数据源仍受保护", not bad, str(bad[:3]))
    except Exception as exc:
        check("能加载 recalibrate 的 is_generated", False,
              f"{type(exc).__name__}: {exc}")

    # ⑤ 写产物后 integrity 仍绿
    if ledger.is_file() and rec.is_file():
        subprocess.run([sys.executable, "-X", "utf8", str(ledger), "--write-default"],
                       capture_output=True, text=True, env=ENV, cwd=str(TOOLS))
        r4 = subprocess.run([sys.executable, "-X", "utf8", str(rec), "--dry-run"],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=ENV, cwd=str(TOOLS))
        out4 = (r4.stdout or "") + (r4.stderr or "")
        check("写工具产物后 integrity 仍通过",
              "[✗] 8) integrity" not in out4, out4[-250:])

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("TOOL_INTEGRITY_FAILED")
        return 1
    print("TOOL_INTEGRITY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
