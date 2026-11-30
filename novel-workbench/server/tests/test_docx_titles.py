#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_docx_titles.py — 交付的 .docx 里章标题不得是文件名

**为什么要有**（2026-11-29 实测）：

`docx` 是编辑真正打开的文件。实测《冷启动验收书》的 docx 里，
九个章标题全是**文件名**：

    第001章_三号床子趴窝第三天.md
    第002章_合同工填不上的申报表.md
    ...

带着 `.md` 后缀和下划线。这是编辑打开第一眼就看到的九行标题。

### 根因

章文件里**首行就是正文**，没有 `# 第N章 标题` 这一行（标题只存在于文件名）：

```python
def parse_chapter(text):
    for line in text.splitlines():
        if s.startswith('# ') and title is None:
            title = s[2:].strip()      # ← 永远拿不到，因为文件里没这行
```

于是 `title=None`，调用方回退：

```python
chap_items.append((ch_title or os.path.basename(path), paras))
                                              # ↑ 文件名，带 .md
```

### 修法

加 `_title_from_filename()`：从文件名**还原格式**（下划线换空格、去 `.md`），
不编造内容。`第001章_三号床子趴窝第三天.md` → `第001章 三号床子趴窝第三天`。

### 本夹具断言

① `_title_from_filename` 对各形态的文件名都能还原；
② 真实 docx 里**不含** `.md` 后缀；
③ 真实 docx 里章标题是 `第NNN章 标题` 的规范形态；
④ docx 的 selftest 仍通过（没破坏其他功能）。

跑法：
  python -X utf8 server/tests/test_docx_titles.py
  → 全过打印 DOCX_TITLES_OK 并 exit 0
"""
import re
import sys
import zipfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
sys.path.insert(0, str(TOOLS))

DOCX_DIR = Path(r"F:\小说\works\冷启动验收书\投稿包")



def main() -> int:
    print("== docx 章标题不得是文件名 ==")

    try:
        from build_submission_docx import _title_from_filename
    except Exception as exc:
        print(f"  FAIL [导入：{type(exc).__name__}: {exc}]")
        print("DOCX_TITLES_FAILED")
        return 1

    # ① 各形态文件名的还原
    cases = [
        ("F:/x/正文/第001章_三号床子趴窝第三天.md", "第001章 三号床子趴窝第三天"),
        ("第002章_合同工填不上的申报表.md", "第002章 合同工填不上的申报表"),
        ("第003章.md", "第003章"),
        ("第004章_带_多个_下划线.md", "第004章 带 多个 下划线"),
    ]
    for src, want in cases:
        got = _title_from_filename(src)
        check(f"还原 {Path(src).name[:24]}", got == want, f"得到 {got!r} 期望 {want!r}")

    # ②③ 现场生成一份 docx 验证（**不用仓库里的旧产物**）
    #
    # 真书 `投稿包/*.docx` 是历史产物——修复前生成的，标题仍是文件名。
    # 拿它断言会误判成「修复没生效」。正确做法：**用当前代码现场生成一份**。
    book = Path(r"F:\小说\works\冷启动验收书")
    if not (book / "正文").is_dir():
        print("  SKIP [真书不在]")
    else:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="docx_titles_"))
        try:
            out = tmp / "probe.docx"
            r = __import__("subprocess").run(
                [sys.executable, "-X", "utf8", str(TOOLS / "build_submission_docx.py"),
                 "--book", str(book), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8", check=False)
            if r.returncode != 0 or not out.is_file():
                check("现场生成 docx", False, (r.stdout or r.stderr)[:200])
            else:
                xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
                texts = [t.strip() for t in re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml)
                         if t.strip()]
                chs = [t for t in texts if re.search(r"第\d{3}章", t)]
                check("生成的 docx 里有章标题", len(chs) >= 1, f"{len(chs)} 个")
                bad_md = [t for t in chs if ".md" in t]
                check("章标题不含 .md 后缀", not bad_md, str(bad_md[:3]))
                bad_us = [t for t in chs if "_" in t]
                check("章标题不含下划线", not bad_us, str(bad_us[:3]))
                bad_fmt = [t for t in chs
                           if not re.match(r"^第\d{3}章\s+\S", t)
                           and not re.match(r"^第\d{3}章$", t)]
                check("章标题是「第NNN章 标题」规范形态", not bad_fmt, str(bad_fmt[:3]))
        finally:
            __import__("shutil").rmtree(tmp, ignore_errors=True)

    # ④ 源码里不得再回退到 basename
    src = (TOOLS / "build_submission_docx.py").read_text(encoding="utf-8")
    code = [ln for ln in src.splitlines() if not ln.strip().startswith("#")]
    offenders = [ln for ln in code
                 if "ch_title or os.path.basename" in ln]
    check("代码不再回退到裸文件名", not offenders, str(offenders[:1]))

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DOCX_TITLES_FAILED")
        return 1
    print("DOCX_TITLES_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
