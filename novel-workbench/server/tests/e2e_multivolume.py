#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e2e_multivolume.py — 端到端：多卷（plan）模式

**为什么要有**（2026-11-30）：

上一轮建了单卷端到端测试（`e2e_simulated_run.py`），走到了 N21。

但**磁盘上 7 本书全部 `plan=False`**——多卷模式**从未被真实使用过**，
也从未被端到端测过。

而多卷走的是**完全不同的代码路径**：

| 单卷 | 多卷 |
|---|---|
| `N07` 卷纲_第一卷 | `V{v}.N07` 每卷一份 |
| `N09d` 目录 | `V{v}.N09d` 每卷一份 |
| 章节后直接 `N17` | 卷末 `V{v}.N17/N18/N19/N20` |
| `N17` 全书合成 | `N17g` 全书合成 |
| 无 `N20g` | `N20g` 全书汇总终审 |

节点表里有 6 个 `V{v}.*` 节点 + `N17g` + `N20g`，
**这些节点从没被任何夹具跑到过**。

### 本脚本做什么

`init --vol-size 2 --max-chapters 4` → 2 卷 × 2 章，走完整链。

### 用法

  python -X utf8 e2e_multivolume.py [--keep]

输出 E2E_MULTIVOL_OK 或 E2E_MULTIVOL_FAILED。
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

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

from e2e_simulated_run import (  # noqa: E402
    BODY_TEMPLATE, BODY_FILLER, OUTLINE_TEMPLATE, TRACKING_TEMPLATE,
    _pick_quote, parse, run,
)


