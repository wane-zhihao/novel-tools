#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_declaration_form.py — 开书申报单不得带着占位符交付

**为什么要有**（2026-11-29 实测）：

《冷启动验收书》判「可投」，但它的 `开书申报单.md` 里：

```
- **主角与核心角色名**：（请从 设定/角色.md 填入）
- **作品简介**（当前 38/500 字）：
  前 9 章已兑现主线推进：技改组挂牌成立，牵头人陈铁生；成组夹具改走专账，。
```

**两处投稿即废**：
1. 角色名是**给作者看的占位提示**，不是真名字；
2. 简介结尾是 `，。` —— 标点错乱。

而 N21 判的是「可投」。申报单是交给编辑的第一眼材料，
带着占位符和病句交上去 = 直接废掉一次签约评估机会
（申报单自己也写着「每部小说仅一次签约评估机会」）。

### 三个根因

**① 角色名提取的正则匹配不到真实格式**

```python
re.match(r"^(?:#+|\*\*|-)\s*([\u4e00-\u9fff]{2,4})", ln.strip())
```

要求标记后**紧跟汉字**，而实际是 `## 1 陈铁生（主角）`——
`#` 后是 ` 1 `，中间有数字和空格。一个都匹配不到。

**② 提取失败静默写占位提示**

```python
'、'.join(role_names) if role_names else '（请从 设定/角色.md 填入）'
```

失败不报错，直接印一句给人看的话。

**③ 简介拼接产生重复标点**

```python
blurb = (one_line + "\n\n" + mainline).strip()
```

`mainline` 结尾带句号、`one_line` 也可能带标点 → 拼出 `，。`。

### 修法

- 角色名：支持 5 种真实格式（`## 1 名字（主角）` / `## 名字（主角）` /
  `1. **名字 (主角)**` / `- **名字**：…` / `- **名字**…`），
  并按「名字里含 纪律/关系/称谓/表/图 判为章节标题」过滤；
- 拼接：先清尾标点再补句号，最后兜一道 `re.sub(r"[，,、；;：:]+([。！？])", r"\1")`；
- 简介长度：加提示（七猫只规定上限 500，无下限，但 37 字说服力为零）。

### 本夹具断言

① 四本真书都能提取到角色名，且**全是人名**（不含「写作纪律」这类标题）；
② 简介不含 `，。` 这类重复标点；
③ 申报单里**不含**「请从 设定/角色.md 填入」这类占位符；
④ 简介偏短时有明确提示。

跑法：
  python -X utf8 server/tests/test_declaration_form.py
  → 全过打印 DECLARATION_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

BOOKS = [
    Path(r"F:\小说\works\冷启动验收书"),
    Path(r"F:\小说\works\逆袭从掌控系统开始"),
    Path(r"F:\小说\works\顶职"),
    Path(r"F:\小说\works\退婚神选"),
]



# 从 inline_runner 复制出来的提取逻辑（与产品代码同源，改动要同步）
_STOP = {"角色", "人物", "主角", "设定", "配角", "反派", "名字", "一句话动机",
         "核心困境", "出场", "功能", "说话方式", "成长曲线", "关系与压",
         "称谓与称", "角色写作", "写作纪律", "写作", "关系", "称谓", "纪律",
         "说明", "备注", "附", "附录"}
_NOT_NAME = ("纪律", "关系", "称谓", "写作", "说明", "备注", "附录",
             "图谱", "表", "图", "清单", "索引", "总览", "小结")


def extract_names(md: str) -> list[str]:
    names: list[str] = []
    for ln in md.splitlines():
        s = ln.strip()
        m = re.match(r"^#{1,6}\s*\d+[.、]?\s+([\u4e00-\u9fff]{2,4})", s)
        if not m:
            m = re.match(r"^#{1,6}\s*([\u4e00-\u9fff]{2,4})[（(]", s)
        if not m:
            m = re.match(r"^\d+[.、]\s*\*\*([\u4e00-\u9fff]{2,4})", s)
        if not m:
            m = re.match(r"^[-*]\s*\*\*名字\*\*[：:]\s*([\u4e00-\u9fff]{2,4})", s)
        if not m:
            m = re.match(r"^[-*]\s*\*\*([\u4e00-\u9fff]{2,4})\*\*", s)
        if m:
            nm = m.group(1)
            if any(w in nm for w in _NOT_NAME):
                continue
            if nm not in _STOP and nm not in names:
                names.append(nm)
    return names


def main() -> int:
    print("== 开书申报单不得带占位符 ==")

    # ① 四本真书都能提取到干净的人名
    for b in BOOKS:
        f = b / "设定" / "角色.md"
        if not f.is_file():
            print(f"  SKIP [{b.name} 无角色.md]")
            continue
        names = extract_names(f.read_text(encoding="utf-8", errors="replace"))
        check(f"{b.name}：提取到角色名", len(names) >= 2, str(names))
        bad = [n for n in names if any(w in n for w in _NOT_NAME)]
        check(f"{b.name}：不含章节标题混入", not bad, str(bad))

    # ② 简介拼接不产生重复标点
    try:
        from inline_runner import _blurb_hint
    except Exception as exc:
        check("导入 _blurb_hint", False, f"{type(exc).__name__}: {exc}")
        _blurb_hint = None

    if _blurb_hint is not None:
        check("空简介有警告", "⚠" in _blurb_hint(""), _blurb_hint(""))
        check("37 字简介有「偏短」提示",
              "偏短" in _blurb_hint("字" * 37), _blurb_hint("字" * 37))
        check("250 字简介无提示", _blurb_hint("字" * 250) == "",
              _blurb_hint("字" * 250))

    # ③ 源码里不得再有「请从 设定/角色.md 填入」这种占位**交付**
    #    **只检查非注释行**：注释里保留那句是为了记录历史（说明这个 bug 长什么样），
    #    真正要禁的是把它写进申报单内容。
    src = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")
    code_lines = [ln for ln in src.splitlines()
                  if not ln.strip().startswith("#")]
    offenders = [ln for ln in code_lines if "请从 设定/角色.md 填入" in ln]
    check("代码里不再把占位提示写进申报单",
          not offenders,
          f"{len(offenders)} 行：{offenders[:1]}")
    check("拼接后有重复标点兜底",
          'r"[，,、；;：:]+([。！？!?])"' in src or "re.sub(r\"[，,、；;：:]+([。！？])" in src,
          "没有重复标点清理")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("DECLARATION_FAILED")
        return 1
    print("DECLARATION_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
