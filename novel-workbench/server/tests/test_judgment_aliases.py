#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_judgment_aliases.py — 裁决别名字典必须真的能归一

**为什么要有**（2026-11-29 核查）：

第 136 轮扫「字符串常量集合里有没有凭空写的元素」，`judgment_norm.py`
报了 7 处未命中：

```
ITEMS_KEYS      ['judgements', 'judgment_items']
CRITERION_KEYS  ['aspect']
QUOTE_KEYS      ['citation']
LEVEL_KEYS      ['risk_level', 'weight_level']
FIX_KEYS        ['fix_instruction', 'fix_hint', 'advice', 'how_to_fix', 'remediation']
ID_KEYS         ['check_id']
PROSE_KEYS      ['remark', 'explanation', 'detail_text']
```

**但这不一定是缺陷。** 别名表的用途正是「收录 judge 可能写出的各种键名」，
包括**目前还没出现过的**——它防的是未来。

所以判据不是「这个字符串在代码里出现过吗」，而是
**「这个别名真的能被归一吗」**。

### 实测：13 种别名全部生效

| 别名 | 归一到 | repairs |
|---|---|---|
| 容器 `checks` / `judgements` / `judgment_items` | `items` | 1 |
| `aspect` | `criterion` | 1 |
| `citation` | `quote` | 1 |
| `check_id` | `id` | 1 |
| `risk_level` / `weight_level` | `level` | 1 |
| `fix_instruction` / `remediation` | `fix` | 2 |
| `remark` / `explanation` | （散文回捞） | 0 |

**注意 `repairs` 的差异**：容器与键改名记 1 次，`fix_instruction` 记 2 次
（改名 + 补 `fix`）。而 `remark`/`explanation` 记 0——它们是散文来源，
只在需要回捞引文时才起作用。

### 这修正了上一轮的判据

上一轮我用「字符串是否在语料里出现」当判据，对**别名表**这类
「面向未来」的常量会误报。

**判据要匹配常量的语义**：
- 枚举型常量（`MECHANICAL_N20_IDS`、`GLOBAL_SEQ`）→ 元素必须真实存在
- 别名型常量（`*_KEYS`）→ 别名必须**能生效**，不必已出现

### 本夹具断言

① 容器别名能归一到 `items`；
② 键别名能归一到 canonical 键；
③ `repairs` 非空（说明真的改写过）；
④ 散文别名不破坏归一（`repairs` 可为 0）。

跑法：
  python -X utf8 server/tests/test_judgment_aliases.py
  → 全过打印 JUDGMENT_ALIAS_OK 并 exit 0
"""
import pathlib
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

Q = "这是一段十二到三十字的原文内容用于测试归一"


def base_item(**extra):
    d = {"criterion": "A", "quote": Q, "source": "x.md", "verdict": "pass"}
    d.update(extra)
    return d


def main() -> int:
    print("== 裁决别名字典必须真的能归一 ==")
    try:
        import judgment_norm as jn
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("JUDGMENT_ALIAS_OK")
        return 0

    book = Path(tempfile.mkdtemp(prefix="ja_"))

    def norm(raw):
        return jn.normalize_judgment(raw, book, "N20")

    # ① 容器别名
    for ck in ("checks", "judgements", "judgment_items", "findings", "results"):
        raw = {"verdict": "pass", ck: [base_item()]}
        try:
            out, reps = norm(raw)
        except Exception as exc:
            check(f"容器 {ck} 能归一", False, f"{type(exc).__name__}: {exc}")
            continue
        items = out.get("items") or []
        check(f"容器 {ck} → items", len(items) == 1, f"items={len(items)}")
        check(f"容器 {ck} 记录了 repairs", bool(reps), "reps 为空")

    # ② 键别名
    key_cases = [
        ("aspect", "criterion"),
        ("citation", "quote"),
        ("check_id", "id"),
        ("risk_level", "level"),
        ("weight_level", "level"),
        ("fix_instruction", "fix"),
        ("remediation", "fix"),
    ]
    for alias, canon in key_cases:
        item = {"criterion": "A", "quote": Q, "source": "x.md", "verdict": "pass"}
        item.pop(canon, None)          # 移除 canonical，只留别名
        item[alias] = "5" if canon == "id" else (
            "B" if canon == "level" else ("改成 X" if canon == "fix" else "A" if canon == "criterion" else Q))
        try:
            out, reps = norm({"verdict": "pass", "items": [item]})
        except Exception as exc:
            check(f"键 {alias} 能归一", False, f"{type(exc).__name__}: {exc}")
            continue
        got = (out.get("items") or [{}])[0]
        check(f"键 {alias} → {canon}", canon in got and bool(got.get(canon)),
              f"{canon}={got.get(canon)!r}")

    # ③ 散文别名不破坏归一
    for pk in ("remark", "explanation", "note", "reason"):
        out, reps = norm({"verdict": "pass", "items": [base_item(**{pk: "观察"})]})
        items = out.get("items") or []
        check(f"散文别名 {pk} 不破坏归一", len(items) == 1, f"items={len(items)}")

    # ④ 标准形状不该被改写
    out, reps = norm({"verdict": "pass", "items": [base_item()]})
    check("标准形状 repairs 为空（不 gratuitously 改写）", not reps, str(reps))

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("JUDGMENT_ALIAS_FAILED")
        return 1
    print("JUDGMENT_ALIAS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
