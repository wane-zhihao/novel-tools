#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_record_submission_outcome.py — 真实投稿反馈登记工具的自动化测试"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import record_submission_outcome as rso


class TestRecordSubmissionOutcome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_rso_")
        self.data_dir = os.path.join(self.tmp, "data")
        os.makedirs(os.path.join(self.data_dir, "submission-snapshots"), exist_ok=True)
        
        # 初始 outcomes.json
        self.outcomes_path = os.path.join(self.data_dir, "submission-outcomes.json")
        with open(self.outcomes_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "updated": "2026-11-17", "outcomes": []}, f)
        
        # 初始 samples.json
        self.samples_path = os.path.join(self.data_dir, "samples.json")
        with open(self.samples_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "platforms": {"qimao": {"negative_groups": [], "positive_groups": []}}}, f)
        
        # 伪造作品
        self.book_dir = os.path.join(self.tmp, "works", "测试书")
        body_dir = os.path.join(self.book_dir, "正文")
        os.makedirs(body_dir, exist_ok=True)
        with open(os.path.join(body_dir, "第001章_开端.md"), "w", encoding="utf-8") as f:
            f.write("# 第001章 开端\n\n正文内容第一章。\n")
        with open(os.path.join(body_dir, "第002章_发展.md"), "w", encoding="utf-8") as f:
            f.write("# 第002章 发展\n\n正文内容第二章。\n")
        
        # 伪造投稿包/投稿记录.md
        sub_dir = os.path.join(self.book_dir, "投稿包")
        os.makedirs(sub_dir, exist_ok=True)
        self.record_md = os.path.join(sub_dir, "投稿记录.md")
        with open(self.record_md, "w", encoding="utf-8") as f:
            f.write("""# 投稿记录

## 四、投稿信息（提交后填）

| 项 | 值 |
|---|---|
| 投稿日期 | （待填） |
| 状态 | 待投稿 |
| 编辑意见 | （待填） |
| 签约结果 | （待填） |

## 五、本次的已知风险（工具自动检出，投前请逐条处理）
风险内容...
""")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dry_run_zero_write(self):
        rc, msg = rso.record_outcome(
            data_dir=self.data_dir,
            work_name_or_path=self.book_dir,
            platform="qimao",
            result="rejected",
            editor="松子",
            reason="细节刻画稍弱",
            date_str="2026-11-22",
            dry_run=True
        )
        self.assertEqual(rc, 0)
        self.assertIn("[DRY-RUN]", msg)
        # 确保磁盘无快照文件写入
        snaps = os.listdir(os.path.join(self.data_dir, "submission-snapshots"))
        self.assertEqual(len(snaps), 0)

    def test_execute_records_outcome_and_snapshot(self):
        rc, msg = rso.record_outcome(
            data_dir=self.data_dir,
            work_name_or_path=self.book_dir,
            platform="qimao",
            result="rejected",
            editor="松子",
            reason="文笔在风格上不够统一",
            date_str="2026-11-22",
            dry_run=False
        )
        self.assertEqual(rc, 0)
        self.assertIn("成功登记", msg)

        # 1. 验证快照文件已生成
        snap_file = os.path.join(self.data_dir, "submission-snapshots", "qimao-测试书-2026-11-22.json")
        self.assertTrue(os.path.isfile(snap_file))
        with open(snap_file, "r", encoding="utf-8") as f:
            snap_data = json.load(f)
        self.assertEqual(snap_data["title"], "测试书")
        self.assertEqual(snap_data["fingerprint"]["n_chapters"], 2)

        # 2. 验证 outcomes.json
        with open(self.outcomes_path, "r", encoding="utf-8") as f:
            outcomes_data = json.load(f)
        self.assertEqual(len(outcomes_data["outcomes"]), 1)
        item = outcomes_data["outcomes"][0]
        self.assertEqual(item["result"], "rejected")
        self.assertEqual(item["editor"], "松子")
        self.assertEqual(item["editor_reason_verbatim"], "文笔在风格上不够统一")

        # 3. 验证 samples.json
        with open(self.samples_path, "r", encoding="utf-8") as f:
            samples_data = json.load(f)
        negs = samples_data["platforms"]["qimao"]["negative_groups"]
        self.assertEqual(len(negs), 1)
        self.assertEqual(negs[0]["id"], "测试书")
        self.assertEqual(negs[0]["position_band"], "ch1-2")

        # 4. 验证 投稿记录.md 已被替换
        with open(self.record_md, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("| 站点 | qimao |", content)
        self.assertIn("| 编辑 | 松子 |", content)
        self.assertIn("| 编辑意见 | 文笔在风格上不够统一 |", content)
        self.assertIn("| 签约结果 | 退稿 |", content)
        self.assertIn("## 五、本次的已知风险", content)

    def test_signed_outcome_updates_positive_groups(self):
        rc, msg = rso.record_outcome(
            data_dir=self.data_dir,
            work_name_or_path=self.book_dir,
            platform="qimao",
            result="signed",
            editor="松子",
            reason="过签，进入签约流程",
            date_str="2026-11-22",
            dry_run=False
        )
        self.assertEqual(rc, 0)
        with open(self.samples_path, "r", encoding="utf-8") as f:
            samples_data = json.load(f)
        pos = samples_data["platforms"]["qimao"]["positive_groups"]
        self.assertEqual(len(pos), 1)
        self.assertEqual(pos[0]["id"], "测试书")
        self.assertEqual(pos[0]["status"], "signed_specimen")


if __name__ == '__main__':
    unittest.main()
