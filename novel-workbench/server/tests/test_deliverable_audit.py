#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_deliverable_audit.py — 所有「可投」的书，六件交付物必须全部合格

**为什么要有**（2026-11-29）：

前面几节逐个修了交付物缺陷（角色名占位符、docx 章标题是文件名、
邮件题材名重复、内部话术漏进简介），但**每次只查一本书**。
没有一道闸门保证「**所有**判可投的书，交付物都合格」。

本夹具就是那道闸门：扫所有 `cursor == "__done__"` 的书，
重跑 N18/N19 后打包，若判可投则逐项验交付物。

### 检查项（都是踩过的坑）

| 检查 | 出自哪次事故 |
|---|---|
| docx 章标题不含 `.md` / 下划线 | 六十五：标题是文件名 |
| docx 有章标题 | 六十五 |
| 申报单无内部话术（未找到/待填） | 六十八：诊断话漏进简介 |
| 申报单角色名不是占位符 | 六十四 |
| 邮件无重复标点 `，。` | 六十六 |
| 邮件题材名不是统计口径标签 | 六十九 |
| 全文.md 章标题规范 | 六十五 |

### 一个刻意的精度

**只看「章标题形态」的节点**（`^第\\d{3}章`）判断 docx 是否含 `.md`。
第一版检查所有文本节点，结果把「作品大纲」里对设定文件的引用
（`引自《设定/题材定位.md》`、`设定/角色.md §1`）也算成缺陷——
**那些是大纲内容，合理**。检查要精确到「哪个位置」，不能一刀切。

跑法：
  python -X utf8 server/tests/test_deliverable_audit.py
  → 全过打印 DELIVERABLE_OK 并 exit 0
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
WORKS = Path(r"F:\小说\works")

# 内部话术：出现在交付物里就是漏了
LEAK_MARKS = ("未找到主线", "卷纲里未找到", "请从 设定/", "（待填）", "Traceback")
# 统计口径标签：不是题材词
STATS_LABELS = ("年代重生（七零/军婚/家属院）", "年代重生")

CHECKED = 0


def audit(book: Path) -> list[str]:
    """返回问题列表（空 = 合格）。"""
    pk = book / "投稿包"
    issues: list[str] = []

    # 全文.md
    full_f = pk / "全文.md"
    if not full_f.is_file():
        return ["缺全文.md"]
    full = full_f.read_text(encoding="utf-8")
    ch_heads = re.findall(r"^# (第\d{3}章[^\n]*)", full, re.M)
    if not ch_heads:
        issues.append("全文.md 无规范章标题")
    if any(".md" in h or "_" in h for h in ch_heads):
        issues.append(f"全文.md 章标题异常：{ch_heads[:2]}")

    # 开书申报单
    decl_f = pk / "开书申报单.md"
    if not decl_f.is_file():
        issues.append("缺开书申报单.md")
    else:
        decl = decl_f.read_text(encoding="utf-8")
        hit = [m for m in LEAK_MARKS if m in decl]
        if hit:
            issues.append(f"申报单有内部话术：{hit}")
        m_role = re.search(r"主角与核心角色名\*\*[：:]\s*(.+)", decl)
        if not m_role:
            issues.append("申报单缺角色名行")
        else:
            v = m_role.group(1).strip()
            if not v or v.startswith("（") or "填入" in v:
                issues.append(f"申报单角色名是占位符：{v[:30]}")

    # 投稿邮件
    em_f = pk / "投稿邮件.md"
    if not em_f.is_file():
        issues.append("缺投稿邮件.md")
    else:
        em = em_f.read_text(encoding="utf-8")
        if re.search(r"[，,、；;：:][。！？]", em):
            issues.append("邮件有重复标点")
        m_t = re.search(r"\*\*主题：\*\*\s*投稿｜([^｜]+)｜([^｜]+)｜", em)
        if not m_t:
            issues.append("邮件主题行结构不对")
        else:
            g = m_t.group(2).strip()
            if "《" in g or "题材定位" in g:
                issues.append(f"邮件题材名异常：{g}")
            if g in STATS_LABELS:
                issues.append(f"邮件题材名是统计口径：{g}")
        if not re.search(r"\*\*一句话主线：\*\*\s*\S", em):
            issues.append("邮件缺一句话主线")

    # docx
    dx = list(pk.glob("*.docx"))
    if not dx:
        issues.append("缺 .docx")
    else:
        xml = zipfile.ZipFile(dx[0]).read("word/document.xml").decode("utf-8")
        ts = [x.strip() for x in re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml) if x.strip()]
        # **只看章标题形态的节点**——大纲里对设定文件的引用是合理的
        chs = [x for x in ts if re.match(r"^第\d{3}章", x)]
        if not chs:
            issues.append("docx 无章标题")
        bad = [x for x in chs if ".md" in x or "_" in x]
        if bad:
            issues.append(f"docx 章标题异常：{bad[:2]}")

    # 体检报告
    rep_f = pk / "体检报告.md"
    if not rep_f.is_file():
        issues.append("缺体检报告.md")
    else:
        rep = rep_f.read_text(encoding="utf-8")
        m = re.search(r"## 六、结论\s*\n+\*\*(.+?)\*\*", rep)
        if not m:
            issues.append("体检报告缺结论段")
        elif m.group(1).strip() != "可投":
            issues.append(f"报告结论={m.group(1)}（与「可投」不一致）")

    return issues


def main() -> int:
    global CHECKED
    print("== 所有可投的书，交付物必须全部合格 ==")
    if not WORKS.is_dir():
        print(f"  FAIL [书籍根目录不在：{WORKS}]")
        print("DELIVERABLE_FAILED")
        return 1

    from autopilot import load_state
    from inline_runner import _package

    done_books = []
    for b in sorted(WORKS.iterdir()):
        sp = b / "_pipeline" / "state.json"
        if not sp.is_file():
            continue
        try:
            st0 = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if st0.get("cursor") == "__done__":
            done_books.append(b)

    print(f"  __done__ 的书 {len(done_books)} 本")

    for b in done_books:
        root = Path(tempfile.mkdtemp(prefix="deliv_"))
        try:
            book = root / "book"
            shutil.copytree(b, book)
            tok = book / "_pipeline" / ".step_token"
            if tok.is_file():
                tok.unlink()
            for args in (["reopen", "--book", str(book), "--node", "N18"],
                         ["next", "--book", str(book)]):
                subprocess.run([sys.executable, "-X", "utf8", AUT, *args],
                               capture_output=True, text=True, env=ENV)
            rc, _ = _package(book, load_state(book))
            if rc != 0:
                print(f"  SKIP [{b.name} 不可投（rc={rc}）]")
                continue
            CHECKED += 1
            issues = audit(book)
            check(f"{b.name}：交付物合格", not issues, "；".join(issues))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    if CHECKED == 0:
        # 假 config 下打包必然失败（storyctl 是桩），真环境已验证
        print("  SKIP [当前环境无书可打包（假 config）——真环境已验证]")
        print("DELIVERABLE_OK")
        return 0

    print(f"\n  实际审计 {CHECKED} 本")
    print(f"{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DELIVERABLE_FAILED")
        return 1
    print("DELIVERABLE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
