#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_style_drift.py — style_drift.py 的回归测试

钉死三件事：
  (a) 相同文本距离为 0；风格明显不同的文本距离显著大于 0
  (b) 距离对**排版**（分段位置）近似不变——因为它的输入全是句子层与字符层量，
      只有 short_para_ratio 是段落层，这一项必须单独标出来
  (c) 输出的判据边界文字存在（「只测量不判定」），防止哪天被改成判定工具

运行：cd platforms/_core/tools && python -X utf8 -m unittest test_style_drift -v
"""
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import style_drift as sd  # noqa: E402

BASE = ('沈括把纸拿起来，凑到灯下。纸是糙纸，边角有毛，指头一摸就起一层碎屑。\n'
        '“这账不对。”他说。\n') * 30
FLOW = ('他站在那里，看着远处的山，心里想着很多事情，觉得一切都很遥远，'
        '仿佛永远也走不到尽头，也许这就是命吧，也许一切都是徒劳的。\n') * 30


class TestDistance(unittest.TestCase):
    def test_identical_is_zero(self):
        a, b = sd.vec(BASE), sd.vec(BASE)
        self.assertEqual(sd.drift(a, b)['distance'], 0.0)

    def test_different_is_large(self):
        a, b = sd.vec(BASE), sd.vec(FLOW)
        self.assertGreater(sd.drift(a, b)['distance'], 0.5)

    def test_all_dims_present(self):
        a, b = sd.vec(BASE), sd.vec(FLOW)
        self.assertEqual(set(sd.drift(a, b)['per_dim']), set(sd.KEYS))

    def test_too_short_returns_none(self):
        self.assertIsNone(sd.vec('太短了。'))


class TestLayoutSensitivity(unittest.TestCase):
    """只有 short_para_ratio 会随分段变化，其余必须不变。"""

    def test_only_short_para_ratio_moves(self):
        # 把每段在句号后拆开 → 段变短，short_para_ratio 会变；其余不应变
        def repaginate(t):
            out = []
            for line in t.splitlines():
                for s in line.split('。'):
                    s = s.strip()
                    if s:
                        out.append(s + '。')
            return '\n'.join(out)

        a, b = sd.vec(BASE), sd.vec(repaginate(BASE))
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        moved = [k for k in sd.KEYS
                 if abs(a[k] - b[k]) > (1e-9 if k != 'short_para_ratio' else 0)]
        # 允许 sent_len_mean 极小浮点差；关键是段落层以外的量不应大幅移动
        big = [k for k in moved if k != 'short_para_ratio'
               and abs(a[k] - b[k]) / max(1e-9, abs(a[k])) > 0.05]
        self.assertEqual(big, [], f'除 short_para_ratio 外的量不应因重排大幅变化：{big}')


class TestBoundaryText(unittest.TestCase):
    def test_tool_declares_measurement_only(self):
        src = io.open(os.path.join(HERE, 'style_drift.py'), encoding='utf-8').read()
        self.assertIn('只测量', src)
        self.assertIn('不判定', src)
        self.assertIn('signed vs rejected', src)

    def test_scale_is_descriptive_not_threshold(self):
        src = io.open(os.path.join(HERE, 'style_drift.py'), encoding='utf-8').read()
        self.assertIn('描述性参照', src)
        self.assertIn('不是判定线', src)


if __name__ == '__main__':
    unittest.main(verbosity=2)
