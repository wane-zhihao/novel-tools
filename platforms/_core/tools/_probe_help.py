"""批量检查所有 CLI 脚本的 --help。"""
import os
import pathlib
import subprocess
import sys

ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
ROOTS = [
    pathlib.Path(r"F:\小说\platforms\_core\tools"),
    pathlib.Path(r"F:\WorkBuddy AI\Novel Platform\novel-workbench\scripts"),
]

rows = []
for root in ROOTS:
    if not root.is_dir():
        continue
    for f in sorted(root.glob("*.py")):
        if f.name.startswith("test_") or f.name.startswith("_"):
            continue
        src = f.read_text(encoding="utf-8", errors="replace")
        # 只测有 CLI 入口的
        if "__main__" not in src:
            continue
        try:
            r = subprocess.run(
                [sys.executable, "-X", "utf8", str(f), "--help"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", env=ENV, cwd=str(root), timeout=60)
        except subprocess.TimeoutExpired:
            rows.append((root.name, f.name, "TIMEOUT", ""))
            continue
        out = (r.stdout or "") + (r.stderr or "")
        has_usage = "usage" in out.lower()
        tb = "Traceback" in out
        status = "OK" if (r.returncode == 0 and has_usage and not tb) else "BAD"
        rows.append((root.name, f.name, status,
                     f"rc={r.returncode} usage={has_usage} tb={tb}"))

print(f"{'目录':<14} {'脚本':<34} {'状态':<6} 详情")
bad = []
for d, n, s, det in rows:
    if s != "OK":
        bad.append((d, n, s, det))
    print(f"{d:<14} {n:<34} {s:<6} {det}")

print()
print(f"共 {len(rows)} 个 CLI 脚本，有问题 {len(bad)} 个")
if bad:
    print("\n有问题的：")
    for d, n, s, det in bad:
        print(f"  {d}/{n}: {s} {det}")
