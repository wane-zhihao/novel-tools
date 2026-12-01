#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_advisory_not_blocking.py — 新增的文笔线索不得改变任何判定

**为什么要有**（2026-12-01）：

这一轮给工具加了三种「文笔层线索」：
  * `style_drift --explain` → `_style_drift()` 的 items 多出 `advisory_evidence`
  * `qimao_review_drill` → 每个维度多出 `action`
  * 体检报告 → 多出「改稿前后对照」一节

它们全都**不是判定**。但本项目反复吃过同一类亏：一个本该只提示的东西，
悄悄进了阻断路径，或者反过来——本该阻断的，被新加的字段冲掉了。

本夹具守两件事：

① **只增不改**：新字段是**加法**，旧字段的名字与取值一个都不能变。
② **判定不变**：对同一本书，加了这些线索前后的 `blocking` 集合必须
   逐项相等。用真书对照（复制到临时目录，不动原稿）。

跑法：
  python -X utf8 server/tests/test_advisory_not_blocking.py
  → 全过打印 ADVISORY_NOT_BLOCKING_OK 并 exit 0
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
TOOLS = Path(r"F:\小说\platforms\_core\tools")
sys.path.insert(0, str(SCRIPTS))

from _testkit import make_check

FAILS, check = make_check()

# 用真书做对照：这些书的判定此前已由 test_no_false_positive / 一百二十七节
# 记录在案，是稳定的基线。
BOOKS = [
    Path(r"F:\小说\works\真龙出狱"),
    Path(r"F:\小说\works\重生七八赶山"),
    Path(r"F:\小说\works\冷启动验收书"),
]


def drift_items(book: Path):
    """跑一遍 _style_drift，返回 (items, blocking_set, 是否有 advisory 字段)。"""
    import inline_runner as ir

    cfg = ir._cfg()
    st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    files = ir.body_files(book)
    items, msg, err = ir._style_drift(book, cfg, st, files)
    blocking = {it["metric"] for it in items if it.get("blocking")}
    has_advisory = any(it.get("advisory_evidence") for it in items)
    return items, blocking, has_advisory, err


def main() -> int:
    print("== 新增文笔线索不得改变判定 ==")

    checked_any = False
    for src in BOOKS:
        if not src.is_dir():
            print(f"  SKIP [真书不在：{src.name}]")
            continue
        root = Path(tempfile.mkdtemp(prefix="adv_"))
        try:
            book = root / "b"
            shutil.copytree(src, book)
            items, blocking, has_adv, err = drift_items(book)
            checked_any = True

            # ① 第三项错误标志不受影响
            check(f"《{src.name}》_style_drift 无错误标志", err is False, f"err={err}")

            # ② 每条的 blocking 必须是布尔且为 False（这些是提示，不是阻断）
            bad = [it for it in items if it.get("blocking") is not False]
            check(f"《{src.name}》style 提示项均非阻断", not bad,
                  f"{len(bad)} 项 blocking 非 False")

            # ③ blocking 集合必须为空——style_drift 从来不放行阻断
            check(f"《{src.name}》style_drift 不产生任何阻断", not blocking,
                  f"产生了阻断：{blocking}")

            # ④ 新字段是加法：旧字段必须都在
            required = {"chapter", "file", "metric", "blocking", "message"}
            for it in items:
                missing = required - set(it)
                check(f"《{src.name}》{it.get('metric')} 保留全部旧字段",
                      not missing, f"缺 {missing}")

            # ⑤ advisory_evidence 若存在，必须只出现在 8 维漂移项上
            for it in items:
                if it.get("advisory_evidence"):
                    check(f"《{src.name}》advisory 只挂在 style_drift_8dim",
                          it["metric"] == "style_drift_8dim",
                          f"挂在了 {it['metric']} 上")

            # ⑥ 有漂移项时，应当带上定位（这是本轮的主要产出）
            drift = [it for it in items if it["metric"] == "style_drift_8dim"]
            if drift:
                check(f"《{src.name}》漂移项带原文定位",
                      all(it.get("advisory_evidence") for it in drift),
                      f"{sum(1 for it in drift if not it.get('advisory_evidence'))} 项缺定位")
                print(f"    （{src.name}：{len(items)} 条提示，"
                      f"{len(drift)} 条漂移，定位={'有' if has_adv else '无'}）")
            else:
                print(f"    （{src.name}：{len(items)} 条提示，无 8 维漂移项）")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    check("至少跑通一本真书", checked_any, "三本都不在，夹具没有实际验证")

    # ⑦ 静态守：_style_drift 里 advisory 字段不得参与 blocking 赋值
    text = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")
    block = text[text.index("def _style_drift"):text.index("def _foreshadow_items")]
    check("advisory_evidence 不出现在 blocking 赋值里",
          'advisory_evidence"] = True' not in block
          and "advisory_evidence' ] = True" not in block,
          "advisory 被写进了 blocking")
    check("8 维漂移项的 blocking 硬编码为 False",
          '"blocking": False' in block, "找不到 blocking: False")

    # ⑧ drill 的 action 也不得带任何判定色彩
    drill_text = (TOOLS / "qimao_review_drill.py").read_text(encoding="utf-8")
    check("drill 的 action 声明为候选改法",
          "候选改法" in drill_text, "找不到「候选改法」声明")
    check("drill 仍声明不判定",
          "不判定稿件好坏" in drill_text, "找不到「不判定稿件好坏」")

    # ⑨ _format_advisory_evidence_lines 必须能渲染定位摘录，不留死数据
    import inline_runner as ir
    rendered = "\n".join(ir._format_advisory_evidence_lines([
        {
            "dim": "dialog_ratio",
            "direction": "B 高于 A",
            "contribution_sigma": 2.41,
            "chapter_a": {"para_index": 2, "value": 0.0, "excerpt": "他沉默着走完长廊。"},
            "chapter_b": {"para_index": 5, "value": 0.85, "excerpt": "“你说什么？”他问。"},
        }
    ]))
    check("advisory_evidence 格式化保留维度与原文摘录",
          "`dialog_ratio`" in rendered and "他沉默着走完长廊。" in rendered and "“你说什么？”他问。" in rendered,
          rendered)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("ADVISORY_NOT_BLOCKING_FAILED")
        return 1
    print("ADVISORY_NOT_BLOCKING_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
