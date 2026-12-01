#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commercial_tension_probe.py — 单一真源薄壳转发器

唯一真实实现位于 config.json 的 `CORE_TOOLS_DIR/commercial_tension_probe.py`。
本文件不做任何副本实现，避免“改 A 生效 B”的双份代码漂移。
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path


def _resolve_core_tool() -> Path:
    repo_cfg = Path(__file__).resolve().parents[1] / "config.json"
    candidates = [os.environ.get("WORKBENCH_CONFIG"), str(repo_cfg)]
    for cand in candidates:
        if not cand:
            continue
        p = Path(cand)
        if not p.is_file():
            continue
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        direct = str(cfg.get("COMMERCIAL_TENSION_PROBE") or "").strip()
        if direct and Path(direct).resolve() != Path(__file__).resolve() and Path(direct).is_file():
            return Path(direct)
        core_dir = str(cfg.get("CORE_TOOLS_DIR") or "").strip()
        if core_dir:
            target = Path(core_dir) / "commercial_tension_probe.py"
            if target.is_file():
                return target
    raise RuntimeError("CORE_TOOLS_DIR_MISSING：未在 config.json 找到 CORE_TOOLS_DIR/commercial_tension_probe.py")


_CORE_TARGET = _resolve_core_tool()
_spec = importlib.util.spec_from_file_location("_core_commercial_tension_probe", str(_CORE_TARGET))
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

__core_source__ = str(_CORE_TARGET)
globals().update({
    _k: _v for _k, _v in vars(_mod).items()
    if _k not in ("__name__", "__package__", "__spec__", "__file__", "__cached__")
})

if __name__ == "__main__":
    main()
