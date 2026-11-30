#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_gate_alignment.py — 同一份正文，两套检测器不得给出相反结论

**为什么要有**（2026-11-28 实测，两处真缺陷）：

### 缺陷 1：同一份稿子两套结论
`qimao_check.py` 的 Q10b（文笔套话）判 **WARN**，而 `commercial_tension_probe`
（N19 走的那条路）对**同一份正文**判 **BLOCK**。N21 打包只信前者，于是出现
「N19 说必改、N21 说可投」——《退婚神选》就是这么被判「**可投**」的，
而它前 8 章在 N19 有 8 处阻断。

### 缺陷 2：结论会随检测器演进悄悄过期
`commercial_tension_probe.py` 在 11-28 16:16 改过，而《退婚神选》的 N19 结论
生成于 11-23 17:19。同一份正文（第 4、8 章自 11-21 起未变），11-23 判
「商业张力达标」，11-28 判 3 条阻断。**报告与代码不同源，却没有任何地方提示**，
人只看到 `体检报告.md` 里的「**可投**」。

### 修法
① Q10b 与 probe **同口径**：probe 判文笔阻断 → Q10b 也判 BLOCK；
   但**只在真书规模上启用**（成章数 ≥3 且阻断 ≥3），否则会把合成夹具的
   「样本太小」误判成文笔问题（实测误伤 3 个既有用例）。
② `endgame_findings.json` 记录**检测器代码指纹**；N21 打包时对不上
   → 判「结论已过期」并阻断，要求重跑 N18/N19。

本夹具断言：
  ① 真书规模 + probe 判阻断 → Q10b 是 BLOCK；
  ② 合成小样本 → Q10b 不得被误判成 BLOCK；
  ③ 检测器指纹被写入 findings；
  ④ 检测器改动后 → `detector_fingerprint_mismatch` 能检出。

跑法：
  python -X utf8 server/tests/test_gate_alignment.py
  → 全过打印 GATE_ALIGNMENT_OK 并 exit 0
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
TOOLS = Path(r"F:\小说\platforms\_core\tools")
QIMAO = TOOLS / "qimao_check.py"



def run_check(target: Path) -> str:
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(QIMAO), "--manuscript", str(target),
         "--title", "对齐测试"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return (proc.stdout or "") + (proc.stderr or "")


# 一页「成章正本」：字数够（>1000 汉字）、每章都塞满套话 → probe 必判文笔阻断
CLICHE_SENTENCES = [
    "全场死寂，落针可闻。",
    "他嘴角勾起一抹冷笑，眼珠子几乎瞪裂。",
    "众人倒吸一口凉气，脸色煞白如纸。",
    "一声巨响轰然炸开，整个大厅瞬间化作一片废墟。",
    "她缓缓抬起头，冷汗如瀑布般狂涌。",
    "所有人面如死灰，浑身筛糠般发抖。",
]


def make_book(root: Path, chapters: int, pad: int) -> Path:
    book = root / "book"
    (book / "正文").mkdir(parents=True, exist_ok=True)
    for i in range(1, chapters + 1):
        lines = []
        for _ in range(pad):
            lines.extend(CLICHE_SENTENCES)
        (book / "正文" / f"第{i:03d}章_测试.md").write_text(
            "\n\n".join(lines), encoding="utf-8")
    return book


