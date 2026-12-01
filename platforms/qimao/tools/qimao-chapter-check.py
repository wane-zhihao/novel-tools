#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao-chapter-check.py — 七猫章节复核入口（转发到平台中性实现）

2026-11-01 起本文件只是一层转发：判定逻辑的唯一真相源是
`platforms/_core/tools/chapter_check.py`。保留本文件名是因为既有调用方
（novel-workbench 的 A–K 契约、编排流程文档）已经按这个路径调用，
**CLI 与退出码语义保持不变**：0=无阻断 / 1=阻断 / 2=检查不完整或用法错误。

平台中性实现的额外能力（继承自 chapter_check.py）：
  * 正文定位按共用规则：`第(\\d{1,4})章[\\s：:_]*`，标题优先、chNN_ 前缀只作辅助；
    排除 _原稿_/.bak/_backup 与 _pipeline/；同一章号命中多个文件 → 歧义报错不猜。
  * `--describe`：输出本平台统计层/事实层能否真阻断（不新增 status 枚举）。
  * 判定顺序：has_error > undetermined > status；verdict 优先级 error/partial > blocked > needs_decision > ready。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.abspath(os.path.join(HERE, '..', '..', '_core', 'tools'))

try:
    '═'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

if __name__ == '__main__':
    import runpy
    target = os.path.join(CORE, 'chapter_check.py')
    if not os.path.isfile(target):
        print(f'[ERROR] 找不到平台中性实现：{target}', file=sys.stderr)
        sys.exit(2)
    # --platform 默认指向本平台仓库根；支持独立参数和值合并写法。
    if not any(arg == '--platform' or arg.startswith('--platform=') for arg in sys.argv[1:]):
        sys.argv += ['--platform', os.path.abspath(os.path.join(HERE, '..'))]
    sys.argv[0] = target
    runpy.run_path(target, run_name='__main__')
