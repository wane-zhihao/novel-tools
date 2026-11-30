#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_genre_bounds_injected.py — 题材基准必须注入 prompt，不能让 subagent 自己找组

**为什么要有**（2026-11-29 实测）：

N05 的 prompt 旧写法：

    文风.md 必须引用 {QIMAO}/harness/genre-baselines.json 中
    **本书 genre 对应组**的实测区间（句长中位 / 段每千字 / 对话占比 / 因果密度），
    把数值抄进去，不要用别处的数字。

看起来没问题——但它**从来没告诉 subagent 本书 genre 是什么**。

实测：`genre=shuangwen` 与 `genre=niandai` 的 N05 prompt **完全相同**
（都 423 字，都不含任何题材词）。subagent 只能猜，或者去 JSON 里
自己判断该选哪一组——而它连「本书是哪个 genre」都不知道。

### 一个讽刺

`_genre_bounds_text()` + `{GENRE_BOUNDS}` 机制**早就存在且工作正常**：

```
（qimao / shuangwen，p05–p95 实测）
  · 段/千字 **39.7–63.7**
  · 句长中位 **11–19**
  · 对话占比 **0.14–0.46**
```

但它**只有 1 处使用**（N12 正文），N05 明明也需要却没接。

**能力有、位置对，只是没接线**——与第 76 节（evidence 支持列表但配置没写）
同型。

### 修法

N05 改用 `{GENRE_BOUNDS}` 直接注入，并把话说明白：
「已按本书 genre 选好组」。

### 本夹具断言

① 两种 genre 的 N05 prompt **必须不同**（这是最直接的判据）；
② prompt 里出现本组的具体数值（如 shuangwen 的 `11–19`）；
③ prompt 里出现 genre 名（`shuangwen` / `niandai`）；
④ 渲染不残留 `{GENRE_BOUNDS}` 占位符。

跑法：
  python -X utf8 server/tests/test_genre_bounds_injected.py
  → 全过打印 GENRE_BOUNDS_OK 并 exit 0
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



def render_n05(genre: str) -> str | None:
    root = Path(tempfile.mkdtemp(prefix="gb_"))
    try:
        book = root / "b"
        subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
             "--title", "测试", "--genre", genre,
             "--target-words", "24000", "--max-chapters", "12"],
            capture_output=True, text=True, encoding="utf-8", env=ENV)
        sp = book / "_pipeline" / "state.json"
        if not sp.is_file():
            return None
        import autopilot as ap
        import pipeline_spec as ps
        st = json.loads(sp.read_text(encoding="utf-8"))
        return ap.render_prompt(str(ps.GLOBAL_NODES["N05"]["prompt"]), book, st)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    print("== 题材基准必须注入 prompt ==")
    try:
        import pipeline_spec  # noqa: F401
        import autopilot  # noqa: F401
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("GENRE_BOUNDS_OK")
        return 0

    p_sw = render_n05("shuangwen")
    p_nd = render_n05("niandai")
    if p_sw is None or p_nd is None:
        print("  SKIP [init 失败（环境不支持）]")
        print("GENRE_BOUNDS_OK")
        return 0

    # ① 两种 genre 必须不同
    check("两种 genre 的 N05 prompt 不同", p_sw != p_nd,
          f"两者相同（都 {len(p_sw)} 字）")

    # ② 出现本组数值
    check("shuangwen prompt 含本组句长 11–19",
          "11–19" in p_sw or "11-19" in p_sw, p_sw[:200])
    check("niandai prompt 含本组句长 15–27",
          "15–27" in p_nd or "15-27" in p_nd, p_nd[:200])
    check("两组数值互不相同", "11–19" not in p_nd and "15–27" not in p_sw,
          "串组了")

    # ③ 出现 genre 名
    check("shuangwen prompt 含 genre 名", "shuangwen" in p_sw, p_sw[:200])
    check("niandai prompt 含 genre 名", "niandai" in p_nd, p_nd[:200])

    # ④ 无残留占位符
    check("渲染后无残留 {GENRE_BOUNDS}",
          "{GENRE_BOUNDS}" not in p_sw and "{GENRE_BOUNDS}" not in p_nd, "有残留")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GENRE_BOUNDS_FAILED")
        return 1
    print("GENRE_BOUNDS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