def main() -> int:
    print("== 闸门口径对齐 ==")
    if not QIMAO.is_file():
        print(f"  FAIL [找不到 {QIMAO}]")
        print("GATE_ALIGNMENT_FAILED")
        return 1
    root = Path(tempfile.mkdtemp(prefix="gate_align_"))
    try:
        # ① 真书规模：3 章 × 足够套话 → Q10b 应为 BLOCK
        big = make_book(root / "big", chapters=3, pad=12)
        out = run_check(big)
        check("真书规模 + probe 判阻断 → Q10b 判 BLOCK",
              "BLOCK Q10b-ai-cliche-slop" in out,
              next((l for l in out.splitlines() if "Q10b" in l), "")[:120])
        check("BLOCK 项计数 ≥1", "BLOCK 0 项" not in out,
              next((l for l in out.splitlines() if "BLOCK" in l and "项" in l), "")[:120])

        # ② 合成小样本：1 章 × 极少内容 → 不得被判 BLOCK（避免误伤既有夹具）
        small = make_book(root / "small", chapters=1, pad=1)
        out2 = run_check(small)
        check("合成小样本不被误判为 Q10b BLOCK",
              "BLOCK Q10b-ai-cliche-slop" not in out2,
              next((l for l in out2.splitlines() if "Q10b" in l), "")[:120])

        # ③ 检测器指纹：append_endgame_findings 必须写进 findings
        sys.path.insert(0, str(SCRIPTS))
        from inline_runner import (append_endgame_findings, detector_fingerprint,
                                   detector_fingerprint_mismatch)
        fp = detector_fingerprint()
        check("能算出检测器指纹", bool(fp) and "commercial_tension_probe.py" in fp,
              str(list(fp)[:5]))
        book2 = root / "fpbook"
        (book2 / "_pipeline").mkdir(parents=True, exist_ok=True)
        append_endgame_findings(book2, [], "N19", chapters_scanned=3)
        doc = json.loads((book2 / "_pipeline" / "endgame_findings.json")
                         .read_text(encoding="utf-8"))
        check("findings 里写入了检测器指纹",
              isinstance(doc.get("detector_fingerprint"), dict)
              and doc["detector_fingerprint"].get("commercial_tension_probe.py"),
              str(doc.get("detector_fingerprint"))[:120])

        # ④ 指纹一致时不报；篡改后能检出
        check("指纹一致 → 不报过期", not detector_fingerprint_mismatch(book2, doc))
        tampered = dict(doc)
        tampered["detector_fingerprint"] = dict(doc["detector_fingerprint"])
        tampered["detector_fingerprint"]["commercial_tension_probe.py"] = "deadbeefdeadbeef"
        bad = detector_fingerprint_mismatch(book2, tampered)
        check("检测器改动后 → 能检出过期",
              "commercial_tension_probe.py" in bad, str(bad))

        # ⑤ **老存档（无指纹）必须靠时间戳兜底，不能一律放行**
        #    第一版就是「没有指纹 → 返回空」，结果这个检查对现存所有书都不生效
        #    （三本书的 findings 全是加指纹之前生成的，一律被放行）。
        old_doc = {"items": [], "generated_at": "2000-01-01T00:00:00+0800"}
        stale_old = detector_fingerprint_mismatch(book2, old_doc)
        check("老存档（无指纹）也能检出过期",
              bool(stale_old), f"应非空，实际 {stale_old}")
        check("老存档检出的是检测器名",
              all(str(x).endswith(".py") for x in stale_old), str(stale_old[:3]))

        # ⑥ 老存档但 generated_at 就在当下 → 不该报（时间戳兜底不能误伤新存档）
        import time as _time
        fresh_stamp = _time.strftime("%Y-%m-%dT%H:%M:%S%z")
        fresh_doc = {"items": [], "generated_at": fresh_stamp}
        check("老格式但刚生成 → 不误报",
              not detector_fingerprint_mismatch(book2, fresh_doc),
              str(detector_fingerprint_mismatch(book2, fresh_doc)))

        # ⑦ 连时间都没有 → 不误报（无法判断就不下结论）
        check("既无指纹也无时间 → 不误报",
              not detector_fingerprint_mismatch(book2, {"items": []}))

        # ⑧ **正文指纹：改稿没重跑也要能抓住**（2026-11-28 补）
        #    上一版只比检测器代码指纹，看不见「正文变了」——而人工润色才是
        #    最常见的过期原因。实测：改完第 1 章正文，检测器检查仍返回空。
        from inline_runner import (append_endgame_findings as _append,
                                   body_fingerprint_mismatch)
        book3 = root / "bodybook"
        (book3 / "正文").mkdir(parents=True, exist_ok=True)
        (book3 / "_pipeline").mkdir(parents=True, exist_ok=True)
        ch1 = book3 / "正文" / "第001章_测试.md"
        ch1.write_text("他把工件卡上盘刀具抵上去试车。\n" * 20, encoding="utf-8")
        _append(book3, [], "N19", chapters_scanned=1)
        doc3 = json.loads((book3 / "_pipeline" / "endgame_findings.json")
                          .read_text(encoding="utf-8"))
        check("findings 里写入了正文指纹",
              isinstance(doc3.get("body_fingerprint"), dict)
              and "第001章_测试.md" in doc3["body_fingerprint"],
              str(doc3.get("body_fingerprint"))[:120])
        check("正文未改 → 不报过期",
              not body_fingerprint_mismatch(book3, doc3))
        ch1.write_text(ch1.read_text(encoding="utf-8") + "\n他缓缓转过身。\n",
                       encoding="utf-8")
        bad_body = body_fingerprint_mismatch(book3, doc3)
        check("正文改了 → 能检出过期",
              "第001章_测试.md" in bad_body, str(bad_body))

        # ⑨ **N21 打包时不得先把证据抹掉**（2026-11-28 修）
        #    `reset_endgame_findings` 旧实现把整个文件覆盖成空壳（含指纹），
        #    而 `_package` 紧接着读它做过期检查 → 永远看不到历史指纹。
        #    实测：改完正文跑 `_package`，`stale_body` 恒为 []。
        from inline_runner import reset_endgame_findings
        reset_endgame_findings(book3, {"book": "测试"})
        doc4 = json.loads((book3 / "_pipeline" / "endgame_findings.json")
                          .read_text(encoding="utf-8"))
        check("reset 清空 items 但保留正文指纹",
              doc4.get("items") == [] and bool(doc4.get("body_fingerprint")),
              str(doc4)[:160])
        check("reset 后仍能检出正文过期",
              "第001章_测试.md" in body_fingerprint_mismatch(book3, doc4),
              str(body_fingerprint_mismatch(book3, doc4)))
        check("reset 保留上一次的 generated_at（不刷成当下）",
              doc4.get("generated_at") == doc3.get("generated_at"),
              f"{doc4.get('generated_at')} vs {doc3.get('generated_at')}")

        # ⑩ **判据是「N18/N19 跑过没有」，不是「items 空不空」**（2026-11-29）
        #    第一版守卫写成「items 为空 → 不报过期」，结果：
        #      · 好稿子（扫描跑过、零问题）的过期检查被整个关掉；
        #      · 我自己的夹具 `append_endgame_findings(book, [], ...)` 也命中，
        #        4 条断言连环失败。
        #    正确判据见 `_endgame_has_run`：有 chapters_scanned 或 generated_at
        #    就算跑过。空 items 是好稿子的正常结果，不该被当成「没跑过」。
        from inline_runner import detector_fingerprint_mismatch as _dmis
        ran_but_clean = {"items": [],
                         "chapters_scanned": 3,
                         "body_fingerprint": {"第001章_测试.md": "deadbeefdeadbeef"},
                         "detector_fingerprint": {"commercial_tension_probe.py": "deadbeefdeadbeef"},
                         "generated_at": "2000-01-01T00:00:00+0800"}
        check("跑过但零问题（items 空）→ 仍检查过期",
              bool(body_fingerprint_mismatch(book3, ran_but_clean))
              and bool(_dmis(book3, ran_but_clean)),
              f"body={body_fingerprint_mismatch(book3, ran_but_clean)} "
              f"det={_dmis(book3, ran_but_clean)}")
        never_ran = {"items": []}
        check("从没跑过（无 chapters_scanned / generated_at）→ 不报过期",
              not body_fingerprint_mismatch(book3, never_ran)
              and not _dmis(book3, never_ran),
              f"body={body_fingerprint_mismatch(book3, never_ran)} "
              f"det={_dmis(book3, never_ran)}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GATE_ALIGNMENT_FAILED")
        return 1
    print("GATE_ALIGNMENT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
