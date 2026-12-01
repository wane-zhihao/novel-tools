#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_rejection_map.py — 拒稿理由必须逐字对得上台账，且不硬套维度

**为什么要有**（2026-12-01）：

`submission-outcomes.json` 里存着三条七猫真实拒稿原话，此前**没有任何代码
读它们**去驱动改稿。`rejection_map.py` 补上这条链，但这条链有两个
很容易走歪的地方，本夹具专门守它们：

① **原话必须逐字一致**。playbook 是人工归纳的，抄错一个字，
   「编辑原话」就变成了本仓库的转述。夹具拿台账核对。
② **对不上就写未匹配，不硬套**。「综合质量一般」不对应任何单一可测维度，
   硬拆成几个指标就是编造编辑的意思。夹具要求这类条目 checks 必须为空。

另外守：playbook 缺失时必须**显式失败**（退出码 2），
不能静默返回空——「没有历史拒稿」与「文件丢了」必须可区分。

跑法：
  python -X utf8 server/tests/test_rejection_map.py
  → 全过打印 REJECTION_MAP_OK 并 exit 0
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(r"F:\小说\platforms\_core\tools")
DATA = Path(r"F:\小说\platforms\_core\data")
sys.path.insert(0, str(TOOLS))

from _testkit import make_check

FAILS, check = make_check()

RM = TOOLS / "rejection_map.py"
PLAYBOOK = DATA / "rejection-playbook.json"
OUTCOMES = DATA / "submission-outcomes.json"


def run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(RM), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=cwd)


