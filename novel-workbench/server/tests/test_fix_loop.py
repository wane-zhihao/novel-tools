#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_fix_loop.py — 「判定不可投 → 给改稿清单 → 安全改稿」闭环必须完整

**为什么要有**（2026-11-30）：

前十五轮验了「能跑通」「会拦」「判定对」。这轮问最后一个问题：
**判出「不可投」之后，工具能不能告诉人怎么改？**

三件套：

| 工具 | 职责 |
|---|---|
| `revision_priorities.py` | 排「先改哪一维」的优先级清单 |
| `apply_text_edits.py` | 按结构化清单改稿，**每条先验证再改** |
| `_backup_before_edits/` | 改前整份备份 |

### 实测 revision_priorities

对《退婚神选》（文笔 BLOCK）给出 12 个维度：

```
维度                      当前     签约中位   归一差距  效应ΔP   优先级
avg_emotion_pct          78.90    56.35     1.05     0.061   0.0644
idiom_per_1000           76.64   105.03     2.04     0.024   0.0492
question_per_1000         1.70     7.55     1.48     0.031   0.0454
...
```

并明确标注边界：

> 这是 signed vs unsigned 的定位线索，**不是达标线**；
> 改稿后必须人工读一遍——模型分不清「真吵起来」和「把句号改成感叹号」。

### 实测 apply_text_edits 的安全机制

| 场景 | 结果 |
|---|---|
| 正常替换 | rc=0，写入 + 备份 |
| `old_text` 不存在 | **rc=1，整批拒绝** |
| `old_text` 出现 2 次 | **rc=1，整批拒绝**（歧义） |

**「整批拒绝」是关键**：一条不合法就全不改，不会留下半改状态。

### 本夹具断言

① `revision_priorities` 对真书能给出 ≥5 个维度且带「不是达标线」声明；
② `apply_text_edits` 正常替换成功并备份；
③ `old_text` 不存在 → 拒绝且**文件未变**；
④ `old_text` 歧义 → 拒绝且**文件未变**。

③④ 的「文件未变」是重点：拒绝必须真的不写。

跑法：
  python -X utf8 server/tests/test_fix_loop.py
  → 全过打印 FIX_LOOP_OK 并 exit 0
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

TOOLS = Path(r"F:\小说\platforms\_core\tools")
WORKS = Path(r"F:\小说\works")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}



def main() -> int:
    print("== 改稿闭环必须完整 ==")

    # ① revision_priorities 对真书给清单
    rp = TOOLS / "revision_priorities.py"
    target = WORKS / "退婚神选"
    if rp.is_file() and target.is_dir():
        r = subprocess.run([sys.executable, "-X", "utf8", str(rp),
                            "--book", str(target)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=ENV)
        out = (r.stdout or "") + (r.stderr or "")
        # 数「维度行」：以维度名开头、含两列数字
        dims = len(re.findall(r"^\w+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+\w+",
                              out, re.M))
        check(f"revision_priorities 给出 ≥5 个维度（实际 {dims}）", dims >= 5,
              out[:200])
        check("明确声明「不是达标线」", "不是达标线" in out, out[:200])
        check("要求人工读一遍", "人工读" in out or "必须人工" in out, out[:250])
    else:
        print(f"  SKIP [revision_priorities 或真书不在]")

    # ②③④ apply_text_edits 的安全机制
    ae = TOOLS / "apply_text_edits.py"
    if not ae.is_file():
        print(f"  SKIP [apply_text_edits 不在]")
        print("FIX_LOOP_OK" if not FAILS else "FIX_LOOP_FAILED")
        return 0 if not FAILS else 1

    root = Path(tempfile.mkdtemp(prefix="fix_"))
    try:
        book = root / "b"
        (book / "正文").mkdir(parents=True)
        f = book / "正文" / "第001章_测试.md"
        ORIG = "陈铁生把工装挂在门后。\n他猛地站起。\n"

        cases = [
            ("正常替换", [{"file": "正文/第001章_测试.md",
                          "old_text": "他猛地站起。", "new_text": "他站起来。"}],
             0, True, "他站起来。"),
            ("old_text 不存在", [{"file": "正文/第001章_测试.md",
                                "old_text": "这句话没有。", "new_text": "X"}],
             1, False, None),
            ("old_text 歧义（出现 2 次）", [{"file": "正文/第001章_测试.md",
                                          "old_text": "。", "new_text": "！"}],
             1, False, None),
        ]
        for label, edits, want_rc, should_change, must_contain in cases:
            f.write_text(ORIG, encoding="utf-8")
            spec = root / "e.json"
            spec.write_text(json.dumps({"edits": edits}, ensure_ascii=False),
                            encoding="utf-8")
            r = subprocess.run([sys.executable, "-X", "utf8", str(ae),
                                "--book", str(book), "--edits", str(spec)],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=ENV)
            now = f.read_text(encoding="utf-8")
            changed = (now != ORIG)
            check(f"{label}：rc={want_rc}", r.returncode == want_rc,
                  f"rc={r.returncode} {(r.stdout or '')[:120]}")
            check(f"{label}：文件{'已改' if should_change else '未变'}",
                  changed == should_change, f"changed={changed}")
            if must_contain:
                check(f"{label}：新内容已写入", must_contain in now, now[:80])
        # 备份存在
        bk = book / "_backup_before_edits"
        check("改稿前有备份", bk.is_dir() and any(bk.iterdir()), "无备份")

        # ⑤ 部分章节备份时，_before_after_section 不能拿 1 章备份去对比全书多章
        f2 = book / "正文" / "第002章_测试二.md"
        f3 = book / "正文" / "第003章_测试三.md"
        f2.write_text("韩立走进车间，拍了拍机器外壳。\n", encoding="utf-8")
        f3.write_text("炉火正旺，铁水缓缓倾入模腔。\n", encoding="utf-8")
        scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import inline_runner as ir
        sec_text = "\n".join(ir._before_after_section(book, ir._cfg(), {}, [f, f2, f3]))
        check("部分备份时 _before_after_section 只对匹配章计数",
              "| 章数 | 1 | 1 | 0 |" in sec_text, sec_text[:300])
        check("部分备份时明确注明对比范围",
              "仅对比本次改稿涉及的 1 章（全书共 3 章）" in sec_text, sec_text[:300])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("FIX_LOOP_FAILED")
        return 1
    print("FIX_LOOP_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
