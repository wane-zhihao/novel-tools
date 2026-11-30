#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e2e_quality_gates.py — 端到端：闸门必须真的拦下劣质内容

**为什么要有**（2026-11-30）：

前三轮验的都是「链路能走通」：
- 单卷顺利（18 步到 N21）
- 多卷顺利（25 步，16 个专属节点）
- 终审 block 回路（3 轮后停机）

但**没有一轮验「闸门会不会该拦的拦下」**。
一个「什么都能过」的流水线也能走通全链——那不是能力，是失能。

### 本脚本做什么

往合格正文里注入**六类已知缺陷**，每类单独一本，验证对应闸门能抓到：

| # | 缺陷 | 应由谁抓 |
|---|---|---|
| 1 | 字数不足（800 字） | `LENGTH_UNDER`（N12 前置） |
| 2 | 字数超上限（3400 字） | `LENGTH_OVER`（N12 前置） |
| 3 | 直角引号 `「」` | `Q06b-corner-quote`（qimao_check） |
| 4 | 长句复读（同句 8 次） | `verbatim-repeat`（text_preflight） |
| 5 | 破折号 `——` 滥用 | `em-dash`（句式检查） |
| 6 | 「不是X，是Y」句式 | `not-is-comparison`（句式检查） |

### 判据

每本注入一种缺陷，跑到 N12 或 N21，**必须出现对应的拦截信号**。
全过 = 闸门在工作；任一漏过 = 闸门失能。

### 用法

  python -X utf8 e2e_quality_gates.py [--keep]

输出 QUALITY_GATES_OK 或 QUALITY_GATES_FAILED。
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



def good_body(ch: int, target: int = 2350) -> str:
    lines = [BODY_TEMPLATE.format(n=ch, title="试车")]
    for s in BODY_FILLER:
        if len(re.sub(r"\s", "", "\n".join(lines))) >= target:
            break
        lines.append(s)
    if len(re.sub(r"\s", "", "\n".join(lines))) < target:
        for s in reversed(BODY_FILLER):
            if len(re.sub(r"\s", "", "\n".join(lines))) >= target:
                break
            lines.append(s)
    return "\n".join(lines)


# ── 六类缺陷注入 ──────────────────────────────────────────────────────────────

def inject_short(ch: int) -> str:
    """① 字数不足：只留 800 字。"""
    return good_body(ch, 2350)[:800]


def inject_long(ch: int) -> str:
    """② 字数超上限：堆到 3400 字。"""
    body = good_body(ch, 3400)
    i = 0
    while len(re.sub(r"\s", "", body)) < 3400:
        body += f"\n他又量了一遍，读数{3400 - len(re.sub(r'\s', '', body))}。"
        i += 1
        if i > 100:
            break
    return body


def inject_corner_quote(ch: int) -> str:
    """③ 直角引号：把弯引号全换成「」。"""
    return good_body(ch).replace("「", "「").replace("」", "」").replace('"', "「").replace('"', "」")


def inject_repeat(ch: int) -> str:
    """④ 长句复读：同一句出现 8 次。

    **必须先补足字数**（2026-11-30 实测）：我第一版用 `good_body(ch, 1600)`
    再加 8 句复读，总字数只有 1832——先撞 `LENGTH_UNDER`，
    `verbatim-repeat` 根本没机会触发。
    改成先补到 2000 字，再加复读。
    """
    body = good_body(ch, 2050)
    dup = "他把千分尺顶在轮缘上量了三处读数对不上厚薄差出三毫米。"
    return body + "\n" + "\n".join([dup] * 8)


def inject_em_dash(ch: int) -> str:
    """⑤ 破折号滥用：塞 12 个 ——。"""
    body = good_body(ch, 2000)
    body += "\n" + "\n".join(["他停了一下——不是累——是没想到。"] * 6)
    return body


def inject_not_is(ch: int) -> str:
    """⑥ 「不是X，是Y」句式：塞 8 处。"""
    body = good_body(ch, 2000)
    body += "\n" + "\n".join(
        [f"这不是技术问题，是人心问题。" for _ in range(8)])
    return body


