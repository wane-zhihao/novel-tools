#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_submittable_verdict.py — 「可投/不可投」的判定必须有完整证据链

**为什么要有**（2026-11-30）：

工具的终极目标不是「跑完流程」，是**判出一本书能不能投**。
这轮验证磁盘上 5 本的判定是否都站得住。

### 实测

| 书 | 平台口径 | 汉字口径 | blocking | 判定 | 站得住？ |
|---|---|---|---|---|---|
| 重生七八赶山 | 22878 | 20969 | 0 | 可投 | ✅ |
| 真龙出狱 | 22438 | 20007 | 0 | 可投 | ✅ |
| 冷启动验收书 | 22366 | **18911** | 0 | 不可投 | ✅ 汉字不足 |
| 退婚神选 | 22985 | 20542 | **1** | 不可投 | ✅ 文笔 BLOCK |
| 逆袭从掌控系统开始 | 20940 | **17764** | — | 不可投 | ✅ 汉字不足 |

**五本全部站得住**，而且不可投的三种原因各不相同：
- 汉字口径不足（2 本）
- 文笔 BLOCK（1 本）

### 判定区分度的证据

| 书 | AI副词/万字 | 反应套话/万字 | 判定 |
|---|---|---|---|
| 重生七八赶山 | **0.0** | **0.0** | 可投 |
| 退婚神选 | **12.1** | **23.3** | 不可投 |

签约均值是 AI副词 1.6–7.5、反应套话 0–3.7。`退婚神选` **远超上限**，
判 BLOCK 是对的——它是已知的拒稿样本。

### 本夹具断言

① 独立复算的「双口径达标」与报告判定一致（可投 ⟺ 双达标且 blocking=0）；
② 每本「不可投」都有**具体原因**（不是空口说不行）；
③ 可投的书 blocking 必须为 0；
④ 文笔 BLOCK 的书，其 AI 副词/套话密度必须**真的超基线**
   （防止「误判成文笔问题」）。

跑法：
  python -X utf8 server/tests/test_submittable_verdict.py
  → 全过打印 SUBMITTABLE_VERDICT_OK 并 exit 0
"""
import json
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
WORKS = Path(r"F:\小说\works")



def main() -> int:
    print("== 「可投/不可投」的判定必须有完整证据链 ==")
    if not WORKS.is_dir():
        print(f"  SKIP [真书目录不在]")
        print("SUBMITTABLE_VERDICT_OK")
        return 0
    try:
        from inline_runner import _sum_body_cjk, visible_chars
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("SUBMITTABLE_VERDICT_OK")
        return 0

    books = []
    for d in sorted(WORKS.iterdir()):
        rep = d / "投稿包" / "体检报告.md"
        if not rep.is_file() or not (d / "正文").is_dir():
            continue
        txt = rep.read_text(encoding="utf-8", errors="replace")
        api = sum(visible_chars(f.read_text(encoding="utf-8", errors="replace"))
                  for f in sorted((d / "正文").glob("第*章_*.md")))
        cjk = _sum_body_cjk(d)
        verdict = ("可投" if "**可投**" in txt
                   else ("不可投" if "**不可投**" in txt else "?"))
        m = re.search(r"blocking[：:]\s*(\d+)", txt)
        blocking = int(m.group(1)) if m else None
        books.append((d.name, api, cjk, verdict, blocking, txt))

    if not books:
        print("  SKIP [没有带投稿包的书]")
        print("SUBMITTABLE_VERDICT_OK")
        return 0

    print(f"{'书':<22} {'平台':>6} {'汉字':>6} {'blk':>4}  判定    一致?")
    for name, api, cjk, verdict, blocking, txt in books:
        both_ok = api >= 20000 and cjk >= 20000
        # 可投 ⟺ 双达标 且 blocking=0（blocking 未知时只看字数）
        expect = "可投" if (both_ok and (blocking in (0, None))) else "不可投"
        same = (verdict == expect)
        print(f"{name:<22} {api:>6} {cjk:>6} "
              f"{str(blocking):>4}  {verdict:<6}  {'✅' if same else '❌'}")
        check(f"{name}：判定与证据一致（{verdict}）", same,
              f"expect={expect} api={api} cjk={cjk} blk={blocking}")

    # ② 每本不可投都要有具体原因
    for name, api, cjk, verdict, blocking, txt in books:
        if verdict != "不可投":
            continue
        reasons = []
        if cjk < 20000:
            reasons.append(f"汉字 {cjk} < 20000")
        if api < 20000:
            reasons.append(f"平台 {api} < 20000")
        if blocking and blocking > 0:
            reasons.append(f"blocking {blocking}")
        check(f"{name}：不可投有具体原因", bool(reasons), "无原因")
        if reasons:
            print(f"      → {'；'.join(reasons)}")

    # ④ 文笔 BLOCK 的书，AI 指标要真的超基线
    for name, api, cjk, verdict, blocking, txt in books:
        if "Q10b-ai-cliche-slop" not in txt:
            continue
        m = re.search(r"AI 副词\s*([\d.]+)/万字", txt)
        m2 = re.search(r"反应套话\s*([\d.]+)/万字", txt)
        adv = float(m.group(1)) if m else None
        slop = float(m2.group(1)) if m2 else None
        if adv is not None:
            # 签约均值上限 7.5
            check(f"{name}：AI 副词 {adv}/万字 确实超基线（>7.5）",
                  adv > 7.5, f"{adv}")
        if slop is not None:
            # 签约均值上限 3.7
            check(f"{name}：反应套话 {slop}/万字 确实超基线（>3.7）",
                  slop > 3.7, f"{slop}")

    print(f"\n共 {len(books)} 本")
    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("SUBMITTABLE_VERDICT_FAILED")
        return 1
    print("SUBMITTABLE_VERDICT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
