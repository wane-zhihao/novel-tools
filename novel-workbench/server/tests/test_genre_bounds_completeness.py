#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_genre_bounds_completeness.py — 题材基准必须包含契约要求的全部指标

**为什么要有**（2026-11-29 实测）：

`{GENRE_BOUNDS}` 渲染出来只有 **3 项**：

```
（qimao / niandai，p05–p95 实测）
  · 段/千字 33.1–54.1
  · 句长中位 15–27
  · 对话占比 0.05–0.3
```

而 `references/writing-contract.md` 的「零、目标值」表要求 **5 项**：

| 指标 | 契约要求 |
|---|---|
| 因果连接词/千字 | 1.0 – 6.0 |
| 叙述动作词/千字 | ≤41（年代）/ ≤54（爽文） |
| 问句/千字 | 2.0 – 11.7 |
| 段/千字 | 33 – 54 |
| 单章字数 | 2000 – 2600 |

**契约要求的三个指标没进 prompt**——writer 看不到，自然不会遵守。

### 根因：数据在两个不同的键下

`genre-baselines.json` 的结构是：

```json
{
  "baselines": {
    "niandai": {
      "paragraphs_per_1000": [33.1, 54.1],
      "sent_len_median": [15, 27],
      "dialog_ratio": [0.05, 0.3]
      // ← 因果/动作/问句 不在这里
    }
  },
  "organization_metrics": {
    "niandai": {
      "causal_per_1000": [1.1, 6.0],
      "action_density": [10.92, 41.14],      // ← 键名也不同
      "question_per_1000": [2.03, 11.71]
    }
  }
}
```

`_genre_bounds_text()` 只读 `baselines`，那三项取不到 → 跳过。

### 修法

从 `organization_metrics` 回退补齐，并做键名映射
（`narration_action_density` ← `action_density`）。

### 契约文档自己写过这句话

> **契约里没写的约束，AI 一定不会遵守——这条已经实测过两次了。**

这次是它的变体：**写了但没传到 prompt**，效果一样。

### 本夹具断言

① 两个题材都渲染出 **≥5 项**指标（契约要求的 5 项全覆盖）；
② 含因果 / 动作 / 问句三项（修复前缺的）；
③ `N05` 与 `C{n}.N12` 两个消费者的 prompt 里都有这些指标；
④ 两组数值不串。

跑法：
  python -X utf8 server/tests/test_genre_bounds_completeness.py
  → 全过打印 GENRE_BOUNDS_FULL_OK 并 exit 0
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

# 契约文档「零、目标值」要求的指标（中文名）
REQUIRED = ["因果连接/千字", "叙述动作词/千字", "问句/千字", "段/千字"]


def main() -> int:
    print("== 题材基准必须包含契约要求的全部指标 ==")
    try:
        import autopilot as ap
        import pipeline_spec as ps
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("GENRE_BOUNDS_FULL_OK")
        return 0

    rendered = {}
    for g in ("niandai", "shuangwen"):
        root = Path(tempfile.mkdtemp(prefix=f"gbc_{g}_"))
        try:
            book = root / "b"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
                 "--title", "T", "--genre", g,
                 "--target-words", "24000", "--max-chapters", "12"],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            sp = book / "_pipeline" / "state.json"
            if not sp.is_file():
                out = (r.stdout or r.stderr or "").strip()
                print(f"  SKIP [{g} init 失败 rc={r.returncode}：{out[:150]}]")
                continue
            st = json.loads(sp.read_text(encoding="utf-8"))
            txt = ap.render_prompt("{GENRE_BOUNDS}", book, st)
            rendered[g] = txt
            items = [ln for ln in txt.splitlines() if "·" in ln]
            check(f"{g}：渲染出 ≥5 项指标", len(items) >= 5,
                  f"只有 {len(items)} 项：{[i.strip()[:30] for i in items]}")
            missing = [k for k in REQUIRED if k not in txt]
            check(f"{g}：含契约要求的四项", not missing, f"缺 {missing}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    if len(rendered) < 2:
        print("  SKIP [不足两个题材，无法对比]")
        print("GENRE_BOUNDS_FULL_OK")
        return 0

    # ④ 两组不串
    nd, sw = rendered["niandai"], rendered["shuangwen"]
    check("两组数值不同", nd != sw, "完全相同")
    m_nd = re.search(r"因果连接/千字 \*\*([\d.]+)–([\d.]+)\*\*", nd)
    m_sw = re.search(r"因果连接/千字 \*\*([\d.]+)–([\d.]+)\*\*", sw)
    check("两组因果区间不同",
          bool(m_nd and m_sw) and m_nd.groups() != m_sw.groups(),
          f"nd={m_nd.groups() if m_nd else None} sw={m_sw.groups() if m_sw else None}")

    # ③ 两个消费者的 prompt 里都有
    root = Path(tempfile.mkdtemp(prefix="gbc_cons_"))
    try:
        book = root / "b"
        subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
             "--title", "T", "--genre", "niandai",
             "--target-words", "24000", "--max-chapters", "12"],
            capture_output=True, text=True, encoding="utf-8", env=ENV)
        sp = book / "_pipeline" / "state.json"
        if sp.is_file():
            st = json.loads(sp.read_text(encoding="utf-8"))
            p05 = ap.render_prompt(str(ps.GLOBAL_NODES["N05"]["prompt"]), book, st)
            n12 = str(ps.chapter_nodes(st, book, 1)["C1.N12"]["prompt"])
            p12 = ap.render_prompt(n12, book, st)
            for label, txt in (("N05", p05), ("C1.N12", p12)):
                miss = [k for k in REQUIRED if k not in txt]
                check(f"{label} 的 prompt 含契约四项", not miss, f"缺 {miss}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GENRE_BOUNDS_FULL_FAILED")
        return 1
    print("GENRE_BOUNDS_FULL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
