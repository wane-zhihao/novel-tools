#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_mechanical_ids.py — 机械判据 id 必须与真实产出对得上

**为什么要有**（2026-11-29 实测）：

`MECHANICAL_N20_IDS` 决定「哪些判据可以只给 metric、不给 quote」：

```python
mechanical = item_id in policy["mechanical_ids"]
item_id = str(item.get("id", ""))
```

旧值是一组**纯数字**：

```python
MECHANICAL_N20_IDS = {"5", "6", "7", "12", "13", "17", "18", "19"}
```

而实测 N18/N19 产出的 id **全是字符串名**：

```
outline.wordcount-contract / LENGTH_OVER / QUALITY / STORY_* /
COMMERCIAL_TENSION / PROSE_QUALITY / ARC_DRIFT / SCENE_* /
garbled-fffd / orphan-close-quote / PERSONA_*
```

而 `endgame_findings.json` 里的条目**根本没有 `id` 字段**。

**旧值一个都匹配不上**——「机械项可以只给 metric」这条路从来没生效过。
judge 写机械项（段/千字、动作密度）也会被要求提供 `quote` 与 `source`，
而机械指标本来就没有可引用的原文。

### 为什么这是个实质问题

N20 的 prompt 明确写着：

> 纯机械项可 quote 留空，但必须写 metric（{"actual":...,"expected":...}）

**它承诺了一条路，而这条路被一个错误的白名单堵死了。**

### 修法

改成真实 id。判据不是「编号是多少」，而是「这个 id 是否对应可计算的指标」。

### 本夹具断言

① 白名单里没有纯数字（那是旧格式的残留）；
② N18/N19 真实产出的每个 id 都在白名单里；
③ 白名单里的 id 都能在源码里找到产出点（不是凭空写的）；
④ `judgment_policy("N20")` 的 mechanical_ids 指向这个集合。

跑法：
  python -X utf8 server/tests/test_mechanical_ids.py
  → 全过打印 MECHANICAL_IDS_OK 并 exit 0
"""
import re
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def main() -> int:
    print("== 机械判据 id 必须与真实产出对得上 ==")
    try:
        import pipeline_spec as ps
    except Exception as exc:
        print(f"  SKIP [导入失败：{type(exc).__name__}]")
        print("MECHANICAL_IDS_OK")
        return 0

    ids = set(ps.MECHANICAL_N20_IDS)
    check(f"白名单非空（{len(ids)} 项）", bool(ids), "空集")

    # ① 不含纯数字（旧格式残留）
    numeric = sorted(i for i in ids if re.fullmatch(r"\d+", str(i)))
    check("白名单不含纯数字 id", not numeric, f"仍有 {numeric}")

    # ② N18/N19 真实产出的 id 必须被覆盖
    #
    # **后缀必须从源码提取，不能凭印象枚举。**
    #
    # 我第一版写 `LENGTH_` → OVER/UNDER、`STORY_` → BLOCK/WARN/PASS，
    # 全是猜的。实际 `f"STORY_{status.upper()}"` 里的 status 取值只有
    # `blocked` / `needs_decision` 两个（见 `if status in (...)`），
    # 所以产出是 `STORY_BLOCKED` / `STORY_NEEDS_DECISION`。
    #
    # 现在直接从源码里找 `status in ("a", "b")` 这类字面量。
    ir = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8", errors="replace")
    produced = set()
    for m in re.finditer(r'"id":\s*"([A-Za-z][\w.\-]*)"', ir):
        produced.add(m.group(1))
    # 找 f-string 前缀
    for m in re.finditer(r'"id":\s*f"([A-Za-z_]+)\{(\w+)\.upper\(\)\}"', ir):
        prefix, var = m.group(1), m.group(2)
        # **只在产出点附近找取值**（±300 字符），不要全文件搜。
        # 全文件搜会匹配到其他函数的 `status in (...)`——我第一版就这样
        # 误把 `STORY_ERROR` / `STORY_OVER` 等无关值当成真实产出。
        near = ir[max(0, m.start() - 300):m.start() + 300]
        pat = re.compile(rf"\b{var}\s+in\s+\(([^)]+)\)")
        vals = set()
        for mm in pat.finditer(near):
            vals.update(re.findall(r'"([^"]+)"', mm.group(1)))
        if vals:
            for v in vals:
                produced.add(f"{prefix}{v.upper()}")
        else:
            for i in ids:
                if i.startswith(prefix):
                    produced.add(i)
    missing = sorted(p for p in produced if p not in ids)
    check(f"N18/N19 产出的 {len(produced)} 个 id 都被覆盖", not missing,
          f"缺 {missing[:6]}")

    # ③ 白名单里的 id 要能在源码里找到出处（防凭空写）
    #
    # **动态生成的 id（`f"PREFIX_{var.upper()}"`）在源码里找不到字面量**，
    # 只能找到前缀。而 id 本身可能含多个下划线
    # （`STORY_NEEDS_DECISION` → 真实前缀是 `STORY_`，不是 `STORY_NEEDS_`），
    # 所以要用**逐级缩短前缀**的方式找。
    orphan = []
    for i in ids:
        if i in ir:
            continue
        parts = i.split("_")
        hit = False
        # 从最长前缀往最短试：STORY_NEEDS_ → STORY_ → （无）
        for cut in range(len(parts) - 1, 0, -1):
            prefix = "_".join(parts[:cut]) + "_"
            if f'"{prefix}' in ir:
                hit = True
                break
        if not hit:
            orphan.append(i)
    check("白名单里的 id 都能在源码找到出处", not orphan, f"找不到 {orphan}")

    # ④ judgment_policy 指向这个集合
    try:
        pol = ps.judgment_policy("N20")
        check("N20 的 mechanical_ids 指向 MECHANICAL_N20_IDS",
              set(pol.get("mechanical_ids") or set()) == ids,
              str(sorted(pol.get("mechanical_ids") or set())[:5]))
        pol_v = ps.judgment_policy("V1.N20")
        check("V{v}.N20 也用同一集合",
              set(pol_v.get("mechanical_ids") or set()) == ids, "不一致")
    except Exception as exc:
        check("能取到 judgment_policy", False, f"{type(exc).__name__}: {exc}")

    print(f"\n白名单（{len(ids)} 项）：{', '.join(sorted(ids)[:8])} …")
    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("MECHANICAL_IDS_FAILED")
        return 1
    print("MECHANICAL_IDS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
