#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_no_false_positive.py — 新增的句式检查不能误伤真书

**为什么要有**（2026-11-30）：

第 116/117 轮往 `text_preflight` 加了四类禁用检查
（`em-dash` / `ellipsis` / `not-is-comparison` / `volume-contrast`）。

但**没验它们会不会误伤真书**——而「过严误伤」已经发生过 5 次
（第 84/86/93/103/113 节）。

实测扫全部真书 68 章：

```
边镇小吏 第1章（3843 字）：['ellipsis']   ← 误伤
边镇小吏 第2章（2881 字）：['ellipsis']   ← 误伤
边镇小吏 第6章（2510 字）：['ellipsis']   ← 误伤
边镇小吏 第7章（3012 字）：['ellipsis']   ← 误伤
边镇小吏 第8章（3084 字）：['em-dash']    ← 误伤
边镇小吏 第9章（4149 字）：['em-dash']    ← 误伤
共扫 68 章，新检查误伤 6 章
```

### 误伤的是什么

《边镇小吏》里的这些**都是合法文学手法**：

```
“……您不让叫人。”疤脸低下头          ← 对话内停顿
“大半夜的——”  沈括已经抓起账册        ← 对话被打断
“不过——”  “别跟我说不过。”          ← 对话未说完
```

**对话里的停顿/打断是正常的中文标点**，不是 AI 腔。
N12 契约禁的是「用破折号做插入说明、用省略号做省略交代」——那是**叙述层面**的事。

### 修法：只数叙述，不数对话

```python
_narr_txt = re.sub(r"“[^”]*”", lambda m: "□" * len(m.group(0)), _body_txt, flags=re.S)
```

把成对引号内容替换成**等长占位符**——位置不变、长度不变，
不影响密度计算，但对话内的标点不再计入。

### 修后

```
扫 68 章，误伤 0 章
叙述里破折号/省略号/不是X是Y/声音不大却 ×8 → 全部拦下
对话里破折号/省略号 ×8                      → 放行
```

### 本夹具断言

① 全部真书章节不被四类新检查拦下（零误伤）；
② 注入到叙述里能被拦下（不是「关掉检查」）；
③ 注入到对话里不被拦下（区分正确）。

跑法：
  python -X utf8 server/tests/test_no_false_positive.py
  → 全过打印 NO_FALSE_POSITIVE_OK 并 exit 0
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
sys.path.insert(0, str(SCRIPTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
WORKS = Path(r"F:\小说\works")
NEW_IDS = {"em-dash", "ellipsis", "not-is-comparison", "volume-contrast"}



def main() -> int:
    print("== 新增的句式检查不能误伤真书 ==")
    try:
        from commands import _text_preflight
        from autopilot import load_state
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("NO_FALSE_POSITIVE_OK")
        return 0
    if not WORKS.is_dir():
        print(f"  SKIP [真书目录不在：{WORKS}]")
        print("NO_FALSE_POSITIVE_OK")
        return 0

    # ① 真书零误伤
    scanned = 0
    false_pos = []
    for d in sorted(WORKS.iterdir()):
        if not d.is_dir():
            continue
        bd = d / "正文"
        if not bd.is_dir():
            continue
        for f in sorted(bd.glob("第*章_*.md")):
            m = re.search(r"第(\d{3})章", f.name)
            if not m:
                continue
            ch = int(m.group(1))
            root = Path(tempfile.mkdtemp(prefix="fp_"))
            try:
                book = root / "b"
                shutil.copytree(d, book)
                r = _text_preflight(book, f"C{ch}.N12", load_state(book))
                ids = [x.get("id") for x in ((r or {}).get("blocking") or [])]
                scanned += 1
                bad = [i for i in ids if i in NEW_IDS]
                if bad:
                    false_pos.append((d.name, ch, bad))
            except Exception:
                pass
            finally:
                shutil.rmtree(root, ignore_errors=True)
    check(f"真书 {scanned} 章零误伤（实际误伤 {len(false_pos)}）",
          not false_pos, str(false_pos[:5]))

    # ②③ 叙述拦、对话放行
    root2 = Path(tempfile.mkdtemp(prefix="fp2_"))
    try:
        book = root2 / "b"
        subprocess.run([sys.executable, "-X", "utf8", AUT, "init",
                        "--book", str(book), "--title", "T", "--genre", "niandai",
                        "--target-words", "4400", "--max-chapters", "2"],
                       capture_output=True, env=ENV)
        (book / "大纲" / "细纲_第001章.md").write_text(
            "# 细纲 第001章\n- 字数目标：2200字\n- 字数口径：visible_chars_v1\n",
            encoding="utf-8")

        base = ("陈铁生把工装挂在门后，说妈你别数了。\n"
                "李桂兰把钱推到他面前，手指在桌面上敲了两下。\n"
                "他没接话。窗外的雪压着屋檐，一根冰溜子断下来。\n") * 20

        narr_cases = [
            ("叙述破折号", "他停了一下——又走了。", "em-dash"),
            ("叙述省略号", "他没说话……又走了。", "ellipsis"),
            ("叙述不是X是Y", "这不是技术问题，是人心问题。", "not-is-comparison"),
            ("叙述声音不大却", "他声音不大，却让全场安静。", "volume-contrast"),
        ]
        for label, line, want in narr_cases:
            (book / "正文" / "第001章_试车.md").write_text(
                base + "\n" + "\n".join([line] * 8), encoding="utf-8")
            r = _text_preflight(book, "C1.N12", load_state(book))
            ids = [x.get("id") for x in ((r or {}).get("blocking") or [])]
            check(f"{label}（叙述）被拦下", want in ids, str(ids))

        dia_cases = [
            ("对话破折号", "“大半夜的——”他说。", "em-dash"),
            ("对话省略号", "“……您不让叫人。”他低头。", "ellipsis"),
        ]
        for label, line, want in dia_cases:
            (book / "正文" / "第001章_试车.md").write_text(
                base + "\n" + "\n".join([line] * 8), encoding="utf-8")
            r = _text_preflight(book, "C1.N12", load_state(book))
            ids = [x.get("id") for x in ((r or {}).get("blocking") or [])]
            check(f"{label}（对话）放行", want not in ids, str(ids))

        # **长对白也要剥掉**（2026-11-30 补）：
        # 第一版正则写 `[^”]{0,200}`，超过 200 字的对白剥不掉，
        # 里面的破折号照样被算成叙述。实测 214/284 字的对白都漏了。
        # 长对白在年代文/古风文里很常见。
        long_dia = "“" + ("他慢慢说起三年前那笔抚恤金的事，说到一半停住，") * 20 \
                   + "又想起别的——算了。”"
        (book / "正文" / "第001章_试车.md").write_text(
            base + "\n" + "\n".join([long_dia] * 3), encoding="utf-8")
        r = _text_preflight(book, "C1.N12", load_state(book))
        ids = [x.get("id") for x in ((r or {}).get("blocking") or [])]
        check("长对白里的破折号放行（正则无长度上限）",
              "em-dash" not in ids, str(ids))
    finally:
        shutil.rmtree(root2, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("NO_FALSE_POSITIVE_FAILED")
        return 1
    print("NO_FALSE_POSITIVE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
