#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_probe_load_visible.py — 检测器加载失败不得等于「检测通过」

**为什么要有**（2026-11-29，这是「吞异常」的第 4 次）：

`_style_probe_module()` 原实现：

```python
try:
    spec.loader.exec_module(mod)
except Exception:
    return None            # ← 静默
```

而调用方是 `if sp is not None: ...` —— **加载失败 = 检测静默跳过**。
N19 会带着「零发现」报「风格稳定」，而它根本没测。

这与「检测通过」完全无法区分。本项目已出现三次同类事故：

| 位置 | 症状 |
|---|---|
| `_ctp is None` | Q10b 退回本地阈值，人不知道 |
| `probe_advisory` 取错字段 | WARN 恒不触发 |
| `_outline_gate` 只返回 stdout | 失败原因丢失 |
| **`_style_probe_module` 返回 None** | **对话占比/动作节拍/漂移全不检测** |

### 修法

加 `strict` 参数：
- `strict=False`（默认）：仍返回 None，向后兼容不关心此事的调用方；
- `strict=True`（**闸门路径**）：加载失败抛 `RuntimeError`，
  `_style_drift` 捕获后返回 `err=True` + 具体原因。

### 本夹具断言

① 正常配置下 `_style_drift` 返回 `err=False`（不误伤）；
② STYLE_PROBE 指向不存在文件时，返回 `err=True` 且**消息里有具体路径与异常类型**；
③ 失败时 items 为空但 err=True（「没测」不等于「没问题」）；
④ `_style_probe_module(strict=False)` 仍返回 None（向后兼容）。

跑法：
  python -X utf8 server/tests/test_probe_load_visible.py
  → 全过打印 PROBE_LOAD_OK 并 exit 0
"""
import json
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

BOOK = Path(r"F:\小说\works\冷启动验收书")



def main() -> int:
    print("== 检测器加载失败必须可见 ==")
    if not BOOK.is_dir():
        print(f"  FAIL [真书不在：{BOOK}]")
        print("PROBE_LOAD_FAILED")
        return 1
    try:
        from inline_runner import _style_drift, _cfg, body_files, _style_probe_module
    except Exception as exc:
        print(f"  FAIL [导入 inline_runner：{type(exc).__name__}: {exc}]")
        print("PROBE_LOAD_FAILED")
        return 1

    cfg = _cfg()
    st = json.loads((BOOK / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    files = body_files(BOOK)

    # ① 正常配置：不误伤
    items, msg, err = _style_drift(BOOK, cfg, st, files)
    check("正常配置 → err=False（不误伤）", err is False, f"err={err} msg={msg[:120]}")
    check("正常配置 → 有扫描结果", len(items) >= 0 and "扫描" in msg, msg[:120])

    # ② STYLE_PROBE 指向不存在文件 → err=True + 具体原因
    bad_cfg = dict(cfg)
    bad_cfg["STYLE_PROBE"] = r"F:\不存在\style_probe.py"
    items2, msg2, err2 = _style_drift(BOOK, bad_cfg, st, files)
    check("探针不可用 → err=True（不是静默跳过）", err2 is True, f"err={err2}")
    check("消息里点名具体路径", "不存在" in msg2, msg2[:160])
    check("消息里带异常类型", "Error" in msg2 or "Exception" in msg2, msg2[:160])
    check("「没测」与「没问题」可区分（items 空但 err=True）",
          items2 == [] and err2 is True, f"items={len(items2)} err={err2}")

    # ③ 向后兼容：strict=False 仍返回 None
    check("strict=False 仍返回 None（向后兼容）",
          _style_probe_module(bad_cfg) is None, "非 None")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("PROBE_LOAD_FAILED")
        return 1
    print("PROBE_LOAD_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
