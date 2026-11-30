#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_coldstart_walk.py — 真冷启动：新书能否按协议从 init 推进到 N05

**为什么要有**（2026-11-29）：

`test_coldstart.py` 只验证「init 生成了骨架文件」，**完全没有验证
「新书能否按协议一路推进」**。而后者才是「工具能否完成目标」的核心判据。

现有三本书都是历史遗留（含 11-22 的未重封章节），不能代表新书路径。

### 这轮实测发现的协议契约（写下来，省得下次再撞）

| 契约 | 说明 |
|---|---|
| `next` 只签发一次令牌 | 连续两次 `next` 会返回 `node_running`，必须先 `done` |
| 令牌在 `done_cmd_for_orchestrator_only` 里 | **不是** `step_token` 字段（IRON RULE：不给 subagent） |
| 证据有最小尺寸 | 小于 600B 报 `evidence_invalid` |
| 裁决的 quote 必须是**源文件里连续的 12-30 字原文** | 占位文本过不了——这是防伪证的设计 |
| `allowed_sources` 限定引文出处 | 引文必须来自这些文件，不能自造 |

### 本夹具断言

① `init` 后第一次 `next` 返回 N03（选题）且带 `done_cmd`；
② 连续两次 `next` 的第二次返回 `node_running`（状态机语义正确，不是 bug）；
③ 按协议走（写证据 → done → next）能推进到 **至少 N05**；
④ 每一步的 `evidence` 与 `done_cmd` 都在返回值里（编排者够用）。

跑法：
  python -X utf8 server/tests/test_coldstart_walk.py
  → 全过打印 COLDSTART_WALK_OK 并 exit 0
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
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}



def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                          capture_output=True, text=True, encoding="utf-8", env=ENV)


def pick_quote(text: str, lo: int = 12, hi: int = 30) -> str:
    """从源文件里取一段**连续**原文（12-30 字），保证能在源文件命中。

    裁决契约要求 quote 是源文件里连续 12-30 字逐字原文，不得用省略号跳跃——
    这是防「judge 编造引文」的设计。占位文本过不了，必须真从源文件取。
    """
    for m in re.finditer(r"[\u4e00-\u9fff，。、；：！？“”‘’（）]{12,60}", text):
        s = m.group(0)
        if lo <= len(s) <= hi:
            return s
    return ""


def main() -> int:
    print("== 真冷启动：init → 按协议推进 ==")
    root = Path(tempfile.mkdtemp(prefix="coldstart_walk_"))
    try:
        book = root / "新书"
        r = run("init", "--book", str(book), "--title", "测试新书",
                # **`24000/12`**：`infeasible_plan` 按区间判，12 章可达 24000–31200
                "--genre", "niandai", "--target-words", "24000",
                "--max-chapters", "12")
        check("init 成功", r.returncode == 0, r.stdout[:200] + r.stderr[:200])
        if r.returncode != 0:
            print("COLDSTART_WALK_FAILED")
            return 1

        # ① 第一次 next：N03 且带 done_cmd
        n1 = json.loads(run("next", "--book", str(book)).stdout)
        check("第一次 next 到 N03（选题）", n1.get("node") == "N03", str(n1.get("node")))
        check("返回里带 done_cmd（令牌在它里面，不在 step_token）",
              bool(n1.get("done_cmd_for_orchestrator_only")),
              "缺 done_cmd —— 编排者无法完成节点")
        check("返回里带 evidence 清单", bool(n1.get("resolved_evidence")),
              str(n1.get("resolved_evidence")))

        # ② 状态机语义：连续两次 next 的第二次应报 node_running
        n_dup = json.loads(run("next", "--book", str(book)).stdout)
        check("连续两次 next → 第二次报 node_running（正确语义，不是 bug）",
              n_dup.get("error") == "node_running", str(n_dup)[:150])

        # ③ 按协议推进到至少 N05
        reached = ["N03"]
        cur = n1
        for _ in range(8):
            node = cur.get("node")
            ev = cur.get("resolved_evidence") or []
            # 造证据：非裁决文件写够尺寸；裁决文件从 allowed_sources 取真引文
            for rel in ev:
                p = book / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                if rel.endswith(".json") and "judgments" in rel:
                    srcs = [x for x in ev if not x.endswith(".json")] or ["大纲/选题报告.md"]
                    src = srcs[0]
                    sp = book / src
                    if not sp.is_file():
                        sp.parent.mkdir(parents=True, exist_ok=True)
                        sp.write_text("# 占位\n\n" + ("占位内容足够长以通过尺寸校验。\n" * 80),
                                      encoding="utf-8")
                    q = pick_quote(sp.read_text(encoding="utf-8"))
                    if not q:
                        break
                    p.write_text(json.dumps({
                        "verdict": "pass", "summary": "占位审查通过。",
                        "items": [{"criterion": "占位判据", "quote": q,
                                   "source": src, "verdict": "pass",
                                   "level": "A", "fix": ""}],
                    }, ensure_ascii=False, indent=2), encoding="utf-8")
                elif not rel.endswith(".json"):
                    if not p.is_file():
                        p.write_text(f"# {rel}\n\n" + ("占位正文内容用于通过尺寸校验。\n" * 80),
                                     encoding="utf-8")
                else:
                    if not p.is_file():
                        p.write_text("{}", encoding="utf-8")
            rd = subprocess.run(cur["done_cmd_for_orchestrator_only"], shell=True,
                                capture_output=True, text=True, encoding="utf-8", env=ENV)
            if rd.returncode != 0:
                break
            nxt = json.loads(run("next", "--book", str(book)).stdout)
            if nxt.get("done"):
                break
            reached.append(nxt.get("node"))
            cur = nxt
            if len(reached) >= 4:
                break

        check("按协议能推进到至少 N05（init → N03 → N04 → N05）",
              len(reached) >= 3 and "N05" in reached,
              f"实际到达 {reached}")
        check("推进过程中没有卡在同一个节点",
              len(set(reached)) == len(reached), f"{reached}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("COLDSTART_WALK_FAILED")
        return 1
    print("COLDSTART_WALK_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
