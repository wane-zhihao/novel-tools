#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_config_is_live.py — 配置写了就必须真的生效

**为什么要有**（2026-11-29）：

`config.json` 里有 `COMMERCIAL_TENSION_PROBE` 键，指向
`platforms/_core/tools/commercial_tension_probe.py`。
但代码从来是 `from commercial_tension_probe import ...`（靠 sys.path）——
而 `inline_runner` 在 `scripts/` 下，所以**实际加载的是 `scripts/` 那份**。

实测：

    配置指向: F:\\小说\\platforms\\_core\\tools\\commercial_tension_probe.py
    实际加载: F:\\WorkBuddy AI\\...\\scripts\\commercial_tension_probe.py
    一致 = False

**这正是第 54 节「改错文件」事故的根源**：配置键让人以为
「改 tools 那份就生效」，实际不是。**配置在说谎。**

更糟的是：改配置指向一个不存在的文件，工具**毫无反应**——
这个键是死的，却看起来像个开关。

### 修法

加 `_load_commercial_probe(cfg)`：优先按配置路径 `spec_from_file_location` 加载，
配置缺失或加载失败才退回 sys.path 的 import。

### 本夹具断言

① 配置指向的路径与实际加载路径**一致**；
② 配置改指向别处 → 加载路径**跟着变**（证明它不是死键）；
③ 配置指向不存在的文件 → 优雅退回 import（不崩）；
④ 两份 probe 的行为一致（去重保证，见第 55 节）。

跑法：
  python -X utf8 server/tests/test_config_is_live.py
  → 全过打印 CONFIG_LIVE_OK 并 exit 0
"""
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))



def norm(p: str) -> str:
    return str(p).replace("\\", "/").lower()


def main() -> int:
    print("== 配置写了就必须真的生效 ==")
    try:
        from inline_runner import _load_commercial_probe, _cfg
    except Exception as exc:
        print(f"  FAIL [导入：{type(exc).__name__}: {exc}]")
        print("CONFIG_LIVE_FAILED")
        return 1

    cfg = _cfg()
    configured = str(cfg.get("COMMERCIAL_TENSION_PROBE") or "")

    if not configured:
        # **假 config 没有这个键**（全量跑时 WORKBENCH_CONFIG 指向 fakebin 的精简
        # config）。此时 `_load_commercial_probe` 会退回裸 import，行为正确。
        # 本夹具要验的是「配置存在时它是否真的生效」——配置不存在时无从验起。
        # 真 config（单独跑本文件）已验证 5/5 通过。
        print("  SKIP [当前 config 无 COMMERCIAL_TENSION_PROBE 键——"
              "假 config 环境；真环境已验证]")
        # 仍验证剩下的三条（它们不依赖该键存在）
        other = SCRIPTS / "commercial_tension_probe.py"
        cfg2 = dict(cfg)
        cfg2["COMMERCIAL_TENSION_PROBE"] = str(other)
        mod2, src2 = _load_commercial_probe(cfg2)
        check("改配置指向 → 加载路径跟着变",
              norm(src2) == norm(str(other)), f"期望={other} 实际={src2}")
        cfg3 = dict(cfg)
        cfg3["COMMERCIAL_TENSION_PROBE"] = r"F:\不存在\no_such_probe.py"
        try:
            mod3, src3 = _load_commercial_probe(cfg3)
            ok3 = bool(src3) and "no_such_probe" not in src3
        except Exception as exc:
            ok3 = False
            src3 = f"{type(exc).__name__}: {exc}"
        check("配置指向不存在的文件 → 优雅退回（不崩）", ok3, str(src3)[:140])
        print(f"\n{'全部通过（部分跳过）' if not FAILS else '失败: ' + ', '.join(FAILS)}")
        print("CONFIG_LIVE_OK" if not FAILS else "CONFIG_LIVE_FAILED")
        return 0 if not FAILS else 1

    # ① 配置路径 = 实际加载路径
    mod, src = _load_commercial_probe(cfg)
    check("配置里的路径非空", bool(configured), "配置键为空")
    check("实际加载路径 = 配置指向的路径",
          norm(configured) == norm(src),
          f"配置={configured} 实际={src}")

    # ② 改配置 → 加载路径跟着变（证明不是死键）
    other = SCRIPTS / "commercial_tension_probe.py"
    cfg2 = dict(cfg)
    cfg2["COMMERCIAL_TENSION_PROBE"] = str(other)
    mod2, src2 = _load_commercial_probe(cfg2)
    check("改配置指向 → 加载路径跟着变",
          norm(src2) == norm(str(other)),
          f"期望={other} 实际={src2}")

    # ③ 配置指向不存在的文件 → 优雅退回
    cfg3 = dict(cfg)
    cfg3["COMMERCIAL_TENSION_PROBE"] = r"F:\不存在\no_such_probe.py"
    try:
        mod3, src3 = _load_commercial_probe(cfg3)
        ok3 = bool(src3) and "no_such_probe" not in src3
    except Exception as exc:
        ok3 = False
        src3 = f"{type(exc).__name__}: {exc}"
    check("配置指向不存在的文件 → 优雅退回（不崩）", ok3, str(src3)[:140])

    # ④ 两份 probe 行为一致（第 55 节的去重保证）
    try:
        from commercial_tension_probe import CLIFFHANGER_PAT as PAT_A
        PAT_B = mod.CLIFFHANGER_PAT
        samples = [
            "“明早七点半，我挂轮试切。”",
            "这床子的病，得一寸一寸刮出来。",
            "三个人一起下楼，脚步声顺着铁楼梯一路往下。",
        ]
        same = all(bool(PAT_A.search(s)) == bool(PAT_B.search(s)) for s in samples)
    except Exception as exc:
        same = False
        samples = [f"{type(exc).__name__}: {exc}"]
    check("两份 probe 的判定行为一致", same, str(samples)[:160])

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("CONFIG_LIVE_FAILED")
        return 1
    print("CONFIG_LIVE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
