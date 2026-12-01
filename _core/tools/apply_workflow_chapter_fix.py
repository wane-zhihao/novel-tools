#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_workflow_chapter_fix.py — 应用 story-long-write 步骤文档的修正版

为什么需要这个脚本（2026-11-01）：
  `story-long-write/references/workflow-chapter.md` 是编排者真正照着办事的文件，
  但它不在 2026-10-28 的审计范围内（范围 = platforms/** + 三个 write 适配层），
  查出 5 处失实，其中 1 处会教出假绿灯：
    「事实闸门退出码 0 才算过」——而 fact_gate 的 unverified rc 也是 0，
    照这句办事会把「没建台账、F3/F4 根本没跑」读成通过。
  该文件在 magpie 库里（项目外），直接覆盖需要授权 → 本脚本提供一次授权、一键应用。
  修正版全文见 platforms/_core/references/workflow-chapter-fix-spec.md。

用法:
  python apply_workflow_chapter_fix.py            # 应用（先备份）
  python apply_workflow_chapter_fix.py --check    # 只检查，不写
  python apply_workflow_chapter_fix.py --revert <备份文件>

设计约定:
  * 按**锚点文本**替换，锚点不匹配立即报错退出（不做模糊/正则替换，避免改坏别人的文件）
  * 幂等：已改过则跳过
  * 自动备份到 <目标目录>/workflow-chapter.md.bak-<时间戳>
"""
import argparse
import datetime
import os
import re
import shutil
import sys

try:
    '·'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

TARGET = os.path.join(os.path.expanduser('~'), '.config', 'magpie', 'library',
                      'skills', 'story-long-write', 'references', 'workflow-chapter.md')

# ---- 锚点与替换 ----
# 段落一：:27-43（运行合并检查 + ③ 事实闸门）
OLD_BLOCK_1_START = '   - 运行合并检查（**一步到位，含平台闸门**）：'
OLD_BLOCK_1_END = '     之后每章续写都要维护它；**改了时间线不同步改它，闸门会拦下来，这是故意的**。'
NEW_BLOCK_1 = '''   - 运行章节复核（**一步到位，三段合一**）：
     ```
     {PYTHON} F:/小说/platforms/qimao/tools/qimao-chapter-check.py --project {项目根} --chapter {N} --genre niandai
     ```
     `--genre` 取 `niandai` 或 `shuangwen` 二选一（原样粘贴 `{niandai|shuangwen}` 不可执行；
     不带则题材相关闸门 skipped、该行标 undetermined）。
     它串起三段：
     ① `storyctl.py chapter check`（AI 句式 / 退化 / 细纲照搬 / 字数）
     ② 统计层 `gate_runner.py`（因果显式度 G8 + 叙述动作词密度 G9 等 9 项，**全部 advisory，不阻断**）
     ③ 事实层 `fact_gate.py`（全书性质，见下）
     退出码：`0`=无阻断（可能有提示或篇幅待决）/ `1`=阻断（要改稿）/
     `2`=检查不完整（工具失败、正文歧义、事实层未验证）。
     **退出码 2 不是通过**，是「这次没查成」，不许当 ready 往下走。

   - **③ 全书事实闸门（2026-10-28 增补，2026-11-01 由复核入口自动执行）**：
     事实层查的是**统计层结构上查不到的东西**：F1 字数断言（「X个字」与实际是否相符）、
     F2 违禁标点（须台账显式声明才启用）、F3 日期链（相对时间按章内偏移换算，与
     `追踪/_fact-assertions.json` 的断言比对）、F4 金额与关键数值跨章一致（value 声明 + countdown 算术）、
     F5 人名连续性、F6 段落重复。
     **判据是 JSON 的 `status` 字段，不是退出码**：
     `blocked`=有硬错必须改（退出码 1）；`unverified`=**没查成**（无台账或台账无断言，
     F3/F4 根本没跑，退出码 0，但**不得当作已核对**）；`advisory`/`pass`=可继续。
     单独手跑：`{PYTHON} F:/小说/platforms/_core/tools/fact_gate.py {项目根}/正文 --json`
     —— 路径用单斜杠（`F://小说//...` 双斜杠是错的）。
     退出码语义：`0`=非阻断（含 unverified）/ `1`=blocked /
     `2`=**配置或用法错误**（台账里出现不可换算的日期 token、非法日期、缺必填键、
     显式 `--config` 路径不存在）。`2` 是「台账坏了」，去修
     `追踪/_fact-assertions.json`，**不要去改正文**。
     新书首次运行会提示无配置 → 按 `fact_gate.py` 文件头的 schema 建
     `追踪/_fact-assertions.json`（base_date + chapter_offsets + 日期/数值断言），
     之后每章续写都要维护它；**改了时间线不同步改它，闸门会拦下来，这是故意的**。
     断言里的日期词必须属可换算词表（今天/今晚/明天/明晚/昨天/昨晚/前天/前晚/
     后天/后晚/大前天/次日/第二天）；写「当晚」「翌日」这类锚定不明的词会得到退出码 2 ——
     换用表内说法，或给闸门补场景级日期锚点。'''

# 段落二：:51-59 硬规则
OLD_BLOCK_2_START = '   > **硬规则（2026-10-23 增补，2026-10-28 修订）**：'
OLD_BLOCK_2_END = '   >   2026-10-28 栽过一次：门禁 9/9 PASS、sha 全吻合，据此宣布可投稿，之后连查五轮\n   >   又挖出 17 个硬错，其中 9 个是修复时自造的。'
NEW_BLOCK_2 = '''   > **硬规则（2026-10-23 增补，2026-10-28/2026-11-01 修订）**：「本章可提交」的判据是
   > **章节复核退出码 0，且其 JSON 的 `fact.status` ≠ `unverified`**。
   > - 退出码 0 **只代表文风与 AI 句式过关，不代表事实正确**
   >   ——它测的是句长、段落密度、对话占比、因果词、动作密度，**结构上测不出**
   >   「昨天该是今天」「不合格是 3 个字」「两个前任写成三个」。
   > - **退出码 0 但 `fact.status=unverified` → 本章未完成事实核对**，不得进入提交
   > - `fact.status=blocked`（退出码 1）→ 就地修净后重跑，**不许跳过、不许只在汇报里提一句**
   > - 退出码 2（error/partial）→ 先修工具或台账，**不得视为通过**
   > - 若未运行事实闸门，**不得声称本章已完成质检**
   > - **汇报纪律**：禁止说「全部处理好了／可以直接发」。必须分开写：
   >   「机器检查 N/N PASS」+「事实闸门 N 项」+「内容人工核对 X 项」+「未核对 Y 类」。
   >   2026-10-28 栽过一次：门禁 9/9 PASS、sha 全吻合，据此宣布可投稿，之后连查五轮
   >   又挖出 17 个硬错，其中 9 个是修复时自造的。'''

BLOCKS = [(OLD_BLOCK_1_START, OLD_BLOCK_1_END, NEW_BLOCK_1),
          (OLD_BLOCK_2_START, OLD_BLOCK_2_END, NEW_BLOCK_2)]

MARKER = '2026-11-01 由复核入口自动执行'


def apply(check_only=False):
    if not os.path.isfile(TARGET):
        print(f'[ERROR] 找不到目标文件：{TARGET}', file=sys.stderr)
        return 2
    with open(TARGET, encoding='utf-8') as f:
        text = f.read()

    if MARKER in text:
        print('[SKIP] 该文件已应用过修正版（幂等）。')
        return 0

    spans = []
    for start, end, _new in BLOCKS:
        i = text.find(start)
        if i < 0:
            print(f'[ERROR] 锚点未命中（不做模糊替换）：\n  {start[:60]}', file=sys.stderr)
            return 1
        j = text.find(end, i)
        if j < 0:
            print(f'[ERROR] 锚点终点未命中：\n  {end[:60]}', file=sys.stderr)
            return 1
        spans.append((i, j + len(end)))

    # 倒序替换，避免前面的偏移影响后面的
    new_text = text
    for (i, j), (_s, _e, new) in reversed(list(zip(spans, BLOCKS))):
        new_text = new_text[:i] + new + new_text[j:]

    if check_only:
        print('[CHECK] 锚点全部命中。将改动如下（--check 未写入）：')
        for (i, j), (_s, _e, new) in zip(spans, BLOCKS):
            print(f'--- 段落 {text[i:j][:40].strip()}… （{j - i} → {len(new)} 字符）')
        return 0

    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = f'{TARGET}.bak-{stamp}'
    shutil.copy2(TARGET, backup)
    with open(TARGET, 'w', encoding='utf-8') as f:
        f.write(new_text)
    print(f'[OK] 已应用修正版\n     备份：{backup}\n     目标：{TARGET}')
    return 0


def revert(backup):
    if not os.path.isfile(backup):
        print(f'[ERROR] 备份不存在：{backup}', file=sys.stderr)
        return 2
    shutil.copy2(backup, TARGET)
    print(f'[OK] 已从备份恢复：{backup} → {TARGET}')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只检查锚点，不写')
    ap.add_argument('--revert', metavar='BACKUP', help='从备份恢复')
    a = ap.parse_args()
    if a.revert:
        return revert(a.revert)
    return apply(check_only=a.check)


if __name__ == '__main__':
    sys.exit(main())
