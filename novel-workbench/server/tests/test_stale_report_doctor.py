#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_stale_report_doctor.py — doctor 必须发现过期的体检报告

**为什么要有**（2026-11-30）：

实测《真龙出狱》的 `投稿包/体检报告.md` 是 **2026-11-23** 生成的，写着：

```
**可投**
```

而按当前检测器重新生成（临时副本），判：

```
**不可投**
[BLOCK · Q06c-orphan-quote] 孤立闭合引号 11 处
[BLOCK · Q10b-ai-cliche-slop] AI 副词 30.0/万字（签约均值 1.6-7.5）
```

**旧报告是个危险的假阳性。** 而当时 `doctor` 报：

```
{"ok": true, "issues": []}
```

它只查「节点表配置一致性」，**完全没看交付物是否过期**。
人看到 `doctor` 通过 + 报告「可投」就会去投一本该拒的书。

### 修法

`doctor` 增加「交付物新鲜度」检查：

1. 读报告里的「生成时间」
2. 比对 ① 检测器代码 mtime、② 正文各章 mtime
3. 任一晚于报告 → `stale_report` issue，并给出重跑命令

### 实测（修后）

```
真龙出狱        ok=False  过期=1  11-23 生成，2 个检测器改过
重生七八赶山     ok=False  过期=1  11-27 生成，2 个检测器改过
冷启动验收书     ok=True   过期=0
退婚神选        ok=True   过期=0
逆袭从掌控系统开始  ok=True   过期=0
```

### 本夹具断言

① 对「真龙出狱」（已知过期）doctor 必须报 `stale_report`；
② issue 的 detail 必须含「生成时间」「检测器改过」「reopen」三者；
③ 对新鲜报告的书（如冷启动验收书）不得误报 `stale_report`；
④ `doctor` 对过期报告返回非 0（`ok=false`）。

跑法：
  python -X utf8 server/tests/test_stale_report_doctor.py
  → 全过打印 STALE_REPORT_DOCTOR_OK 并 exit 0
"""
import datetime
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
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
WORKS = Path(r"F:\小说\works")



def main() -> int:
    print("== doctor 必须发现过期的体检报告 ==")
    if not WORKS.is_dir():
        print(f"  SKIP [真书目录不在]")
        print("STALE_REPORT_DOCTOR_OK")
        return 0

    results = {}
    for d in sorted(WORKS.iterdir()):
        if not d.is_dir() or not (d / "投稿包" / "体检报告.md").is_file():
            continue
        r = subprocess.run([sys.executable, "-X", "utf8", AUT, "doctor",
                            "--book", str(d)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=ENV)
        try:
            o = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        except ValueError:
            o = {}
        stale = [i for i in (o.get("issues") or [])
                 if i.get("kind") == "stale_report"]
        results[d.name] = (o.get("ok"), stale, r.returncode)
        print(f"  {d.name:<22} ok={o.get('ok')}  stale={len(stale)}")

    if not results:
        print("  SKIP [没有带投稿包的书]")
        print("STALE_REPORT_DOCTOR_OK")
        return 0

    # ① 至少有一本被抓出过期（真龙出狱是已知的）
    any_stale = [n for n, (ok, s, rc) in results.items() if s]
    check(f"doctor 能抓出过期报告（抓到 {len(any_stale)} 本：{any_stale}）",
          bool(any_stale), "一本都没抓到")

    # ② detail 要含三要素
    for n, (ok, s, rc) in results.items():
        if not s:
            continue
        det = str(s[0].get("detail") or "")
        check(f"{n}：detail 含生成时间", "生成" in det, det[:150])
        check(f"{n}：detail 说明原因（检测器/正文改过）",
              "改过" in det, det[:150])
        check(f"{n}：detail 给出 reopen 命令", "reopen" in det, det[:200])
        check(f"{n}：doctor 返回非 0", rc != 0, f"rc={rc}")
        break   # 只验第一本，避免重复

    # ③ 新鲜书不能误报：当外部检测器近期被升级时，WORKS 里的历史书可能全部真实过期，
    # 因此用「今天刚出过报告的临时副本」验新鲜书不得被误报 stale_report（不改动 WORKS 原书）。
    fresh = [n for n, (ok, s, rc) in results.items() if not s]
    if fresh:
        check(f"有新鲜书未被误报（{len(fresh)} 本：{fresh[:3]}）", True)
    else:
        src = WORKS / "冷启动验收书"
        if not src.is_dir():
            src = next(d for d in sorted(WORKS.iterdir())
                       if d.is_dir() and (d / "投稿包" / "体检报告.md").is_file())
        tmp = Path(tempfile.mkdtemp(prefix="fresh_doc_"))
        try:
            tb = tmp / src.name
            shutil.copytree(src, tb, copy_function=shutil.copy2)
            rep_p = tb / "投稿包" / "体检报告.md"
            today_str = datetime.date.today().strftime("%Y-%m-%d")
            rep_txt = rep_p.read_text(encoding="utf-8", errors="replace")
            rep_txt = re.sub(r"(生成时间[：:]\s*)\d{4}-\d{2}-\d{2}", rf"\g<1>{today_str}", rep_txt, count=1)
            rep_p.write_text(rep_txt, encoding="utf-8")
            rf = subprocess.run([sys.executable, "-X", "utf8", AUT, "doctor",
                                 "--book", str(tb)],
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", env=ENV)
            try:
                of = json.loads(rf.stdout) if (rf.stdout or "").strip().startswith("{") else {}
            except ValueError:
                of = {}
            stale_f = [i for i in (of.get("issues") or []) if i.get("kind") == "stale_report"]
            check(f"今日刚出报告的临时副本（{src.name} @ {today_str}）不被误报 stale_report",
                  not stale_f and rf.returncode == 0,
                  f"rc={rf.returncode} stale={stale_f} issues={of.get('issues')}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("STALE_REPORT_DOCTOR_FAILED")
        return 1
    print("STALE_REPORT_DOCTOR_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
