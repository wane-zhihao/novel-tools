#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression checks for platform-specific chapter-check forwarding."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


TOOLS_DIR = Path(__file__).resolve().parent
PLATFORMS_DIR = TOOLS_DIR.parent.parent
CASES = (
    ('qimao', 'fanqie'),
    ('fanqie', 'zongheng'),
    ('zongheng', 'qimao'),
)


class ChapterCheckWrapperTests(unittest.TestCase):
    def test_platform_argument_forms_preserve_explicit_value_and_default(self):
        env = {
            **os.environ,
            'PYTHONUTF8': '1',
            'PYTHONIOENCODING': 'utf-8',
        }
        for wrapper_platform, requested_platform in CASES:
            wrapper = (PLATFORMS_DIR / wrapper_platform / 'tools'
                       / f'{wrapper_platform}-chapter-check.py')
            explicit_platform = PLATFORMS_DIR / requested_platform
            cases = (
                ('equals', [f'--platform={explicit_platform}'], requested_platform),
                ('separate', ['--platform', str(explicit_platform)], requested_platform),
                ('default', [], wrapper_platform),
            )
            for form, platform_args, expected_platform in cases:
                with self.subTest(wrapper=wrapper_platform, form=form):
                    result = subprocess.run(
                        [sys.executable, str(wrapper), '--describe', *platform_args],
                        capture_output=True, text=True, encoding='utf-8', errors='replace',
                        env=env,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                    payload = json.loads(result.stdout)
                    self.assertEqual(payload['platform'], expected_platform)


if __name__ == '__main__':
    unittest.main()