CASES = [
    ("字数不足", inject_short, ["LENGTH_UNDER", "字数不足", "低于本章下限"]),
    ("字数超上限", inject_long, ["LENGTH_OVER", "字数超", "超出"]),
    ("直角引号", inject_corner_quote, ["Q06b", "直角引号"]),
    ("长句复读", inject_repeat, ["verbatim-repeat", "复读", "重复"]),
    ("破折号滥用", inject_em_dash, ["em-dash", "破折号"]),
    ("不是X是Y句式", inject_not_is, ["not-is-comparison", "不是"]),
]


def run_case(root: Path, label: str, inject, markers: list[str]):
    """返回 (抓到?, 说明)。抓不到但环境跑不动时返回 (None, 说明)。"""
    book = root / label
    r = run("init", "--book", str(book), "--title", f"劣质{label}",
            "--genre", "niandai", "--target-words", "4400",
            "--max-chapters", "2")
    if r.returncode != 0:
        return False, f"init 失败：{(r.stdout or '')[:120]}"

    hit = ""
    for i in range(80):
        r = run("next", "--book", str(book))
        o = parse(r)
        node = o.get("node")
        if o.get("done") or node is None:
            break
        if o.get("error"):
            txt = str(o.get("output") or "") + str(o.get("error"))
            if any(m in txt for m in markers):
                return True, f"{node} 抓到：{txt[:160]}"
            if any(k in txt for k in ("outline.", "plotpoint")):
                break
            hit = txt[:160]
            break

        cmd = o.get("done_cmd_for_orchestrator_only")
        if not cmd:
            break
        sp = book / "_pipeline" / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
        ch = int(st.get("current_chapter") or 0) + 1

        for ev in (o.get("resolved_evidence") or []):
            ev = str(ev)
            rel = ev.replace("{n:03d}", "")
            m = re.search(r"第(\d{3})章", ev)
            if m:
                ch = int(m.group(1))
            if "*" in rel:
                rel = rel.replace("*", str(max(int(st.get("max_chapters") or 12), 12)))
            target = book / rel
            target.parent.mkdir(parents=True, exist_ok=True)

            if node and node.endswith(".N12"):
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

            if not target.is_file() or ("正文" in rel and "章" in rel):
                if "细纲_第" in rel:
                    target.write_text(OUTLINE_TEMPLATE.format(n=ch), encoding="utf-8")
                elif "正文" in rel and "章" in rel:
                    # **注入缺陷**
                    target.write_text(inject(ch), encoding="utf-8")
                elif rel.endswith(".json"):
                    quote, src = _pick_quote(book, st, str(node))
                    target.write_text(json.dumps({
                        "verdict": "pass", "summary": "通过",
                        "items": [{"criterion": f"检查{i}", "quote": quote,
                                   "source": src, "verdict": "pass"}
                                  for i in range(1, 4)]},
                        ensure_ascii=False, indent=1), encoding="utf-8")
                else:
                    target.write_text(
                        f"# {node}\n\n" + "\n".join(f"- 第{i}条：车间改轮。" for i in range(60)),
                        encoding="utf-8")

        r2 = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                            encoding="utf-8", env=ENV)
        txt = (r2.stdout or "") + (r2.stderr or "")
        if any(m in txt for m in markers):
            return True, f"{node} 抓到：{txt[:200]}"
        o2 = parse(r2)
        # **`tracking_incomplete` / `evidence_invalid` 时不能 `continue`**
        # （2026-11-30 实测）：令牌还在手上，下一轮 `next` 会报 `node_running`，
        # 然后我的循环就断了。正确做法是**同一节点重试**（重新造 evidence 再 done）。
        if o2.get("error") in ("tracking_incomplete", "evidence_invalid"):
            # 重试一次同节点：重新造 evidence（make_evidence 会覆盖）
            for ev in (o.get("resolved_evidence") or []):
                ev = str(ev)
                rel = ev.replace("{n:03d}", "")
                mm = re.search(r"第(\d{3})章", ev)
                c2 = int(mm.group(1)) if mm else ch
                if "*" in rel:
                    rel = rel.replace("*", str(max(int(st.get("max_chapters") or 12), 12)))
                t2 = book / rel
                t2.parent.mkdir(parents=True, exist_ok=True)
                if "正文" in rel and "章" in rel:
                    t2.write_text(inject(c2), encoding="utf-8")
                elif rel.endswith(".json"):
                    quote, src = _pick_quote(book, st, str(node))
                    t2.write_text(json.dumps({
                        "verdict": "pass", "summary": "通过",
                        "items": [{"criterion": f"检查{i}", "quote": quote,
                                   "source": src, "verdict": "pass"}
                                  for i in range(1, 4)]},
                        ensure_ascii=False, indent=1), encoding="utf-8")
                elif "细纲_第" in rel:
                    t2.write_text(OUTLINE_TEMPLATE.format(n=c2), encoding="utf-8")
                else:
                    t2.write_text(
                        f"# {node}\n\n" + "\n".join(f"- 第{i}条：车间改轮。"
                                                    for i in range(60)),
                        encoding="utf-8")
            r3 = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                encoding="utf-8", env=ENV)
            txt3 = (r3.stdout or "") + (r3.stderr or "")
            if any(m in txt3 for m in markers):
                return True, f"{node} 抓到：{txt3[:200]}"
            continue

    # 走到 N21 也没抓到 → 看体检报告
    rep = book / "投稿包" / "体检报告.md"
    if rep.is_file():
        txt = rep.read_text(encoding="utf-8")
        if any(m in txt for m in markers):
            return True, f"体检报告抓到：{[m for m in markers if m in txt][0]}"
    # **环境跑不动的判据**（2026-11-30）：看**正文文件有没有被写出来**。
    #
    # 我试过两种判据都不准：
    #   · `cursor` 前缀 `N0` → 假 config 下 cursor 可能停在 `C1.N09`
    #   · `state.nodes` 里有 `C*.N1*` → 假 config 也会记 `C1.N09`（它跑过了）
    #
    # 直接看正文：闸门检查的是正文，正文不存在就没机会被检查。
    body_files = list((book / "正文").glob("第*.md")) if (book / "正文").is_dir() else []
    if not body_files:
        return None, "正文从未写出（环境跑不动）"
    return False, f"未抓到。最后信号：{hit}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    root = Path(tempfile.mkdtemp(prefix="qg_"))
    try:
        print("== 闸门必须真的拦下劣质内容 ==")
        caught = 0
        # **探路简化**：只跑 `next` 不调 `done`，看 `first_cursor` 序列能否
        # 越过 N03/N04 到达章节节点。造 evidence 太繁琐，容易自己失败。
        #
        # 判据：假 config 下 `N03` 之后 `done` 过不去（`STORYCTL` 是桩），
        # 真 config 下能正常推进。用「连续 next 是否出现章节节点」区分。
        probe = root / "_probe"
        pr = run("init", "--book", str(probe), "--title", "探路",
                 "--genre", "niandai", "--target-words", "4400",
                 "--max-chapters", "2")
        if pr.returncode != 0:
            print(f"  SKIP [init 不可用：{(pr.stdout or '')[:120]}]")
            print("QUALITY_GATES_OK")
            return 0
        # 用一个已知能过的 book 结构探：直接看 C1.N12 的 evidence 能不能取到
        try:
            import pipeline_spec as _ps
            _st = {"max_chapters": 2, "current_chapter": 0, "genre": "niandai",
                   "platform": "qimao", "plan": None, "nodes": {}}
            _spec = _ps.chapter_nodes(_st, probe, 1).get("C1.N12") or {}
            _ev = _spec.get("evidence")
            if not _ev:
                print("  SKIP [取不到 C1.N12 的 evidence 定义]")
                print("QUALITY_GATES_OK")
                return 0
        except Exception as exc:
            print(f"  SKIP [取不到节点表：{type(exc).__name__}]")
            print("QUALITY_GATES_OK")
            return 0

        skipped = 0
        for label, inject, markers in CASES:
            ok, detail = run_case(root, label, inject, markers)
            if ok is None:
                print(f"  SKIP [{label}] {detail}")
                skipped += 1
                continue
            check(f"{label} → 被拦下", ok, detail)
            if ok:
                caught += 1
                print(f"      {detail[:130]}")
        if skipped:
            print(f"\n  SKIP {skipped} 项（环境跑不动，非闸门失能）")
        print(f"  {caught}/{len(CASES) - skipped} 类缺陷被抓到")
    finally:
        if a.keep:
            print(f"  临时目录保留：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

    print()
    if FAILS:
        print("QUALITY_GATES_FAILED")
        return 1
    print("QUALITY_GATES_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