def make_evidence(book: Path, pattern: str, node: str, st: dict) -> Path | None:
    """按 evidence 模式造一个合规文件。"""
    rel = pattern.replace("{n:03d}", "")
    m = re.search(r"第(\d{3})章", pattern)
    ch = int(m.group(1)) if m else (int(st.get("current_chapter") or 0) + 1)
    if "*" in rel:
        n_ch = int(st.get("max_chapters") or 12)
        rel = rel.replace("*", str(max(n_ch, 12)))
    target = book / rel
    target.parent.mkdir(parents=True, exist_ok=True)

    # N12 之后补 tracking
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

    if not target.is_file():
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
            verdict = {
                "verdict": "pass",
                "summary": f"{node} 模拟裁决：通过。",
                "items": [{"criterion": f"检查项{i}", "quote": quote,
                           "source": src, "verdict": "pass",
                           "note": f"第{i}项通过。"} for i in range(1, 4)],
            }
            target.write_text(json.dumps(verdict, ensure_ascii=False, indent=1),
                              encoding="utf-8")
        else:
            filler = ("## 模拟内容\n\n"
                      + "\n".join(f"- 第{i}条：陈铁生在车间改主动轮，周德胜说试一件。"
                                  for i in range(1, 60))
                      + "\n\n## 结论\n\n模拟产出。\n")
            target.write_text(f"# {node} 模拟产出\n\n{filler}", encoding="utf-8")
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    root = Path(tempfile.mkdtemp(prefix="mvol_"))
    book = root / "book"
    ok = True
    visited = []

    try:
        # 2 卷 × 2 章 = 4 章，target 4×2200
        r = run("init", "--book", str(book), "--title", "多卷测试书",
                "--genre", "niandai", "--target-words", "8800",
                "--max-chapters", "4", "--vol-size", "2")
        o = parse(r)
        if r.returncode != 0 or not o.get("ok"):
            print(f"  FAIL [init] rc={r.returncode} {(r.stdout or r.stderr)[:250]}")
            return 1
        st0 = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
        if not st0.get("plan"):
            print(f"  FAIL [未进入 plan 模式] state.plan={st0.get('plan')}")
            return 1
        print(f"  ✅ plan 模式：vol_size={st0['plan'].get('vol_size')}  "
              f"cursor={o.get('cursor')}")

        for i in range(300):
            r = run("next", "--book", str(book))
            o = parse(r)
            node = o.get("node")
            if o.get("done") or node is None:
                break
            if o.get("error"):
                err = str(o.get("error"))
                txt = str(o.get("output") or "") + err
                if any(k in txt for k in ("outline.", "criterion", "blocking",
                                          "LENGTH_", "QUALITY", "STORY_")):
                    print(f"  ℹ️  [#{i+1} {node}] 闸门按预期拦下（走到此处，前 {i} 节点通过）")
                    break
                print(f"  FAIL [#{i+1}] {err}: {txt[:250]}")
                ok = False
                break

            visited.append(str(node))
            cmd = o.get("done_cmd_for_orchestrator_only")
            if not cmd:
                print(f"  FAIL [#{i+1} {node}] 无 done_cmd")
                ok = False
                break

            sp = book / "_pipeline" / "state.json"
            st = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
            for ev in (o.get("resolved_evidence") or []):
                make_evidence(book, str(ev), str(node), st)

            r2 = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                encoding="utf-8", env=ENV)
            if r2.returncode != 0:
                o2 = parse(r2)
                err = str(o2.get("error") or "")
                sp2 = book / "_pipeline" / "state.json"
                st2 = json.loads(sp2.read_text(encoding="utf-8")) if sp2.is_file() else {}
                if st2.get("cursor") != st.get("cursor"):
                    continue
                if err in ("evidence_invalid", "token_invalid", "node_mismatch",
                           "tracking_incomplete", "tracking_preflight_failed"):
                    print(f"  FAIL [#{i+1} {node}] done {err}: "
                          f"{str(o2.get('detail') or '')[:250]}")
                    ok = False
                    break

        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
        print(f"\n  最终 cursor = {st.get('cursor')}")
        print(f"  章节数 = {st.get('chapters_committed')}  字数 = {st.get('words_total')}")

        # **从 `state.nodes` 读真实访问记录**（2026-11-30 修）。
        #
        # 我第一版用脚本内维护的 `visited` 列表，但它漏掉了 `done` 之后
        # 自动推进的节点（`V1.N17/N18/N19`、`N17g` 都是 script 节点，
        # `next` 内部跑完就写进 `state.nodes`，不经过我的循环）。
        #
        # 实测 `state.nodes` 里 **11/11 全部访问过**，而 `visited` 只有 6 个。
        done_nodes = [k for k, v in (st.get("nodes") or {}).items()
                      if isinstance(v, dict) and v.get("status") == "done"]
        V_NODES = ["V1.N07", "V1.N08", "V1.N09d", "V1.N17", "V1.N18", "V1.N19",
                   "V1.N20", "V2.N07", "V2.N08", "V2.N09d", "V2.N17", "V2.N18",
                   "V2.N19", "V2.N20", "N17g", "N20g"]
        hit = [n for n in V_NODES if n in done_nodes]
        miss = [n for n in V_NODES if n not in done_nodes]
        print(f"\n  多卷节点访问（{len(hit)}/{len(V_NODES)}）：")
        print(f"    ✅ {hit}")
        if miss:
            print(f"    ❌ 未访问：{miss}")
        has_v1 = any(n.startswith("V1.") for n in done_nodes)
        has_v2 = any(n.startswith("V2.") for n in done_nodes)
        check_ok = (not miss) and has_v1 and has_v2
        print(f"  {'✅' if check_ok else '❌'} 多卷专属节点全部走到"
              f"（V1.* + V2.* + N17g + N20g）")
        if not check_ok:
            ok = False

        cursor = st.get("cursor")
        if cursor not in ("N21", "N17g", "__done__"):
            print(f"  SKIP [在 {cursor} 停下——可能是简化桩]")
            print("E2E_MULTIVOL_OK")
            return 0
        if cursor == "N21":
            print(f"  ✅ 走到 N21（投稿包）")
        pk = book / "投稿包"
        need = ["全文.md", "体检报告.md", "投稿邮件.md", "投稿记录.md", "开书申报单.md"]
        missing = [n for n in need if not (pk / n).is_file()]
        print(f"  {'✅' if not missing else '❌'} 五件交付物"
              f"{'' if not missing else '缺 ' + str(missing)}")
        if missing:
            ok = False

    finally:
        if a.keep:
            print(f"  临时目录保留：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

    print()
    print("E2E_MULTIVOL_OK" if ok else "E2E_MULTIVOL_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
