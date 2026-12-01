#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zongheng-chapter-check.py — zongheng 章节复核入口（转发到平台中性实现）

2026-11-01 新建。此前本平台没有章节复核包装器，而统计层闸门全部 advisory
（纵横更是 metrics_only，结构上给不出阻断），又不声明事实层 →
**封板时一道阻断都不跑**。现在三平台同形：判定逻辑唯一真相源是
`platforms/_core/tools/chapter_check.py`，本文件只转发。

CLI 与退出码与七猫入口一致：0=无阻断 / 1=阻断 / 2=检查不完整或用法错误。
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
    if not any(arg == '--platform' or arg.startswith('--platform=') for arg in sys.argv[1:]):
        sys.argv += ['--platform', os.path.abspath(os.path.join(HERE, '..'))]
    sys.argv[0] = target
    runpy.run_path(target, run_name='__main__')
