#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_probe_cli.py — 探针脚本的 CLI 必须可诊断

**为什么要有**（2026-11-29 实测）：

`clarity_org_probe.py --help` 与 `style_probe.py --help` 都抛原始 traceback：

```
FileNotFoundError: [Errno 2] No such file or directory: '--help'
```

原因：它们把 `sys.argv[1:]` 直接当文件列表，`--help` 被当成文件名。
而 `clarity_org_probe` 连**空参数**都不检查。

探针是给 judge / 编排者调的——**报错必须是「怎么用」，不是 traceback**。

### 修法

两个探针统一加：

```python
if not files or any(a in ("-h", "--help") for a in files):
    print(_usage); return 0
_missing = [f for f in files if not Path(f).is_file()]
if _missing:
    print(f"错误：文件不存在 {_missing[:3]}\n{_usage}"); return 2
```

### 一个容易忽略的点

修 `--help` 时才发现两个文件都**没 import `Path`**——
因为旧代码只用 `open(path, 'rb')`，不需要 `Path`。
**加新逻辑时要检查它依赖的 import 是否存在。**

### 本夹具断言

① `--help` 返回 0 且输出含 `usage:`；
② 无参数时同样输出 `usage:`（不抛 traceback）；
③ 文件不存在时输出「文件不存在」+ `usage:`，返回非 0；
④ **真文件仍正常输出表格**（修复不能破坏主路径）。

跑法：
  python -X utf8 server/tests/test_probe_cli.py
  → 全过打印 PROBE_CLI_OK 并 exit 0
"""
import os
import subprocess
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
REAL_CH = Path(r"F:\小说\works\冷启动验收书\正文\第001章_三号床子趴窝第三天.md")

PROBES = ["clarity_org_probe.py", "style_probe.py", "clarity_probe.py"]


def run(script: str, *args: str):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(TOOLS / script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=ENV, cwd=str(TOOLS))


def main() -> int:
    print("== 探针脚本的 CLI 必须可诊断 ==")
    if not TOOLS.is_dir():
        print(f"  SKIP [工具目录不在：{TOOLS}]")
        print("PROBE_CLI_OK")
        return 0

    for name in PROBES:
        if not (TOOLS / name).is_file():
            print(f"  SKIP [{name} 不在]")
            continue

        # ① --help
        r = run(name, "--help")
        out = (r.stdout or "") + (r.stderr or "")
        check(f"{name} --help 返回 0", r.returncode == 0, f"rc={r.returncode}")
        check(f"{name} --help 输出 usage", "usage:" in out, out[:200])
        check(f"{name} --help 不抛 traceback",
              "Traceback" not in out and "FileNotFoundError" not in out,
              out[:250])

        # ② 无参数
        r = run(name)
        out = (r.stdout or "") + (r.stderr or "")
        check(f"{name} 无参数输出 usage", "usage:" in out, out[:200])
        check(f"{name} 无参数不抛 traceback", "Traceback" not in out, out[:250])

        # ③ 不存在的文件
        r = run(name, "definitely_not_here.md")
        out = (r.stdout or "") + (r.stderr or "")
        check(f"{name} 不存在文件返回非 0", r.returncode != 0, f"rc={r.returncode}")
        check(f"{name} 不存在文件说明原因",
              "不存在" in out or "not found" in out.lower(), out[:200])
        check(f"{name} 不存在文件不抛 traceback",
              "Traceback" not in out, out[:250])

        # ④ 真文件仍正常
        if REAL_CH.is_file():
            r = run(name, str(REAL_CH))
            out = (r.stdout or "") + (r.stderr or "")
            check(f"{name} 真文件输出表格内容",
                  "visible" in out.lower(), out[:250])
            check(f"{name} 真文件无 traceback",
                  "Traceback" not in out, out[:250])
        else:
            print(f"  SKIP [真书章节不在：{REAL_CH}]")

    # ⑤ **全仓 CLI 批量检查**（2026-11-29 加）。
    #
    # 上一轮只修了 2 个探针，这轮批量扫 75 个 CLI 脚本，发现还有
    # `clarity_probe.py` 同样的问题。**「修了一个」不等于「修了一类」**——
    # 必须批量扫才能确认没有遗漏。
    #
    # 判据：有 `__main__` 入口的 .py，`--help` 必须 rc=0 + 输出含 usage + 无 traceback。
    print("\n  --- 全仓 CLI --help 批量检查 ---")
    roots = [
        Path(r"F:\小说\platforms\_core\tools"),
        Path(r"F:\WorkBuddy AI\Novel Platform\novel-workbench\scripts"),
    ]
    bad = []
    scanned = 0
    for root in roots:
        if not root.is_dir():
            continue
        for f in sorted(root.glob("*.py")):
            if f.name.startswith("test_") or f.name.startswith("_"):
                continue
            try:
                src = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "__main__" not in src:
                continue
            scanned += 1
            try:
                r = subprocess.run(
                    [sys.executable, "-X", "utf8", str(f), "--help"],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", env=ENV, cwd=str(root), timeout=60)
            except subprocess.TimeoutExpired:
                bad.append((root.name, f.name, "TIMEOUT"))
                continue
            out = (r.stdout or "") + (r.stderr or "")
            if r.returncode != 0 or "usage" not in out.lower() or "Traceback" in out:
                bad.append((root.name, f.name,
                            f"rc={r.returncode} usage={'usage' in out.lower()} "
                            f"tb={'Traceback' in out}"))
    check(f"全仓 {scanned} 个 CLI 的 --help 都可用", not bad, str(bad[:4]))

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("PROBE_CLI_FAILED")
        return 1
    print("PROBE_CLI_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
