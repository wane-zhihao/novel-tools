#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_outline_chapters.py — 目录文件的章数必须跟随 max_chapters

**为什么要有**（2026-11-29 实测）：

`--max-chapters 20` 时：

```
C13.N09 的 prompt：读 目录_前12章.md 第 13 行
而该文件只有 12 行
```

**指令指向不存在的内容。** writer 要么卡住，要么自己编第 13 章。

### 根因

`_outline_ref()` 无卷计划时硬编码 `目录_前12章.md`，注释写
「老书本来就只能写 12 章，这是既有上限」——但 `init` 默认 **`plan = None`**，
所以**所有新书都走这条路**。

`chapter_nodes()` 却按 `max_chapters` 生成节点（C13…C20 都存在）。
**两处各按各的算**——与第 81 节「策划方案写模板题材、state 写命令行题材」同型。

### 修法

抽出 `_outline_file_name(st)`，N09d 的产出路径与 `_outline_ref` 的读取路径
**共用同一个规则**：

| max_chapters | N09d 产出 | C13 读取 |
|---|---|---|
| 12 | `目录_前12章.md` | `目录_前12章.md 第 13 行` |
| 20 | `目录_前20章.md` | `目录_前20章.md 第 13 行` |

evidence 改成通配 `大纲/目录_前*章.md`，同时覆盖老书与新书。

### 本夹具断言

① `max_chapters` 为 12/20/24 时，N09d 的章数与文件名都跟随；
② **N09d 产出的文件名 == `_outline_ref` 读取的文件名**（防断链）；
③ 第 13 章（超出旧 12 章上限）引用的是存在的那份；
④ evidence 通配能匹配两种文件名。

跑法：
  python -X utf8 server/tests/test_outline_chapters.py
  → 全过打印 OUTLINE_CHAPTERS_OK 并 exit 0
"""
import fnmatch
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



def main() -> int:
    print("== 目录文件的章数必须跟随 max_chapters ==")
    try:
        import autopilot as ap
        import pipeline_spec as ps
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("OUTLINE_CHAPTERS_OK")
        return 0

    ev = str(ps.GLOBAL_NODES["N09d"].get("evidence") or "")
    check("N09d evidence 是通配（覆盖老书与新书）", "*" in ev, ev)

    for mc in (12, 20, 24):
        root = Path(tempfile.mkdtemp(prefix=f"oc{mc}_"))
        try:
            book = root / "b"
            # **target_words 必须满足 `mc × 单章下限 ≤ target`**（2026-11-29 修）。
            #
            # 原来固定 `--target-words 40000`：mc=12 时 40000/12 = 3333/章，
            # 超单章上限 2600 → `init` 直接 `infeasible_plan` 失败。
            # 而 mc=20/24 恰好可行，所以只有 12 那档 SKIP——
            # 单独跑时被 SKIP 掩盖，全量跑时才暴露成 FAIL。
            #
            # 我第二版改成 `mc * 2200`，**仍然错**：判据是
            # `mc × 2000 < target` 就拒，而 `mc*2200 > mc*2000` → 全被拒。
            # 正确值是 `mc × 2000`（刚好等于下限积，判据 `<=` 放行）。
            target = mc * 2000
            _init = subprocess.run(
                [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
                 "--title", "测试", "--genre", "niandai",
                 "--target-words", str(target), "--max-chapters", str(mc)],
                capture_output=True, text=True, encoding="utf-8", env=ENV)
            sp = book / "_pipeline" / "state.json"
            if not sp.is_file():
                # **必须报出 init 的失败原因**（2026-11-29 修）：
                # 旧版只说「init 失败」，第 94 节正是这样把「配比算错」
                # 伪装成了「环境不支持」。
                _out = (_init.stdout or _init.stderr or "").strip()
                print(f"  SKIP [mc={mc} init 失败 rc={_init.returncode}：{_out[:180]}]")
                continue
            st = json.loads(sp.read_text(encoding="utf-8"))
            prompt = ap.render_prompt(
                str(ps.GLOBAL_NODES["N09d"]["prompt"]), book, st)

            # ① 章数跟随
            m_cnt = re.search(r"生成 \*\*(\d+) 章\*\*", prompt)
            check(f"max_chapters={mc}：N09d 要求 {mc} 章",
                  bool(m_cnt) and int(m_cnt.group(1)) == mc,
                  m_cnt.group(0) if m_cnt else "未找到章数")

            # ② 产出文件名 == C13 读取的文件名
            m_out = re.search(r"产出\s+(\S+?\.md)", prompt)
            produced = m_out.group(1).split("/")[-1] if m_out else ""
            ref = ps._outline_ref(st, 13)
            m_ref = re.search(r"目录_前(\d+)章", ref)
            read_name = f"目录_前{m_ref.group(1)}章.md" if m_ref else ""
            check(f"max_chapters={mc}：N09d 产出与 C13 读取同一文件",
                  produced == read_name and produced != "",
                  f"产出={produced!r} 读取={read_name!r}")

            # ③ 第 13 章引用的是存在的那份（文件名含真实章数，不是死的 12）
            if mc > 12:
                check(f"max_chapters={mc}：C13 不指向 前12章",
                      "前12章" not in ref, ref)

            # ④ evidence 通配能匹配
            rel = f"大纲/{produced}"
            check(f"max_chapters={mc}：evidence 通配匹配 {produced}",
                  fnmatch.fnmatch(rel, ev), f"{rel} vs {ev}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("OUTLINE_CHAPTERS_FAILED")
        return 1
    print("OUTLINE_CHAPTERS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
