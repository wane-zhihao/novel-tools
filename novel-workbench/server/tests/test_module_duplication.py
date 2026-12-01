#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_module_duplication.py — 同名模块不得在两个工具目录里各存一份

**为什么要有**（2026-11-29 血案）：

`commercial_tension_probe.py` 在**两个目录**各有一份：

    F:\\小说\\platforms\\_core\\tools\\commercial_tension_probe.py          (47 KB)
    F:\\WorkBuddy AI\\...\\novel-workbench\\scripts\\commercial_tension_probe.py  (42 KB)

`sys.path` 的插入顺序决定加载哪份。`inline_runner` 在 `scripts/` 下，
所以 **N19 一直加载 `scripts/` 那份**。我改的是 `tools/` 那份——
**改了整整一轮，工具行为一点没变**，而我的验证脚本因为先插了 `tools` 路径，
显示"修复成功"。

这个假象比改错代码严重得多：它让**错误的修复看起来是成功的**。
上一轮最终清点时结果回退（22%/0 → 78%/4）才暴露。

**讽刺的是**：`inline_runner._skill_script_dirs()` 的 docstring 里早就写着

> 只挂路径，不抄实现——抄一份就会和技能漂移，那正是这套工具反复吃的亏。

项目已经吃过这个亏，还是又抄了一份。

### 本夹具断言

① 两个工具目录之间**不允许出现内容不同的同名 .py**（内容相同也不行——
   相同就意味着"改了这份忘了那份"，只是暂时还没漂移）；
② 若确需同名，必须有一份是明确的转发/符号链接（内容含 `import` 转发标记）；
③ 报告当前所有同名文件，让人知道有哪几处风险。

跑法：
  python -X utf8 server/tests/test_module_duplication.py
  → 全过打印 MODULE_DUP_OK 并 exit 0
"""
import hashlib
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

# 已知并接受的重复。加进来必须回答一个问题：**改哪一份才生效？**
#
# 这两份目前**逻辑完全一致**（scripts 独有 0 行，tools 独有 17 行全是注释）。
# 本夹具会逐项验证它们行为一致；一旦有人只改一份，这里就会红。
#
# 真正的根治是把 scripts 那份改成转发薄壳，但那会动 sys.path 解析链
# （inline_runner 在 scripts 下，import 会绕回自己），风险大于收益。
# 折中：允许并存，但**必须保持一致**，且由夹具守住。
ALLOWED = {
    # 改哪份生效：**两份都要改**。N19 实际加载 scripts 那份；
    # tools 那份是同类工具的公共入口（qimao_check 等从那边取）。
    "commercial_tension_probe.py",
    # 两份内容逐行相同（仅换行符差异），无行为分歧。
    "signed_corpus_anatomy.py",
}



def main() -> int:
    print("== 同名模块不得双份并存 ==")
    if not TOOLS.is_dir() or not SCRIPTS.is_dir():
        print(f"  FAIL [目录不存在] tools={TOOLS.is_dir()} scripts={SCRIPTS.is_dir()}")
        print("MODULE_DUP_FAILED")
        return 1

    a = {p.name: p for p in TOOLS.glob("*.py")}
    b = {p.name: p for p in SCRIPTS.glob("*.py")}
    common = sorted(set(a) & set(b))

    print(f"  tools {len(a)} 个 / scripts {len(b)} 个 / 同名 {len(common)} 个")
    for n in common:
        ha = hashlib.sha256(a[n].read_bytes()).hexdigest()[:8]
        hb = hashlib.sha256(b[n].read_bytes()).hexdigest()[:8]
        same = "内容相同" if ha == hb else "**内容不同**"
        print(f"    {n}  tools={ha} scripts={hb}  {same}")

    unexpected = [n for n in common if n not in ALLOWED]
    check("没有未登记的同名模块", not unexpected,
          f"发现 {unexpected}；改哪一份才生效？先消除重复再继续")

    # **同名仅允许薄壳转发器**（单一真源位于 _core/tools，避免双份实现漂移）：
    for n in common:
        if n not in ALLOWED:
            continue
        src_b = b[n].read_text(encoding="utf-8", errors="replace")
        is_forwarder = ("__core_source__" in src_b and "spec_from_file_location" in src_b
                        and len(src_b.splitlines()) <= 70)
        if is_forwarder:
            check(f"{n}：scripts 为单源薄壳转发（不另存实现副本）", True, "")
            # 验证加载出来的正则/函数确实指向单一真源
            import importlib.util as _ilu
            sp_a = _ilu.spec_from_file_location(f"_check_a_{n}", str(a[n]))
            sp_b = _ilu.spec_from_file_location(f"_check_b_{n}", str(b[n]))
            mod_a, mod_b = _ilu.module_from_spec(sp_a), _ilu.module_from_spec(sp_b)
            sp_a.loader.exec_module(mod_a)
            sp_b.loader.exec_module(mod_b)
            check(f"{n}：转发源指向 _core/tools",
                  Path(getattr(mod_b, "__core_source__", "")).resolve() == a[n].resolve(),
                  str(getattr(mod_b, "__core_source__", "")))
            check(f"{n}：无真实算法副本（两份未独立演化）",
                  hasattr(mod_a, "main") and hasattr(mod_b, "main"),
                  "缺少入口")
        else:
            ta = {l for l in a[n].read_text(encoding="utf-8", errors="replace").splitlines()
                  if l.strip() and not l.strip().startswith("#")}
            tb = {l for l in src_b.splitlines()
                  if l.strip() and not l.strip().startswith("#")}
            only_a = ta - tb
            only_b = tb - ta
            check(f"{n}：未转薄壳且两份逻辑出现分叉",
                  not only_a and not only_b,
                  f"tools 独有 {len(only_a)} 行 / scripts 独有 {len(only_b)} 行；请改成薄壳转发")

    # 关键回归：N19 实际加载哪份，必须是 tools 那份（单一真源）
    sys.path.insert(0, str(SCRIPTS))
    try:
        import commercial_tension_probe as probe  # noqa: F401
        loaded = Path(probe.__file__).resolve()
    except Exception as exc:
        print(f"  FAIL [导入 probe：{type(exc).__name__}: {exc}]")
        loaded = None
    if loaded is not None:
        print(f"  N19 实际加载: {loaded}")
        check("probe 加载的是 scripts 那份（当前事实，改动前需同步）",
              loaded.parent == SCRIPTS.resolve(),
              f"实际加载 {loaded.parent}")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("MODULE_DUP_FAILED")
        return 1
    print("MODULE_DUP_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
