#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression check for chapter_check --describe argument validation."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


TOOLS_DIR = Path(__file__).resolve().parent


class ChapterCheckDescribeTests(unittest.TestCase):
    def test_describe_without_platform_exits_with_usage_error(self):
        env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
        result = subprocess.run(
            [sys.executable, str(TOOLS_DIR / 'chapter_check.py'), '--describe'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn('--describe 需要 --platform', result.stderr)
        self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