def main() -> int:
    print("== 拒稿理由映射：逐字对账 + 不硬套 ==")
    if not RM.is_file():
        print(f"  FAIL [rejection_map.py 不在：{RM}]")
        print("REJECTION_MAP_FAILED")
        return 1
    if not PLAYBOOK.is_file():
        print(f"  FAIL [rejection-playbook.json 不在：{PLAYBOOK}]")
        print("REJECTION_MAP_FAILED")
        return 1

    # ① selftest 必须过（它内含原话对账与「不可分解不硬套」检查）
    r0 = run("--selftest")
    check("selftest 通过", r0.returncode == 0,
          (r0.stdout or "")[-300:] + (r0.stderr or "")[-300:])

    # ② 原话逐字核对：playbook 的每条必须能在台账里找到一模一样的字符串
    pb = json.loads(PLAYBOOK.read_text(encoding="utf-8"))
    ledger = json.loads(OUTCOMES.read_text(encoding="utf-8"))
    by_work = {}
    for o in ledger.get("outcomes") or []:
        by_work.setdefault(o.get("work"), []).append(o)

    check("playbook 至少收录 3 条真实拒稿",
          len(pb.get("outcomes") or []) >= 3,
          f"只有 {len(pb.get('outcomes') or [])} 条")

    for e in pb.get("outcomes") or []:
        work = e.get("work")
        verbatim = e.get("editor_reason_verbatim")
        rows = by_work.get(work) or []
        check(f"《{work}》在台账里有记录", bool(rows), "台账查无此书")
        if not rows:
            continue
        matched = any(r.get("editor_reason_verbatim") == verbatim for r in rows)
        check(f"《{work}》原话与台账逐字一致", matched,
              f"playbook={verbatim!r} 台账={[r.get('editor_reason_verbatim') for r in rows]!r}")

    # ③ 「不可分解」的条目必须老实留空 checks
    for e in pb.get("outcomes") or []:
        for g in e.get("decomposed") or []:
            if g.get("layer") == "不可分解":
                check(f"《{e.get('work')}》的「{g.get('phrase')}」不硬套维度",
                      not g.get("checks"),
                      f"标为不可分解却带了 {len(g.get('checks') or [])} 项检查")

    # ④ 每个检查项都要能定位（没有 locate 的检查项等于没说）
    for e in pb.get("outcomes") or []:
        for g in e.get("decomposed") or []:
            for chk in g.get("checks") or []:
                cid = chk.get("id")
                check(f"检查项 {cid} 带 locate", bool(chk.get("locate")),
                      f"{chk}")
                check(f"检查项 {cid} 带 tool", bool(chk.get("tool")), f"{chk}")

    # ⑤ --list 正常输出，且列出全部收录
    r1 = run("--list")
    check("--list 正常退出", r1.returncode == 0, (r1.stderr or "")[-200:])
    out = r1.stdout or ""
    for e in pb.get("outcomes") or []:
        check(f"--list 列出《{e.get('work')}》", e.get("work") in out,
              "没列出这本书")
    check("--list 印出编辑原话", "编辑原话" in out, out[:200])

    # ⑥ --book 正常，且带 advisory 声明 + 实测观察值 + --json 输出
    out_tmp = Path(tempfile.mkdtemp(prefix="rm_json_"))
    try:
        out_json = out_tmp / "rm.json"
        r2 = run("--book", r"F:\小说\works\真龙出狱", "--json", str(out_json))
        check("--book 正常退出", r2.returncode == 0, (r2.stderr or "")[-200:])
        out2 = r2.stdout or ""
        check("--book 带「未校准」声明", "未校准" in out2, out2[:300])
        check("--book 带「不预测签约」声明", "不预测签约" in out2, out2[:300])
        check("--book 说明边界（不回答改到多少分能签约）",
              "改到多少分就能签约" in out2 or "负类样本" in out2, out2[-400:])
        check("--book 输出实测观察值", "实测观察值" in out2 and "[实测]" in out2, out2[-600:])
        check("--json 写出文件", out_json.is_file(), "未写出 JSON")
        if out_json.is_file():
            data = json.loads(out_json.read_text(encoding="utf-8"))
            obs_list = data.get("observed_checks") or []
            check("--json 包含 observed_checks（>=10项）", len(obs_list) >= 10, f"实际 {len(obs_list)}")
            by_id = {row.get("check_id"): row for row in obs_list}
            sd = by_id.get("style_drift_8dim") or {}
            ai = by_id.get("ai_slop") or {}
            check("真龙出狱 style_drift_8dim 实测 collected且max_distance>3.5",
                  sd.get("status") == "collected" and ((sd.get("observed") or {}).get("max_distance", 0) > 3.5),
                  f"{sd}")
            check("真龙出狱 ai_slop 实测 collected且slop>25",
                  ai.get("status") == "collected" and ((ai.get("observed") or {}).get("slop_adverb_per_10k", 0) > 25),
                  f"{ai}")

        # 缺失工具回退：不能崩溃，也不能伪装成通过
        import rejection_map as rm_mod
        fb = rm_mod.run_checks_for_book(r"F:\小说\works\真龙出狱", [
            {"check_id": "missing_chk", "tool": "definitely_missing_tool.py"}
        ])
        check("缺失工具如实标 unavailable 且不伪装数值",
              len(fb) == 1 and fb[0].get("status") == "unavailable" and fb[0].get("observed") is None,
              f"{fb}")
    finally:
        shutil.rmtree(out_tmp, ignore_errors=True)

    # ⑦ playbook 缺失必须显式失败（退出码 2），不能静默返回空
    tmp = Path(tempfile.mkdtemp(prefix="rm_missing_"))
    try:
        fake_tools = tmp / "tools"
        fake_tools.mkdir()
        shutil.copy2(RM, fake_tools / "rejection_map.py")
        (tmp / "data").mkdir()
        # data 目录空着 → playbook 不存在
        r3 = subprocess.run(
            [sys.executable, "-X", "utf8", str(fake_tools / "rejection_map.py"), "--list"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("playbook 缺失时退出码为 2（显式失败）", r3.returncode == 2,
              f"实际 {r3.returncode}")
        msg = (r3.stdout or "") + (r3.stderr or "")
        check("缺失时说明「这是显式失败，不是无历史拒稿」",
              "显式失败" in msg, msg[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("REJECTION_MAP_FAILED")
        return 1
    print("REJECTION_MAP_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
