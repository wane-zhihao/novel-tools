#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试桩：事实闸门默认通过，供 Node commit 测试使用。"""
import json

print(json.dumps({"status": "pass", "blocking": [], "advisory": []},
                 ensure_ascii=False))
