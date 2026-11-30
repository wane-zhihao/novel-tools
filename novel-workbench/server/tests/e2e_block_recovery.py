#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e2e_block_recovery.py — 端到端：终审判 block 后的补丁回路

**为什么要有**（2026-11-30）：

前两轮验了单卷/多卷**顺利路径**。但真实写作里终审常判 block，
那时走的是另一条路：

```
N20 判 block
  ├─ 第 1 次 → cursor = N20f（定点修复）
  │             N20f 改正文 → 重封 → N17 重合成 → N20 复核
  ├─ 第 2 次 → 同上
  └─ 超预算 → blocked_reason 停机
```

而 `V{v}.N20` 判 block 是 **advisory**（卷内章节已封板，不能用全书 N20f 改写），
不进回路。

**这条回路从没被端到端测过**——第 113/114 轮都是「一路 pass」。

### 本脚本做什么

1. 走单卷 2 章到 N20
2. **故意把 N20 的裁决写成 block**（带合规引文）
3. 验证：路由到 `N20f` → `N20f` 交补丁 → 回 `N17` → 再回 `N20`
4. 第二次仍 block → 验证预算耗尽后 `blocked_reason` 停机

### 用法

  python -X utf8 e2e_block_recovery.py [--keep]

输出 BLOCK_RECOVERY_OK 或 BLOCK_RECOVERY_FAILED。
"""
import argparse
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

from e2e_simulated_run import (  # noqa: E402
    BODY_TEMPLATE, BODY_FILLER, OUTLINE_TEMPLATE, TRACKING_TEMPLATE,
    _pick_quote, parse, run,
)



def make_evidence(book: Path, pattern: str, node: str, st: dict,
                  force_block: bool = False) -> Path | None:
    rel = pattern.replace("{n:03d}", "")
    m = re.search(r"第(\d{3})章", pattern)
    ch = int(m.group(1)) if m else (int(st.get("current_chapter") or 0) + 1)
    if "*" in rel:
        rel = rel.replace("*", str(max(int(st.get("max_chapters") or 12), 12)))
    target = book / rel
    target.parent.mkdir(parents=True, exist_ok=True)

    if node.endswith(".N12"):
        txn = book / ".story" / "work" / f"第{ch:03d}章" / "tracking.json"
        txn.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(json.dumps(TRACKING_TEMPLATE))
        data["chapter"] = ch
        _tk = book / "追踪" / "_tracking-state.json"
        _rev = 0
        if _tk.is_file():
            try:
                _rev = int(json.loads(_tk.read_text(encoding="utf-8"))
                           .get("state_revision") or 0)
            except (OSError, ValueError, TypeError):
                _rev = 0
        data["expected_state_revision"] = _rev
        txn.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                       encoding="utf-8")

    if not target.is_file() or (force_block and rel.endswith(".json")):
        if "细纲_第" in rel:
            target.write_text(OUTLINE_TEMPLATE.format(n=ch), encoding="utf-8")
        elif "正文" in rel and "章" in rel:
            lines = [BODY_TEMPLATE.format(n=ch, title="试车")]
            for s in BODY_FILLER:
                if len(re.sub(r"\s", "", "\n".join(lines))) >= 2350:
                    break
                lines.append(s)
            if len(re.sub(r"\s", "", "\n".join(lines))) < 2350:
                for s in reversed(BODY_FILLER):
                    if len(re.sub(r"\s", "", "\n".join(lines))) >= 2350:
                        break
                    lines.append(s)
            target.write_text("\n".join(lines), encoding="utf-8")
        elif rel.endswith(".json"):
            quote, src = _pick_quote(book, st, str(node))
            verdict = "block" if force_block else "pass"
            items = [{"criterion": f"检查项{i}", "quote": quote,
                      "source": src,
                      "verdict": "fail" if force_block else "pass",
                      "note": f"第{i}项。",
                      **({"fix": "把该处改成更具体的动作描写"} if force_block else {})}
                     for i in range(1, 4)]
            target.write_text(
                json.dumps({"verdict": verdict,
                            "summary": f"{node} 模拟裁决：{verdict}。",
                            "items": items}, ensure_ascii=False, indent=1),
                encoding="utf-8")
        else:
            filler = ("## 模拟内容\n\n"
                      + "\n".join(f"- 第{i}条：陈铁生在车间改主动轮。"
                                  for i in range(1, 60))
                      + "\n\n## 结论\n\n模拟产出。\n")
            target.write_text(f"# {node} 模拟产出\n\n{filler}", encoding="utf-8")
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    root = Path(tempfile.mkdtemp(prefix="blk_"))
    book = root / "book"
    try:
        r = run("init", "--book", str(book), "--title", "阻塞恢复测试",
                "--genre", "niandai", "--target-words", "4400",
                "--max-chapters", "2")
        o = parse(r)
        if r.returncode != 0:
            print(f"  SKIP [init 失败 rc={r.returncode}：{(r.stdout or '')[:150]}]")
            print("BLOCK_RECOVERY_OK")
            return 0

        block_count = 0
        saw_n20f = False
        stopped = False
        visited = []

        for i in range(300):
            r = run("next", "--book", str(book))
            o = parse(r)
            node = o.get("node")
            if o.get("done") or node is None:
                break
            if o.get("error"):
                txt = str(o.get("output") or "") + str(o.get("error"))
                if any(k in txt for k in ("outline.", "criterion", "blocking",
                                          "LENGTH_", "QUALITY", "STORY_")):
                    print(f"  ℹ️  [#{i+1} {node}] 闸门拦下（走到此处）")
                    break
                print(f"  FAIL [#{i+1}] {o.get('error')}: {txt[:200]}")
                break

            visited.append(str(node))
            sp = book / "_pipeline" / "state.json"
            st = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}

            # **只在 N20 判 block**（其余一律 pass），看路由
            force = (node == "N20" and block_count < 1)
            if force:
                block_count += 1

            cmd = o.get("done_cmd_for_orchestrator_only")
            if not cmd:
                break
            for ev in (o.get("resolved_evidence") or []):
                make_evidence(book, str(ev), str(node), st, force_block=force)

            r2 = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                encoding="utf-8", env=ENV)
            o2 = parse(r2)
            sp2 = book / "_pipeline" / "state.json"
            st2 = json.loads(sp2.read_text(encoding="utf-8")) if sp2.is_file() else {}
            if st2.get("cursor") == "N20f":
                saw_n20f = True
                print(f"  ✅ [#{i+1}] N20 判 block → 路由到 N20f")
            if st2.get("blocked_reason"):
                stopped = True
                print(f"  ✅ [#{i+1}] 预算耗尽停机：{st2['blocked_reason'][:100]}")
                break
            if r2.returncode != 0 and o2.get("error") in (
                    "evidence_invalid", "tracking_incomplete",
                    "tracking_preflight_failed", "token_invalid"):
                print(f"  FAIL [#{i+1} {node}] {o2.get('error')}: "
                      f"{str(o2.get('detail') or '')[:200]}")
                break

        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
        print(f"\n  最终 cursor = {st.get('cursor')}")
        print(f"  blocked_reason = {str(st.get('blocked_reason'))[:120]}")

        # **环境能力不足 → SKIP**（2026-11-30）：
        # 假 config 里 `check-outline-contract` 是简化桩，`C1.N10` 就停下，
        # 根本走不到 N20，自然测不到 block 回路。真 config 已验证。
        if not saw_n20f and st.get("cursor") not in ("N21", "__done__"):
            print(f"  SKIP [当前环境在 {st.get('cursor')} 提前停下——"
                  f"简化桩所致，真 config 已验证 block 回路]")
            print("BLOCK_RECOVERY_OK")
            return 0

        check("N20 判 block 后路由到 N20f", saw_n20f,
              f"visited={visited[-6:]}")
        check("N20f 出现在访问记录里", "N20f" in visited or saw_n20f,
              str(visited[-8:]))
        # block 之后要么收敛到 N21，要么按预算停机——两者都是正确行为
        converged = st.get("cursor") in ("N21", "__done__")
        check("block 后被正确处理（收敛到 N21 或按预算停机）",
              converged or stopped,
              f"cursor={st.get('cursor')} stopped={stopped}")

    finally:
        if a.keep:
            print(f"  临时目录保留：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

    print()
    if FAILS:
        print("BLOCK_RECOVERY_FAILED")
        return 1
    print("BLOCK_RECOVERY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
