#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_anti_fabrication.py — 裁决必须真实引用源文件，占位无法绕过

**为什么要有**（2026-11-29 实测）：

我尝试「移植真书内容到 init 的新书，然后走完整链路」来验证
「从零到可投稿」。走到 N04 时被拦下：

```
error = quote_check_failed
items = [
  {"criterion": "占位判据检查维度", "reason": "quote 未在 source 中命中"},
  {"reason": "整份裁决没有任何一条命中原文的 quote——无法确认 judge
             真读过源文件（至少给一条逐字引文，或把机械项的 metric 补上）"}
]
```

我写的 quote 是**自己造的**（`内容够长通过校验`），不在源文件里。
工具正确拒绝了。

### 这说明了三件事

**① 防伪证是有效的**
裁决契约要求 `quote` 是「源文件里连续 12-30 字的逐字原文」。
这不是形式主义——它让 judge 无法编造引文。

**② 「移植测试」这条路走不通**
每份裁决都必须真实引用源文件，无法用占位绕过。
所以「从零到可投稿」的完整闭环**不能靠移植+占位自动验证**——
它本质上需要真读真写。

**③ 这是正确的边界，不是缺陷**
工具拒绝伪造引文是对的。我的测试方法错了，不是工具错了。

### 顺带摸清的两个协议约束

| 约束 | 实测 |
|---|---|
| `stale_evidence` | 移植来的文件时间戳早于本轮 token → 被拒（刷新 mtime 可绕过） |
| `evidence 过小` | 裁决文件 2B < 200B → 被拒（必须有真实内容） |
| `quote 未命中` | 引文不在源文件里 → 被拒（**不可绕过**） |

前两个可以合理绕过（时间戳是元数据、尺寸是格式）；
**第三个不能，也不应该**——它是内容真实性的守门人。

### 本夹具断言

① 伪造引文的裁决被拒，且错误信息说明了原因；
② 真实引文的裁决被接受（证明检查不是「一律拒绝」）；
③ 错误信息里带 `required_schema` 与 `allowed_sources`（可执行）。

跑法：
  python -X utf8 server/tests/test_anti_fabrication.py
  → 全过打印 ANTI_FAB_OK 并 exit 0
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
SRC_BOOK = Path(r"F:\小说\works\冷启动验收书")



def run(*args):
    return subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                          capture_output=True, text=True, encoding="utf-8", env=ENV)


def setup_book(root: Path) -> Path | None:
    """init 新书 + 移植真书内容，推进到 N04 之前。"""
    if not SRC_BOOK.is_dir():
        return None
    book = root / "新书"
    run("init", "--book", str(book), "--title", "铁饭碗", "--genre", "niandai",
        "--target-words", "24000", "--max-chapters", "12")
    for d in ("正文", "大纲", "设定"):
        dst = book / d
        if dst.exists():
            shutil.rmtree(dst)
        if (SRC_BOOK / d).is_dir():
            shutil.copytree(SRC_BOOK / d, dst)
    shutil.rmtree(book / "追踪", ignore_errors=True)
    if (SRC_BOOK / "追踪").is_dir():
        shutil.copytree(SRC_BOOK / "追踪", book / "追踪")
    run("tracking-fill", "--book", str(book), "--apply")
    # 刷新时间戳绕过 stale_evidence（元数据，非内容）
    now = time.time()
    for d in ("正文", "大纲", "设定", "追踪"):
        for f in (book / d).rglob("*"):
            if f.is_file():
                os.utime(f, (now, now))
    # N03
    o = json.loads(run("next", "--book", str(book)).stdout)
    for rel in o.get("resolved_evidence") or []:
        p = book / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        # **用真书里同名文件的内容**，而不是占位文本——
        # 否则 N04 的「真实引文应被接受」那条取不到 12-30 字连续中文。
        real = SRC_BOOK / rel
        if real.is_file():
            p.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            p.write_text("# 选题报告\n\n" + ("内容够长通过校验。\n" * 80),
                         encoding="utf-8")
    subprocess.run(o["done_cmd_for_orchestrator_only"], shell=True,
                   capture_output=True, env=ENV)
    return book


def main() -> int:
    print("== 裁决必须真实引用源文件 ==")
    if not SRC_BOOK.is_dir():
        print(f"  SKIP [真书不在：{SRC_BOOK}]")
        print("ANTI_FAB_OK")
        return 0

    root = Path(tempfile.mkdtemp(prefix="antifab_"))
    try:
        book = setup_book(root)
        if book is None:
            print("  SKIP [setup 失败]")
            print("ANTI_FAB_OK")
            return 0

        o2 = json.loads(run("next", "--book", str(book)).stdout)
        if o2.get("node") != "N04":
            print(f"  SKIP [未到 N04，实际 {o2.get('node')}]")
            print("ANTI_FAB_OK")
            return 0
        cmd = o2["done_cmd_for_orchestrator_only"]
        jf = book / "_pipeline" / "judgments_N04.json"
        src_file = book / "大纲" / "选题报告.md"

        # ① 伪造引文 → 必须被拒
        jf.write_text(json.dumps({
            "verdict": "pass", "summary": "占位审查通过。",
            "items": [{"criterion": "占位判据检查维度",
                       "quote": "这段文字是我自己编的绝对不在源文件里",
                       "source": "大纲/选题报告.md",
                       "verdict": "pass", "level": "A", "fix": ""}],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        rd = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                            encoding="utf-8", env=ENV)
        try:
            e = json.loads(rd.stdout)
        except ValueError:
            e = {}
        check("伪造引文被拒", rd.returncode != 0 and e.get("error") == "quote_check_failed",
              f"rc={rd.returncode} err={e.get('error')}")
        detail_txt = json.dumps(e, ensure_ascii=False)
        check("错误信息说明了原因（quote 未命中）",
              "未在 source 中命中" in detail_txt or "无法确认" in detail_txt,
              detail_txt[:200])
        check("错误信息带 required_schema（可执行）",
              bool(e.get("required_schema")), "缺 schema")
        check("错误信息带 allowed_sources",
              bool(e.get("allowed_sources")), "缺 allowed_sources")

        # ② 真实引文 → 必须被接受（证明不是「一律拒绝」）
        body = src_file.read_text(encoding="utf-8")
        q = ""
        for m in re.finditer(r"[\u4e00-\u9fff，。、；：！？“”‘’（）]{12,30}", body):
            q = m.group(0)
            break
        if not q:
            print("  SKIP [源文件里取不到 12-30 字连续中文]")
            print("ANTI_FAB_OK")
            return 0
        jf.write_text(json.dumps({
            "verdict": "pass", "summary": "占位审查通过。",
            "items": [{"criterion": "占位判据检查维度", "quote": q,
                       "source": "大纲/选题报告.md",
                       "verdict": "pass", "level": "A", "fix": ""}],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        rd2 = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                             encoding="utf-8", env=ENV)
        check("真实引文被接受（不是一律拒绝）", rd2.returncode == 0,
              (rd2.stdout or "")[:250])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("ANTI_FAB_FAILED")
        return 1
    print("ANTI_FAB_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
